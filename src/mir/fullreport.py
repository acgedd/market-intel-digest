"""Full-report step: look for the free PDF of a relevant Full Report, keep it, and say how it can be obtained.

Runs after the relevance filter. For every report that is not excluded, whose relevance is in
config/fullreport.toml relevance_levels, whose type in use (the client's choice, else the AI's) is Full Report,
that is not an upload, and that was never tried (reports.report_access is NULL; --redo tries again):

1. The report's own site is on the restricted list (config/extract.toml), or its page answered HTTP 401 / 402
   when it was extracted: access "paid", and nothing is requested at all.
2. Candidates are the links the extract step stored (reports.report_links). A report extracted before that was
   stored has its page read once more here, and the links and the form found on it are stored.
3. The candidates are tried in order, at most max_connections_per_report page and file requests for one report.
   A "pdf" link must answer with a PDF. A "page" link (a download button) is read once: a PDF is taken as it is;
   on an HTML page only its PDF links are added to the candidates (one level, never further) and its form is
   remembered.
4. A downloaded PDF is parsed in a separate process (page limit, decompression limits, time limit; an encrypted
   or broken file fails) and must hold at least min_pdf_text_chars characters of text.
5. The first PDF that passes is written to <MIR_PDF_DIR>/<sha256 of its bytes>.pdf (a temporary name first, then
   renamed; a file that is already there is not written again) and its text is stored in reports.report_text.
   Access "free".
6. Without a PDF the access is, in this order: "form_required" (a form stands before the report), "paid" (a
   link was on the restricted list or asked for a login or payment), "failed" (the reasons of the attempts are in
   reports.report_error), "unknown" (nothing to try).

Every request is a plain read made by PoliteFetcher.fetch: restricted list, robots.txt, the guard against
internal addresses (redirects included), the size limit and the pause between two requests to one site all apply.
This module has no other way to reach the network. It never fills in a form, never registers, never pays.

Only reports.* is written: what the client chose (report_curation) is never touched and always wins.
Each report writes one activity_log row (step "fullreport"; a failed one has status "error"); the run ends with
one "fullreport_run" row. One report's failure never stops the run.

Run: python -m mir fullreport                 (free; contacts the sites of the reports)
     python -m mir fullreport --ids 3,7 --redo
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mir import curation
from mir.db import (CONTENT_FULL_REPORT, EXTRACT_BLOCKED, EXTRACT_OK, EXTRACT_RESTRICTED, PROJECT_ROOT,
                    STATUS_EXCLUDED, Report, ReportCuration, get_engine, has_pdf, init_db, is_pdf_sha256,
                    log_activity, new_run_id, redact)
from mir.extract import (DownloadTooLarge, PoliteFetcher, UnsafeAddress, _host, _kind, detect_form,
                         find_report_links, parse_pdf_isolated)
from mir.settings import (ExtractSettings, FullReportSettings, SettingsError, load_extract_settings,
                          load_fullreport_settings)

STEP = "fullreport"
PDF_DIR_ENV = "MIR_PDF_DIR"
PDF_SOURCE_DOWNLOAD = "download"
MAX_ERROR_CHARS = 500
MAX_SHOWN_URL_CHARS = 120

ACCESS_FREE = "free"
ACCESS_FORM = "form_required"
ACCESS_PAID = "paid"
ACCESS_FAILED = "failed"
ACCESS_UNKNOWN = "unknown"
ACCESS_ORDER = (ACCESS_FREE, ACCESS_FORM, ACCESS_PAID, ACCESS_FAILED, ACCESS_UNKNOWN)
ACCESS_LABELS = {ACCESS_FREE: "免費下載", ACCESS_FORM: "需提供個人資料", ACCESS_PAID: "需付費",
                 ACCESS_FAILED: "取得失敗", ACCESS_UNKNOWN: "未確認"}

# What a failed attempt is called (shown to the client in reports.report_error)
WHY_ROBOTS = "robots.txt 不允許"
WHY_TOO_LARGE = "檔案太大"
WHY_NOT_PDF = "連結不是 PDF"
WHY_UNREADABLE = "PDF 無法讀取"
WHY_TOO_MANY_PAGES = "頁數超過上限"
WHY_TIMEOUT = "逾時"
WHY_INTERNAL = "內部位址"
WHY_NO_TEXT = "沒有可讀文字"
WHY_WRITE = "寫入失敗"
WHY_STORE = "結果無法寫入資料庫"
WHY_NETWORK = "連線失敗"
WHY_SCHEME = "不是 http 或 https 連結"
WHY_REDIRECTS = "轉址太多次"
EVIDENCE_FREE = "下載成功："
EVIDENCE_FAILED = "取得失敗："
EVIDENCE_NO_LINK = "沒有找到下載連結"
EVIDENCE_NO_PDF_ON_PAGE = "報告頁沒有找到 PDF 連結："
EVIDENCE_RESTRICTED_LIST = "付費網站清單"
KEPT_NOTE = "retry found no PDF; the saved PDF was kept"

_HTTP_PAID = re.compile(r"HTTP (401|402)")
_HTTP_CODE = re.compile(r"HTTP \d{3}")


# ---------- where the PDFs are kept ----------

def pdf_dir() -> Path:
    """The folder of the saved PDFs: MIR_PDF_DIR ("~" is the home folder; a relative path is inside the
    project), else <project>/data/pdfs. Read from the environment at every call. Creates nothing."""
    raw = (os.environ.get(PDF_DIR_ENV) or "").strip()
    if not raw:
        return PROJECT_ROOT / "data" / "pdfs"
    folder = Path(raw).expanduser()
    return folder if folder.is_absolute() else PROJECT_ROOT / folder


def pdf_path(sha256: str) -> Path:
    """The file of a saved PDF. The name is the sha256 of its bytes and nothing else: anything that is not
    exactly 64 characters of 0-9a-f raises ValueError, so no stored or sent text can ever name another file."""
    if not is_pdf_sha256(sha256):
        raise ValueError("not the sha256 of a saved PDF (64 characters of 0-9a-f)")
    return pdf_dir() / f"{sha256}.pdf"


# ---------- one report ----------

@dataclass
class SavedPdf:
    url: str                # final URL the file came from
    sha256: str
    size: int
    pages: int | None
    text: str
    written: bool           # False: a file with these bytes was already there


@dataclass
class Result:
    """What the step found out about one report."""
    access: str
    evidence: str
    error: str | None = None            # reports.report_error
    pdf: SavedPdf | None = None
    links: list[dict] | None = None     # set when the report's page was read here: stored in report_links
    form: dict | None = None            # ... with the form found on it
    page_read: bool = False


@dataclass
class FullReportSummary:
    run_id: str
    counts: Counter = field(default_factory=Counter)        # access value written -> reports
    report_ids: list[int] = field(default_factory=list)     # handled, in order
    saved: int = 0                                          # PDF files written by this run
    skipped: list[str] = field(default_factory=list)        # one line per requested id that was not handled, with why

    @property
    def total(self) -> int:
        return sum(self.counts.values())


@dataclass
class _Search:
    """State of the search for one report's PDF."""
    fetcher: PoliteFetcher
    settings: FullReportSettings
    connections: int = 0
    failures: list[str] = field(default_factory=list)
    paid: str | None = None                 # evidence of the first candidate that was refused as paid
    landing_form: tuple[dict, str] | None = None    # (form, URL of the page it is on)
    page_without_pdf: str | None = None     # a download page that was read and offered no PDF
    untried: int = 0                        # candidates left when the connections were used up
    pdf: SavedPdf | None = None

    def can_connect(self) -> bool:
        return self.connections < self.settings.max_connections_per_report


def _shown(url: str) -> str:
    """A URL as it is written into a reason: cut, so three reasons fit in report_error."""
    return url if len(url) <= MAX_SHOWN_URL_CHARS else url[:MAX_SHOWN_URL_CHARS] + "…"


def _stored_links(raw: str | None) -> list[dict] | None:
    """reports.report_links as a list, or None when it was never stored (or cannot be read: read the page again)."""
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    return [x for x in data if isinstance(x, dict) and isinstance(x.get("url"), str)
            and x.get("kind") in ("pdf", "page")]


def _stored_form(raw: str | None) -> dict | None:
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    form = {key: [str(x) for x in data.get(key, []) if isinstance(x, (str, int, float))]
            if isinstance(data.get(key), list) else [] for key in ("signals", "fields", "cta")}
    return form if any(form.values()) else None


def _form_evidence(form: dict, url: str) -> str:
    parts = []
    if form["signals"]:
        parts.append("表單：" + "、".join(form["signals"]))
    if form["cta"]:
        parts.append("按鈕「" + "」「".join(form["cta"][:2]) + "」")
    return f"需要填表單才能取得（{'；'.join(parts) or '頁面上有表單'}）：{url}"


def _pdf_problem(reason: str) -> str:
    """Why parse_pdf_isolated refused a file, in the client's words (the parser's own reason is kept after it)."""
    detail = reason.removeprefix("PDF: ")[:160]
    if "PdfLimitError" in reason and "pages (limit" in reason:
        return f"{WHY_TOO_MANY_PAGES}（{detail}）"
    return f"{WHY_UNREADABLE}（{detail}）"


def _write_pdf(body: bytes, sha256: str) -> bool:
    """Put the bytes at pdf_path(sha256). True if a file was written, False if it was already there.
    Written under a temporary name in the same folder and renamed, so a half-written file never has the final
    name; the temporary file is removed if anything goes wrong. Raises OSError."""
    target = pdf_path(sha256)
    if target.is_file():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{sha256}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_bytes(body)
        os.replace(temporary, target)
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return True


def storable(text: str) -> str:
    """Text as the database can hold it. What a PDF parser returns may hold NUL characters and halves of
    surrogate pairs, which SQLite (UTF-8) refuses: NUL is dropped, what cannot be UTF-8 becomes "?"."""
    return text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


def _check_and_save(search: _Search, body: bytes, final_url: str) -> None:
    """Parse a downloaded PDF and, if it passes, save it (search.pdf). Otherwise one more failure."""
    extract_settings: ExtractSettings = search.fetcher.settings
    outcome = parse_pdf_isolated(body, final_url, extract_settings)
    if outcome.status != EXTRACT_OK:
        search.failures.append(f"{_pdf_problem(outcome.reason)}：{_shown(final_url)}")
        return
    text = storable(outcome.text or "")
    if len(text) < search.settings.min_pdf_text_chars:
        search.failures.append(f"{WHY_NO_TEXT}（只有 {len(text)} 字，可能是掃描檔或封面）：{_shown(final_url)}")
        return
    sha256 = hashlib.sha256(body).hexdigest()
    try:
        written = _write_pdf(body, sha256)
    except OSError as exc:          # the path stays out of the reason: it is shown to the client
        search.failures.append(f"{WHY_WRITE}（{type(exc).__name__}）：{_shown(final_url)}")
        return
    search.pdf = SavedPdf(url=final_url, sha256=sha256, size=len(body), pages=outcome.pages, text=text,
                          written=written)


def _fetch(search: _Search, url: str):
    """One connection. Returns (body, final URL, content type), or None after noting why there is no answer.
    Anything unexpected is raised to the caller (the report is then written as failed)."""
    if urlsplit(url).scheme not in ("http", "https"):
        search.failures.append(f"{WHY_SCHEME}：{_shown(url)}")
        return None
    search.connections += 1
    try:
        early, body, final_url, content_type = search.fetcher.fetch(url)
    except UnsafeAddress as exc:
        search.failures.append(f"{WHY_INTERNAL}（{exc}）：{_shown(url)}")
        return None
    except DownloadTooLarge as exc:
        search.failures.append(f"{WHY_TOO_LARGE}（{exc}）：{_shown(url)}")
        return None
    except httpx.TimeoutException:
        search.failures.append(f"{WHY_TIMEOUT}（{search.fetcher.settings.timeout_seconds:g} 秒）：{_shown(url)}")
        return None
    except httpx.HTTPError as exc:
        search.failures.append(f"{WHY_NETWORK}（{type(exc).__name__}）：{_shown(url)}")
        return None
    if early is None:
        return body, final_url, content_type
    reason, where = early.reason or "", _shown(early.final_url or url)
    code = _HTTP_CODE.search(reason)
    if early.status == EXTRACT_RESTRICTED:
        if search.paid is None:
            site = _host(early.final_url or url)
            search.paid = (f"連結要求登入或付費（{code.group(0)}）：{where}" if code
                           else f"連結的網站在{EVIDENCE_RESTRICTED_LIST}（{site}），沒有連線：{where}")
    elif early.status == EXTRACT_BLOCKED and "robots.txt" in reason:
        search.failures.append(f"{WHY_ROBOTS}：{where}")
    elif code:
        search.failures.append(f"{code.group(0)}：{where}")
    elif "redirects" in reason:
        search.failures.append(f"{WHY_REDIRECTS}：{where}")
    else:
        search.failures.append(f"{reason[:160] or early.status}：{where}")
    return None


def _try_candidates(search: _Search, candidates: list[dict]) -> None:
    """Try the candidates in order until a PDF is saved or the connections are used up. PDF links found on a
    download page are added at the end; a page found on such a page is never followed."""
    queue = [(c["url"], c["kind"]) for c in candidates]
    tried: set[str] = set()
    position = 0
    while position < len(queue) and search.pdf is None and search.can_connect():
        url, kind = queue[position]
        position += 1
        if url in tried:
            continue
        tried.add(url)
        answer = _fetch(search, url)
        if answer is None:
            continue
        body, final_url, content_type = answer
        found = _kind(content_type, body)
        if found == "pdf":
            _check_and_save(search, body, final_url)
        elif kind == "page" and found == "html":
            pdf_links = [x for x in find_report_links(body, final_url, search.settings) if x["kind"] == "pdf"]
            queue += [(x["url"], "pdf") for x in pdf_links]
            form = detect_form(body, search.settings)
            if form and search.landing_form is None:
                search.landing_form = (form, final_url)
            if not pdf_links and not form and search.page_without_pdf is None:
                search.page_without_pdf = final_url
        else:
            search.failures.append(f"{WHY_NOT_PDF}：{_shown(final_url)}")
    search.untried = len({url for url, _ in queue[position:]} - tried)


def find_full_report(report: Report, fetcher: PoliteFetcher, settings: FullReportSettings) -> Result:
    """Everything the step does for one report except writing the database. `report` is only read."""
    page_url = report.final_url or report.url
    extract_settings: ExtractSettings = fetcher.settings
    for url in dict.fromkeys((report.url, page_url)):
        if extract_settings.is_restricted(_host(url)):
            return Result(ACCESS_PAID, f"網站在{EVIDENCE_RESTRICTED_LIST}（{_host(url)}），沒有連線")
    asked = _HTTP_PAID.search(report.extract_error or "") if report.extract_status == EXTRACT_RESTRICTED else None
    if asked:
        return Result(ACCESS_PAID, f"網頁要求登入或付費（{asked.group(0)}），沒有連線")

    search = _Search(fetcher, settings)
    result = Result(ACCESS_UNKNOWN, EVIDENCE_NO_LINK)
    candidates = _stored_links(report.report_links)
    page_form = _stored_form(report.form_fields)
    if candidates is None:                      # extracted before the links were stored: read the page once
        candidates = []
        answer = _fetch(search, page_url)
        if answer is not None:
            body, final_url, content_type = answer
            found = _kind(content_type, body)
            if found == "pdf":                  # the report itself is a PDF
                result.page_read, result.links = True, [{"url": final_url, "text": "", "kind": "pdf"}]
                _check_and_save(search, body, final_url)
            elif found == "html":
                result.page_read = True
                result.links = candidates = find_report_links(body, final_url, settings)
                result.form = page_form = detect_form(body, settings)
    if search.pdf is None:
        _try_candidates(search, candidates)

    if search.pdf is not None:
        result.access, result.evidence, result.pdf = ACCESS_FREE, EVIDENCE_FREE + search.pdf.url, search.pdf
    elif page_form and page_form["cta"]:
        result.access, result.evidence = ACCESS_FORM, _form_evidence(page_form, page_url)
    elif search.landing_form:
        result.access, result.evidence = ACCESS_FORM, _form_evidence(*search.landing_form)
    elif search.paid:
        result.access, result.evidence = ACCESS_PAID, search.paid
    elif search.failures:
        result.access, result.evidence = ACCESS_FAILED, EVIDENCE_FAILED + search.failures[0]
        result.error = "；".join(search.failures)
    elif search.page_without_pdf:
        result.evidence = EVIDENCE_NO_PDF_ON_PAGE + search.page_without_pdf
    elif search.untried:
        result.evidence = (f"已達每篇報告的連線上限（{settings.max_connections_per_report} 次），"
                           f"還有 {search.untried} 個連結沒有試")
    return result


# ---------- run ----------

def select_report_ids(session: Session, settings: FullReportSettings, ids: list[int] | None = None,
                      limit: int | None = None, redo: bool = False) -> list[int]:
    """Relevant Full Reports (the type in use: the client's choice, else the AI's) that are not excluded and not
    uploads, in id order. Without redo only those never tried."""
    stmt = (select(Report.id)
            .outerjoin(ReportCuration, ReportCuration.report_id == Report.id)
            .where(Report.status != STATUS_EXCLUDED,
                   Report.relevance_level.in_(settings.relevance_levels),
                   curation.effective_column(curation.FIELD_CONTENT_TYPE) == CONTENT_FULL_REPORT,
                   func.coalesce(Report.source_type, "") != "upload")
            .order_by(Report.id))
    if not redo:
        stmt = stmt.where(Report.report_access.is_(None))
    if ids is not None:
        stmt = stmt.where(Report.id.in_(ids))
    picked = list(session.scalars(stmt))
    return picked[:limit] if limit else picked


def _store(engine, report_id: int, result: Result) -> tuple[str, bool]:
    """Write one result. Returns (access written, whether an earlier saved PDF was kept instead)."""
    with Session(engine) as session, session.begin():
        r = session.get(Report, report_id)
        if result.page_read:
            r.report_links = json.dumps(result.links or [], ensure_ascii=False)
            r.form_fields = json.dumps(result.form, ensure_ascii=False) if result.form else None
        pdf = result.pdf
        if pdf is None and has_pdf(r):          # a retry that found nothing never throws a saved PDF away
            return r.report_access or ACCESS_FREE, True
        r.report_access = result.access
        r.access_evidence = redact(result.evidence)
        r.report_error = redact(result.error)[:MAX_ERROR_CHARS] if result.error else None
        r.pdf_url = pdf.url if pdf else None
        r.pdf_sha256 = pdf.sha256 if pdf else None
        r.pdf_bytes = pdf.size if pdf else None
        r.pdf_pages = pdf.pages if pdf else None
        r.pdf_source = PDF_SOURCE_DOWNLOAD if pdf else None
        r.pdf_fetched_at = datetime.now(UTC) if pdf else None
        r.report_text = pdf.text if pdf else None
        return result.access, False


def run_fullreport(*, engine=None, settings: FullReportSettings | None = None,
                   fetcher: PoliteFetcher | None = None, ids: list[int] | None = None,
                   limit: int | None = None, redo: bool = False, today: date | None = None,
                   run_id: str | None = None, echo=None) -> FullReportSummary:
    """`today` is accepted like the other steps take it; this step does not need the date."""
    engine = init_db(engine or get_engine())
    summary = FullReportSummary(run_id=run_id or new_run_id())
    echo = echo or (lambda *_: None)
    try:
        settings = settings or load_fullreport_settings()
        extract_settings = fetcher.settings if fetcher else load_extract_settings()
    except SettingsError as exc:
        log_activity(f"{STEP}_run", run_id=summary.run_id, error=str(exc), engine=engine)
        raise
    own_fetcher = fetcher is None
    fetcher = fetcher or PoliteFetcher(extract_settings)

    with Session(engine) as session:
        todo = select_report_ids(session, settings, ids, limit, redo)
    if ids:
        summary.skipped = explain_unselected(engine, ids, todo, settings, redo=redo)

    try:
        for report_id in todo:
            with Session(engine, expire_on_commit=False) as session:
                report = session.get(Report, report_id)
            try:
                result = find_full_report(report, fetcher, settings)
            except Exception as exc:  # noqa: BLE001 - one report never stops the run; written as failed below
                message = redact(f"{type(exc).__name__}: {exc}")
                result = Result(ACCESS_FAILED, EVIDENCE_FAILED + message[:200], error=message)
            try:
                access, kept = _store(engine, report_id, result)
            except Exception as exc:  # noqa: BLE001 - a result that cannot be written is one failed report too
                # only the first line of the error: the rest of a database error repeats the values it was given
                first_line = (storable(str(exc)).strip().splitlines() or [""])[0]
                message = redact(f"{WHY_STORE}（{type(exc).__name__}: {first_line[:200]}）")
                result = Result(ACCESS_FAILED, EVIDENCE_FAILED + message, error=message)
                try:
                    access, kept = _store(engine, report_id, result)
                except Exception:  # noqa: BLE001 - the database refuses this report: logged below, the run goes on
                    access, kept = ACCESS_FAILED, False
            summary.counts[access] += 1
            summary.report_ids.append(report_id)
            if result.pdf and result.pdf.written:
                summary.saved += 1

            error = redact(result.error)[:MAX_ERROR_CHARS] if result.access == ACCESS_FAILED and result.error else None
            detail = f"report_id={report_id} | access={access} | {result.evidence}"
            if kept:
                detail = (f"report_id={report_id} | access={access} | {KEPT_NOTE} "
                          f"(this try: {result.access}, {result.evidence})")
            elif result.pdf:
                detail += (f" | pages={result.pdf.pages} | bytes={result.pdf.size} | chars={len(result.pdf.text)}"
                           f" | file={'written' if result.pdf.written else 'already saved'}")
            log_activity(STEP, run_id=summary.run_id, keyword_id=report.keyword_id, source=_host(report.url),
                         result_count=1, kept_count=1 if access == ACCESS_FREE else 0, reason=detail,
                         error=None if kept else error, engine=engine)
            echo(f"  [{ACCESS_LABELS.get(access, access)}] #{report_id} {_host(report.url)}  "
                 f"{redact(result.error or result.evidence)}")
    finally:
        if own_fetcher:
            fetcher.close()
        failed = summary.counts[ACCESS_FAILED]
        counted = " ".join(f"{value}={summary.counts[value]}" for value in ACCESS_ORDER if summary.counts[value])
        log_activity(f"{STEP}_run", run_id=summary.run_id, result_count=summary.total,
                     kept_count=summary.counts[ACCESS_FREE],
                     reason=f"{counted or 'no reports'} | saved={summary.saved}",
                     error=f"{failed} reports failed" if failed else None, engine=engine)
    return summary


def explain_unselected(engine, ids: list[int], selected: list[int], settings: FullReportSettings, *,
                       redo: bool) -> list[str]:
    """One line per requested id the run did not handle, with the reason (nothing silent)."""
    lines = []
    with Session(engine) as session:
        for rid in ids:
            if rid in selected:
                continue
            r = session.get(Report, rid)
            if r is None:
                why = "找不到這篇報告"
            elif r.status == STATUS_EXCLUDED:
                why = "已被系統排除"
            elif r.source_type == "upload":
                why = "上傳的報告不處理"
            elif r.relevance_level not in settings.relevance_levels:
                why = f"相關度是「{r.relevance_level or '未判斷'}」，只處理 {'、'.join(settings.relevance_levels)}"
            elif curation.effective_content_type(r, session.get(ReportCuration, rid)) != CONTENT_FULL_REPORT:
                why = "類型不是 Full Report"
            elif r.report_access is not None and not redo:
                why = f"已經試過（{ACCESS_LABELS.get(r.report_access, r.report_access)}）；要再試一次請加 --redo"
            else:
                why = "沒有處理（被 --limit 截掉）"
            lines.append(f"  [略過] #{rid} {why}")
    return lines


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m mir fullreport",
                                     description="找出並保存 Full Report 的免費 PDF（不花 AI 費用，會連到各網站）")
    parser.add_argument("--ids", help="只處理這些報告 id，用逗號分隔，例如 4,18")
    parser.add_argument("--limit", type=int, help="最多處理幾篇")
    parser.add_argument("--redo", action="store_true", help="已經試過的報告也再試一次")
    args = parser.parse_args(argv)
    ids = [int(x) for x in args.ids.split(",") if x.strip()] if args.ids else None
    try:
        s = run_fullreport(ids=ids, limit=args.limit, redo=args.redo, echo=print)
    except SettingsError as exc:
        print(f"設定錯誤：{exc}（已寫入 activity_log）", file=sys.stderr)
        return 1
    for line in s.skipped:
        print(line)
    c = s.counts
    print(f"\nrun_id：{s.run_id}")
    print(f"處理 {s.total} 篇：" + "、".join(f"{ACCESS_LABELS[value]} {c[value]}" for value in ACCESS_ORDER)
          + f"；新存 PDF {s.saved} 份（資料夾：{pdf_dir()}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
