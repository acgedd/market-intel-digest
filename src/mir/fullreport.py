"""Full-report step: look for the free PDF of a relevant Full Report, keep it, and say how it can be obtained.

Runs after the relevance filter. For every report that is not excluded, whose relevance is in
config/fullreport.toml relevance_levels, whose type in use (the client's choice, else the AI's) is Full Report,
that is not an upload, and that was never tried (reports.report_access is NULL) or failed for a reason that may go
away by itself (worth_another_try: timeout, network, HTTP 5xx / 429 / 408, write error, locked database; at most max_retries further tries, counted
in reports.report_retries). Near duplicates (reports.duplicate_of) are left alone. --redo tries every one of them
again. Never tried reports come first: the ones that still wait for their summary, then the others (adopted reports
before the rest, the newest first), then the retries: a limit (max_reports_per_run in the pipeline) can never be used
up by reports that keep failing.

1. The report's own site is on the restricted list (config/extract.toml), or its page answered HTTP 401 / 402
   when it was extracted: access "paid", and nothing is requested at all.
2. Candidates are the links the extract step stored (reports.report_links). A report extracted before that was
   stored has its page read once more here, and the links and the form found on it are stored.
3. The candidates are tried, the ones that name the report best first (title_match.link_scorer), then in their
   stored order, at most max_connections_per_report page and file requests for one report.
   A "pdf" link must answer with a PDF. A "page" link (a download button) is read once: a PDF is taken as it is;
   on an HTML page only its PDF links are added to the candidates (one level, never further) and its form is
   remembered.
   A link that holds a user name or password, or that is not a valid address, is never requested.
4. A downloaded file must start with %PDF-, is parsed in a separate process (page limit, decompression limits, time
   limit; an encrypted or broken file fails), must hold between min_pdf_text_chars and max_pdf_text_chars
   characters of text, and must be the report and not another file of the site (title_match.py; not asked when the
   PDF is the report's own address).
5. The first PDF that passes is written to <MIR_PDF_DIR>/<sha256 of its bytes>.pdf (a temporary name first, then
   renamed; a file that is already there is not written again) and its text is stored in reports.report_text.
   Access "free".
6. Without a PDF the access is, in this order: "form_required" (a form stands before the report: _needs_form),
   "paid" (a link was on the restricted list or asked for a login or payment), "failed", "unknown" (nothing to
   try). The reasons of the attempts that failed are in reports.report_error for all of them.
7. When --redo saves a PDF with another text, the summary stays; it no longer counts as written from the saved PDF
   (reports.summary_pdf_sha256), so the summary step writes it again. The old file is removed unless another report
   uses it or it was saved a moment ago (remove_unreferenced_pdf).

Every request is a plain read made by PoliteFetcher.fetch: restricted list, robots.txt, the guard against
internal addresses (redirects included), the size limit and the pause between two requests to one site all apply.
This module has no other way to reach the network. It never fills in a form, never registers, never pays.

Only reports.* is written: what the client chose (report_curation) is never touched and always wins.
A PDF the client uploaded (reports.pdf_source "upload", full report C) is the client's choice too: such a report is
never selected, also not with --redo, and one that gets such a PDF while the step works on it is left as it is.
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
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import quote, urldefrag

import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from mir import curation
from mir.db import (BASIS_REPORT_PDF, CONTENT_FULL_REPORT, EXTRACT_BLOCKED, EXTRACT_OK, EXTRACT_RESTRICTED,
                    PDF_SOURCE_DOWNLOAD, PDF_SOURCE_UPLOAD, PROJECT_ROOT, STATUS_EXCLUDED, NewsletterUse, Report,
                    ReportCuration, get_engine, has_pdf, init_db, is_pdf_sha256, lock_for_writing, log_activity,
                    new_run_id, redact, summary_is_from_saved_pdf)
from mir.extract import (CredentialsInUrl, DownloadTooLarge, MalformedUrl, PoliteFetcher, RestrictedSite, UnsafeAddress,
                         PageRefused, UnsupportedEncoding, _has_word, _host, _kind, display_url, has_form_script,
                         offers_another_document, parse_pdf_isolated, read_links_and_form, stored_url,
                         timeout_seconds_of)
from mir.settings import (ExtractSettings, FullReportSettings, SettingsError, load_extract_settings,
                          load_fullreport_settings)
from mir.title_match import link_scorer, pdf_matches_title

STEP = "fullreport"
PDF_DIR_ENV = "MIR_PDF_DIR"
PDF_DIR_MODE = 0o700            # the folder of the saved PDFs and each file: the server's own user only
PDF_FILE_MODE = 0o600
PDF_START = b"%PDF-"            # the first bytes of every file that is saved or served
MAX_ERROR_CHARS = 500
MAX_SHOWN_URL_CHARS = 120
MAX_LINK_CHARS = 2000           # a longer link is not requested (what a redirect leads to may be longer)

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
WHY_TOO_LONG = "文字過長"
WHY_OTHER_DOCUMENT = "PDF 與報告不符"
WHY_CREDENTIALS = "連結含帳號密碼"
WHY_MALFORMED = "連結格式不正確"
WHY_ENCODING = "不支援的壓縮格式"
WHY_PAGE = "網頁無法讀取"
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
YOUNG_FILE_SECONDS = 600        # a file this new may belong to a report that is being saved right now
KEPT_NOTE = "retry found no PDF; the saved PDF was kept"
UPLOAD_KEPT_NOTE = "the client uploaded a PDF meanwhile; nothing was changed"

_HTTP_PAID = re.compile(r"HTTP (401|402)")
_HTTP_CODE = re.compile(r"HTTP \d{3}")
_ROBOTS_OUTAGE = re.compile(r"robots\.txt returned HTTP (5\d\d)")       # PoliteFetcher: treated as "everything forbidden"
REASON_SEPARATOR = "；"
_MAY_GO_AWAY = re.compile(rf"{WHY_TIMEOUT}|{WHY_NETWORK}|{WHY_WRITE}|HTTP (?:5\d\d|429|408)\b"
                          rf"|{WHY_STORE}（.*database is locked")


def is_retryable(report_error: str | None) -> bool:
    """True when at least one reason in reports.report_error may go away by itself (timeout, network error, HTTP 5xx,
    429 or 408, the file or the locked database could not be written): that link was never really tried."""
    return any(_MAY_GO_AWAY.match(x) for x in (report_error or "").split(REASON_SEPARATOR))


MAX_REFUSED_FILES = 5           # after so many wrong files a report is not searched again without --redo


def _refused_files(raw: str | None) -> tuple[list[dict], bool]:
    """(the downloads that were not the report, newest last; whether the report is to be searched once more)."""
    try:
        data = json.loads(raw) if raw else {}
        files = [x for x in data.get("files", []) if isinstance(x, dict) and isinstance(x.get("sha256"), str)]
        return files, data.get("search_again") is True
    except (ValueError, AttributeError, TypeError):
        return [], False


def _refused_json(files: list[dict], search_again: bool) -> str | None:
    return json.dumps({"files": files, "search_again": search_again}, ensure_ascii=False) if files else None


def worth_another_try(report_access: str | None, report_error: str | None, retries: int | None,
                      settings: FullReportSettings) -> bool:
    """A later run tries this report again without --redo: it got no PDF, also when a form was found meanwhile, for a
    reason that may go away, and not too often yet."""
    return (report_access in (ACCESS_FAILED, ACCESS_FORM) and is_retryable(report_error)
            and (retries or 0) < settings.max_retries)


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
    url: str                # where the file came from, as it is shown: the final URL without a temporary key
    sha256: str
    size: int
    pages: int | None
    text: str
    written: bool           # False: a file with these bytes was already there
    title: str | None = None        # stored inside the PDF
    link_text: str = ""
    is_own: bool = False            # it is what the report's own address leads to: no doubt that it is the report
    body: bytes = b""               # the file itself, until the report is stored (_store looks whether it is there)


@dataclass
class Result:
    """What the step found out about one report."""
    access: str
    evidence: str
    error: str | None = None            # reports.report_error
    pdf: SavedPdf | None = None
    links: list[dict] | None = None     # set when the report's page was read here: stored in report_links
    form: dict | None = None            # ... with the form found on it
    form_page_url: str | None = None    # access form_required: the page the form is on, as the evidence names it
    landing_form: dict | None = None    # ... and that form, when the page is not the report's own
    page_read: bool = False
    retries: int | None = None          # reports.report_retries after this try
    replaced_sha256: str | None = None  # set by _store: the PDF this one took the place of
    upload_kept: bool = False           # set by _store: the client uploaded a PDF meanwhile, nothing was written
    forget_refused: bool = False        # --redo: the files that were refused before may be tried again
    needs_rewrite: bool = False         # set by _store: the summary that is there was not written from the saved PDF


@dataclass
class FullReportSummary:
    run_id: str
    counts: Counter = field(default_factory=Counter)        # access value written -> reports
    report_ids: list[int] = field(default_factory=list)     # handled, in order
    saved: int = 0                                          # PDF files written by this run
    skipped: list[str] = field(default_factory=list)        # one line per requested id that was not handled, with why
    waiting: int = 0                                        # reports the limit left for a later run
    waiting_for_rewrite: list[int] = field(default_factory=list)   # got a PDF their summary was not written from

    @property
    def total(self) -> int:
        return sum(self.counts.values())


@dataclass
class _Search:
    """State of the search for one report's PDF."""
    fetcher: PoliteFetcher
    settings: FullReportSettings
    title: str | None = None                # the report's title, publisher and host ...
    publisher: str | None = None
    host: str = ""
    own_urls: frozenset[str] = frozenset()  # ... and its own addresses: a PDF found there is the report
    own_page_gated: bool = False            # its page asks for personal data (_needs_form)
    refused: dict[str, str] = field(default_factory=dict)   # sha256 or shown URL of a file that is not the report -> why
    connections: int = 0
    failures: list[str] = field(default_factory=list)
    paid: str | None = None                 # evidence of the first candidate that was refused as paid
    landing_form: tuple[dict, str] | None = None    # (form, URL of the page it is on)
    page_without_pdf: str | None = None     # a download page that was read and offered no PDF
    untried: int = 0                        # candidates left when the connections were used up
    pdf: SavedPdf | None = None

    def can_connect(self) -> bool:
        return self.connections < self.settings.max_connections_per_report


@dataclass(frozen=True)
class _Candidate:
    """A link to try, and what the page it was found on says about it."""
    url: str
    kind: str                   # "pdf" / "page"
    text: str = ""
    gated: bool = False         # that page asks for personal data
    only_pdf: bool = False      # that page has no other link that can be the PDF


def _candidates(links: list[dict], gated: bool) -> list[_Candidate]:
    pdfs = sum(x["kind"] == "pdf" for x in links)
    return [_Candidate(url=x["url"], kind=x["kind"], text=str(x.get("text") or ""), gated=gated,
                       only_pdf=pdfs == 1 if x["kind"] == "pdf" else len(links) == 1) for x in links]


def _shown(url: str) -> str:
    """A URL as it is written into a reason: without a password or a temporary key (extract.display_url), without
    the character that separates two reasons, and cut, so three reasons fit in report_error. Never raises."""
    url = display_url(url).replace(REASON_SEPARATOR, quote(REASON_SEPARATOR))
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


FORM_PAGE_KEY = "page"     # in reports.form_fields: the form was found on this page, not on the report's own


def _stored_form(raw: str | None) -> dict | None:
    """The form of the report's own page, as the extract step stored it. None when there is none, and when the stored
    one is of a download page (it is looked for again)."""
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        return None
    if not isinstance(data, dict) or FORM_PAGE_KEY in data:
        return None
    form = {key: [str(x) for x in data.get(key, []) if isinstance(x, (str, int, float))]
            if isinstance(data.get(key), list) else [] for key in ("signals", "fields", "cta")}
    return form if any(form.values()) else None


NO_FORM: dict = {"signals": [], "fields": [], "cta": []}


def _needs_form(form: dict | None) -> bool:
    """A page that asks for personal data before it gives the report: it has a form (or the script of a form
    service) AND a button that offers the report. One of the two alone is a tracker, a newsletter box or a button
    that does something else."""
    return bool(form and form["signals"] and form["cta"])


def _form_evidence(form: dict, url: str) -> str:
    parts = []
    if form["signals"]:
        parts.append("表單：" + "、".join(form["signals"]))
    if form["cta"]:
        parts.append("按鈕「" + "」「".join(form["cta"][:2]) + "」")
    return f"需要填表單才能取得（{'；'.join(parts) or '頁面上有表單'}）：{display_url(url)}"


def _pdf_problem(reason: str) -> str:
    """Why parse_pdf_isolated refused a file, in the client's words (the parser's own reason is kept after it)."""
    detail = reason.removeprefix("PDF: ")[:160]
    if "PdfLimitError" in reason and "pages (limit" in reason:
        return f"{WHY_TOO_MANY_PAGES}（{detail}）"
    return f"{WHY_UNREADABLE}（{detail}）"


def _write_pdf(body: bytes, sha256: str) -> bool:
    """Put the bytes at pdf_path(sha256). True if a file was written, False if it was already there (it is then marked
    as just used, so remove_unreferenced_pdf leaves it alone until this report is stored).
    Written under a temporary name in the same folder and renamed, so a half-written file never has the final
    name; the temporary file is removed if anything goes wrong. Raises OSError."""
    target = pdf_path(sha256)
    if target.is_file():
        try:
            os.utime(target)
            return False
        except FileNotFoundError:       # removed between the two lines: write it again
            pass
    target.parent.mkdir(mode=PDF_DIR_MODE, parents=True, exist_ok=True)
    temporary = target.with_name(f".{sha256}.{uuid.uuid4().hex}.tmp")
    try:
        # only the server's own user may read a saved PDF (the modes are ignored on Windows)
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), PDF_FILE_MODE)
        with os.fdopen(fd, "wb") as out:
            out.write(body)
        os.replace(temporary, target)
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return True


# More than 100 spaces or 40 digits in a row: no text a person wrote. They only make every later step slower.
_LONG_SPACE = re.compile(r"(?<![^\S\n])([^\S\n]{100})[^\S\n]++")
_LONG_NUMBER = re.compile(r"(?<!\d)(\d{40})\d++")


def storable(text: str) -> str:
    """Text as the database can hold it. What a PDF parser returns may hold NUL characters and halves of
    surrogate pairs, which SQLite (UTF-8) refuses: NUL is dropped, what cannot be UTF-8 becomes "?". Absurd runs
    of spaces and digits are cut to 100 and 40."""
    text = text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    return _LONG_NUMBER.sub(r"\1", _LONG_SPACE.sub(r"\1", text))


def remove_unreferenced_pdf(engine, sha256: str, *, report_id: int, run_id: str | None = None,
                            saved_at: datetime | None = None) -> bool:
    """Delete a saved file no report uses any more. True when no such file is left.

    Another process may be saving the same file for its report at this moment: the file comes first, the report's row
    after it. Two things keep that report from pointing to a file that is gone. The look for other reports and the
    removal happen under one write lock, and _store looks under the same lock whether its file is still there and
    writes it again if not. And for a program that stores a report in another way, a file that was written or used
    (_write_pdf) in the last YOUNG_FILE_SECONDS stays.
    saved_at (UTC): the caller's own report was the last to save the file, at this time. A file that nobody has used
    since is removed however young it is. Never raises: a file that cannot be removed is logged (without its folder)
    and stays."""
    try:
        young = False
        with Session(engine) as session, session.begin():
            lock_for_writing(session)
            if session.scalar(select(Report.id).where(Report.pdf_sha256 == sha256).limit(1)) is not None:
                return False
            path = pdf_path(sha256)
            if path.exists():
                used = path.stat().st_mtime
                young = (time.time() - used < YOUNG_FILE_SECONDS
                         and (saved_at is None or used > saved_at.replace(tzinfo=UTC).timestamp()))
            if not young:
                path.unlink(missing_ok=True)
        if young:
            log_activity(STEP, run_id=run_id, result_count=1, kept_count=1, engine=engine,
                         reason=f"report_id={report_id} | old PDF file kept: saved or used a moment ago")
        return not young
    except Exception as exc:  # noqa: BLE001 - an old file that stays is no reason to fail the report
        log_activity(STEP, run_id=run_id, result_count=1, kept_count=0, reason=f"report_id={report_id} | old PDF",
                     error=f"舊的 PDF 檔案刪不掉（{type(exc).__name__}）", engine=engine)
        return False


def _other_document(url: str, why: str) -> str:
    return f"{WHY_OTHER_DOCUMENT}：{_shown(url)}（{why}）"


def _check_and_save(search: _Search, body: bytes, final_url: str, candidate: _Candidate) -> None:
    """Parse a downloaded PDF and, if it passes, save it (search.pdf). Otherwise one more failure.
    candidate: the link it was asked for with; final_url: where it came from after redirects."""
    if not body.startswith(PDF_START):
        search.failures.append(f"{WHY_NOT_PDF}：{_shown(final_url)}")
        return
    extract_settings: ExtractSettings = search.fetcher.settings
    outcome = parse_pdf_isolated(body, final_url, extract_settings)
    if outcome.status != EXTRACT_OK:
        search.failures.append(f"{_pdf_problem(outcome.reason)}：{_shown(final_url)}")
        return
    text = storable(outcome.text or "")
    if len(text) < search.settings.min_pdf_text_chars:
        search.failures.append(f"{WHY_NO_TEXT}（只有 {len(text)} 字，可能是掃描檔或封面）：{_shown(final_url)}")
        return
    if len(text) > search.settings.max_pdf_text_chars:
        search.failures.append(f"{WHY_TOO_LONG}：{_shown(final_url)}")
        return
    urls = tuple(dict.fromkeys(urldefrag(url)[0] for url in (candidate.url, final_url)))
    is_own = bool(search.own_urls.intersection(urls))
    if not is_own and not pdf_matches_title(
            search.title, link_text=candidate.text, urls=urls, pdf_title=outcome.title, text=text,
            settings=search.settings, host=search.host, publisher=search.publisher, gated=candidate.gated,
            only_pdf=candidate.only_pdf):
        search.failures.append(f"{WHY_OTHER_DOCUMENT}：{_shown(final_url)}")
        return
    sha256 = hashlib.sha256(body).hexdigest()
    if not is_own and sha256 in search.refused:         # the same file behind another address
        search.failures.append(_other_document(final_url, search.refused[sha256]))
        return
    try:
        written = _write_pdf(body, sha256)
    except OSError as exc:          # the path stays out of the reason: it is shown to the client
        search.failures.append(f"{WHY_WRITE}（{type(exc).__name__}）：{_shown(final_url)}")
        return
    search.pdf = SavedPdf(url=display_url(stored_url(candidate.url, final_url)), sha256=sha256, size=len(body),
                          pages=outcome.pages, text=text, written=written, is_own=is_own, body=body,
                          title=storable(outcome.title or "")[:MAX_ERROR_CHARS] or None, link_text=candidate.text)


def _link_problem(fetcher: PoliteFetcher, url: str) -> str | None:
    """Why a link is not requested at all, or None. A link to a restricted site is not a problem of the link:
    fetch() answers it without connecting."""
    if len(url) > MAX_LINK_CHARS:
        return WHY_MALFORMED
    try:
        fetcher.vet(url)
    except CredentialsInUrl:
        return WHY_CREDENTIALS
    except MalformedUrl:
        return WHY_MALFORMED
    except UnsafeAddress:               # the scheme, or no host
        return WHY_SCHEME
    except RestrictedSite:
        return None
    return None


def _fetch(search: _Search, url: str):
    """One connection. Returns (body, final URL, content type), or None after noting why there is no answer.
    Anything unexpected is raised to the caller (the report is then written as failed)."""
    refused = _link_problem(search.fetcher, url)
    if refused:                         # nothing is requested: not a connection
        search.failures.append(f"{refused}：{_shown(url)}")
        return None
    search.connections += 1
    try:
        early, body, final_url, content_type = search.fetcher.fetch(url)
    except UnsafeAddress as exc:
        search.failures.append(f"{WHY_INTERNAL}（{exc}）：{_shown(url)}")
        return None
    except CredentialsInUrl as exc:     # a redirect leads there
        search.failures.append(f"{WHY_CREDENTIALS}：{_shown(exc.url)}")
        return None
    except MalformedUrl:                # ... or to an address that is none
        search.failures.append(f"{WHY_MALFORMED}：{_shown(url)}")
        return None
    except UnsupportedEncoding as exc:
        search.failures.append(f"{WHY_ENCODING}（{exc.encoding}）：{_shown(url)}")
        return None
    except DownloadTooLarge as exc:
        search.failures.append(f"{WHY_TOO_LARGE}（{exc}）：{_shown(url)}")
        return None
    except httpx.TimeoutException as exc:
        seconds = timeout_seconds_of(exc, search.fetcher.settings)
        search.failures.append(f"{WHY_TIMEOUT}（{seconds:g} 秒）：{_shown(url)}")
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
    elif early.status == EXTRACT_BLOCKED and (outage := _ROBOTS_OUTAGE.match(reason)):
        search.failures.append(f"HTTP {outage.group(1)}（robots.txt）：{where}")      # an outage, not a refusal
    elif early.status == EXTRACT_BLOCKED and "robots.txt" in reason:
        search.failures.append(f"{WHY_ROBOTS}：{where}")
    elif code:
        search.failures.append(f"{code.group(0)}：{where}")
    elif "redirects" in reason:
        search.failures.append(f"{WHY_REDIRECTS}：{where}")
    else:
        search.failures.append(f"{reason[:160] or early.status}：{where}")
    return None


def _read_page(search: _Search, body: bytes, final_url: str) -> tuple[list[dict], dict | None] | None:
    """(links, form) of an HTML page, or None after noting why it cannot be read."""
    try:
        return read_links_and_form(body, final_url, search.settings, search.fetcher.settings, title=search.title)
    except PageRefused as exc:
        search.failures.append(f"{WHY_PAGE}（{exc.problem}）：{_shown(final_url)}")
        return None


def _asks_for_data(search: _Search, link_text: str, body: bytes, form: dict | None, pdf_links: list[dict]) -> bool:
    """A landing page that wants personal data before it gives the report. Behind a link that offered the report, a
    form with an email field, or the script that loads such a form, is enough when the page has no PDF at all."""
    if _needs_form(form):
        return True
    if pdf_links or not _has_word(link_text, search.settings.link_words):
        return False
    return (form is not None and "form" in form["signals"]) or has_form_script(body, search.settings)


def _try_candidates(search: _Search, candidates: list[_Candidate]) -> None:
    """Try the candidates until a PDF is saved or the connections are used up: the ones that name the report best
    first, so unrelated files of a page cannot use the connections up; equals in their order. PDF links found on a
    download page join the queue; a page found on such a page is never followed."""
    score = link_scorer(search.title, search.settings, search.host, search.publisher)

    def in_order(found: list[_Candidate]) -> list[_Candidate]:
        return sorted(found, key=lambda c: -score(c.text, c.url)) if score else found
    queue = in_order(list(candidates))
    tried: set[str] = set()
    while queue and search.pdf is None and search.can_connect():
        candidate = queue.pop(0)
        if candidate.url in tried:
            continue
        tried.add(candidate.url)
        if display_url(candidate.url) in search.refused:        # known not to be the report: not requested again
            search.failures.append(_other_document(candidate.url, search.refused[display_url(candidate.url)]))
            continue
        answer = _fetch(search, candidate.url)
        if answer is None:
            continue
        body, final_url, content_type = answer
        found = _kind(content_type, body)
        if found == "pdf":
            _check_and_save(search, body, final_url, candidate)
        elif candidate.kind == "page" and found == "html":
            if offers_another_document("", final_url, search.title, search.settings):     # it led to a sample
                if search.page_without_pdf is None:
                    search.page_without_pdf = final_url
                continue
            found_there = _read_page(search, body, final_url)
            if found_there is None:
                continue
            links, form = found_there
            pdf_links = [x for x in links if x["kind"] == "pdf"]
            queue = in_order(queue + _candidates(pdf_links, gated=search.own_page_gated or _needs_form(form)))
            if search.landing_form is None and _asks_for_data(search, candidate.text, body, form, pdf_links):
                search.landing_form = (form or NO_FORM, final_url)
            if not pdf_links and search.page_without_pdf is None:
                search.page_without_pdf = final_url
        else:
            search.failures.append(f"{WHY_NOT_PDF}：{_shown(final_url)}")
    search.untried = len({c.url for c in queue} - tried)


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

    search = _Search(fetcher, settings, title=report.title, publisher=report.publisher, host=_host(page_url),
                     own_urls=frozenset(urldefrag(url)[0] for url in (report.url, page_url)))
    for file in _refused_files(report.pdf_refused)[0]:
        search.refused |= {file["sha256"]: str(file.get("reason")), str(file.get("url")): str(file.get("reason"))}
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
                result.page_read, result.links = True, [{"url": stored_url(page_url, final_url), "text": "",
                                                          "kind": "pdf"}]
                search.own_urls |= {urldefrag(final_url)[0]}
                _check_and_save(search, body, final_url, _Candidate(page_url, "pdf"))
            elif found == "html" and (found_there := _read_page(search, body, final_url)) is not None:
                result.page_read = True
                search.host = _host(final_url)
                result.links, result.form = candidates, page_form = found_there
    search.own_page_gated = _needs_form(page_form)
    if search.pdf is None:
        _try_candidates(search, _candidates(candidates, gated=search.own_page_gated))

    if search.pdf is not None:
        result.access, result.evidence, result.pdf = ACCESS_FREE, EVIDENCE_FREE + search.pdf.url, search.pdf
    elif _needs_form(page_form):
        result.access, result.evidence = ACCESS_FORM, _form_evidence(page_form, page_url)
        result.form_page_url = display_url(page_url)
    elif search.landing_form:
        result.access, result.evidence = ACCESS_FORM, _form_evidence(*search.landing_form)
        result.landing_form, result.form_page_url = search.landing_form[0], display_url(search.landing_form[1])
    elif search.paid:
        result.access, result.evidence = ACCESS_PAID, search.paid
    elif search.failures:
        result.access, result.evidence = ACCESS_FAILED, EVIDENCE_FAILED + search.failures[0]
    elif search.page_without_pdf:
        result.evidence = EVIDENCE_NO_PDF_ON_PAGE + display_url(search.page_without_pdf)
    elif search.untried:
        result.evidence = (f"已達每篇報告的連線上限（{settings.max_connections_per_report} 次），"
                           f"還有 {search.untried} 個連結沒有試")
    if search.pdf is None and search.failures:      # also next to form_required and paid: what was tried, and why not
        result.error = REASON_SEPARATOR.join(search.failures)
    return result


# ---------- run ----------

def select_report_ids(session: Session, settings: FullReportSettings, ids: list[int] | None = None,
                      redo: bool = False) -> list[int]:
    """Relevant Full Reports (the type in use: the client's choice, else the AI's) that are not excluded and not
    uploads and not near duplicates of another report, and that have no PDF the client uploaded. With redo all of
    them, in id order. Without it those never
    tried: first the ones without a summary, in id order (it is written after this step, from the PDF if there is
    one), then the others in curation.in_order_of_use(). Last the failed ones worth another try and those whose PDF
    was refused while another candidate is left (reject_pdf), the least often tried first, then in id order."""
    stmt = (select(Report.id, Report.report_access, Report.report_error, Report.report_retries, Report.pdf_refused,
                   Report.summary.is_not(None).label("summarized"))
            .outerjoin(ReportCuration, ReportCuration.report_id == Report.id)
            .outerjoin(NewsletterUse, NewsletterUse.report_id == Report.id)
            .where(Report.status != STATUS_EXCLUDED,
                   Report.relevance_level.in_(settings.relevance_levels),
                   curation.effective_column(curation.FIELD_CONTENT_TYPE) == CONTENT_FULL_REPORT,
                   func.coalesce(Report.source_type, "") != "upload",
                   func.coalesce(Report.pdf_source, "") != PDF_SOURCE_UPLOAD,
                   Report.duplicate_of.is_(None)))
    if ids is not None:
        stmt = stmt.where(Report.id.in_(ids))
    if redo:
        return [row.id for row in session.execute(stmt.order_by(Report.id))]
    stmt = stmt.where(or_(Report.report_access.is_(None),
                          and_(Report.report_access.in_((ACCESS_FAILED, ACCESS_FORM)),
                               Report.report_error.is_not(None))))
    found = session.execute(stmt.order_by(*curation.in_order_of_use())).all()
    first = [row for row in found if row.report_access is None]
    again = [row for row in found if row.report_access is not None and (
        _refused_files(row.pdf_refused)[1]
        or worth_another_try(row.report_access, row.report_error, row.report_retries, settings))]
    return [row.id for row in (*sorted((row for row in first if not row.summarized), key=lambda row: row.id),
                               *(row for row in first if row.summarized),
                               *sorted(again, key=lambda row: (row.report_retries or 0, row.id)))]


def _store(engine, report_id: int, result: Result) -> tuple[str, bool]:
    """Write one result. Returns (access written, whether an earlier saved PDF was kept instead)."""
    with Session(engine) as session, session.begin():
        lock_for_writing(session)               # the client may be uploading a PDF to this report right now
        r = session.get(Report, report_id)
        if r.pdf_source == PDF_SOURCE_UPLOAD:   # ... or did while this step was busy: that PDF and its state win
            result.upload_kept = True
            return r.report_access or ACCESS_UNKNOWN, True
        if result.pdf:
            _write_pdf(result.pdf.body, result.pdf.sha256)      # removed since it was saved? (remove_unreferenced_pdf)
        if result.page_read:
            r.report_links = json.dumps(result.links or [], ensure_ascii=False)
            r.form_fields = json.dumps(result.form, ensure_ascii=False) if result.form else None
        pdf = result.pdf
        r.report_retries = result.retries
        # searched: what was refused stays known, and another search needs another refusal
        r.pdf_refused = None if result.forget_refused else _refused_json(_refused_files(r.pdf_refused)[0], False)
        if pdf is None and has_pdf(r):          # a retry that found nothing never throws a saved PDF away
            return r.report_access or ACCESS_FREE, True
        note = redact(result.error)[:MAX_ERROR_CHARS] if result.error else None
        same_text = bool(pdf and has_pdf(r) and r.report_text == pdf.text)
        if pdf and has_pdf(r) and r.pdf_sha256 != pdf.sha256:
            result.replaced_sha256 = r.pdf_sha256
            if r.summary_basis == BASIS_REPORT_PDF:
                # the summary goes with its text: the same text in other bytes is still its source, another text is
                # not (the summary then stays until the summary step has written a new one)
                r.summary_pdf_sha256 = (pdf.sha256 if same_text and summary_is_from_saved_pdf(r)
                                        else r.summary_pdf_sha256 or r.pdf_sha256)
        if pdf and (pdf.is_own or same_text and r.pdf_checked_sha256 == r.pdf_sha256):
            r.pdf_checked_sha256 = pdf.sha256       # what was found out about this text holds for it in other bytes
        r.pdf_title = pdf.title if pdf else None
        r.pdf_link_text = pdf.link_text or None if pdf else None
        if same_text:
            note = r.report_error               # why this text was not read still holds (the cost cap)
        else:
            r.full_text_tries = None
        r.report_access = result.access
        r.access_evidence = redact(result.evidence)
        r.form_page_url = redact(result.form_page_url)
        if result.landing_form:                 # what that page asks for is what the client has to fill in
            r.form_fields = json.dumps({**result.landing_form, FORM_PAGE_KEY: result.form_page_url}, ensure_ascii=False)
        elif not result.page_read and r.form_fields and _stored_form(r.form_fields) is None:
            r.form_fields = None                # of a download page that no longer asks for anything
        r.report_error = note
        r.pdf_url = pdf.url if pdf else None
        r.pdf_sha256 = pdf.sha256 if pdf else None
        r.pdf_bytes = pdf.size if pdf else None
        r.pdf_pages = pdf.pages if pdf else None
        r.pdf_source = PDF_SOURCE_DOWNLOAD if pdf else None
        r.pdf_fetched_at = datetime.now(UTC) if pdf else None
        r.report_text = pdf.text if pdf else None
        result.needs_rewrite = bool(pdf and r.summary and not note and not summary_is_from_saved_pdf(r))
        return result.access, False


def reject_pdf(engine, report_id: int, sha256: str, reason: str, *, run_id: str | None = None) -> str | None:
    """The saved PDF turned out not to be the report (identity.py): take it away as if it had never matched. The
    report gets the reason, and "form_required" when its page asks for personal data, else "failed". The file is
    remembered (pdf_refused). If the report has another candidate, the next run of this step searches once more
    without the refused files, until MAX_REFUSED_FILES were wrong; else only --redo looks again. A summary that is
    there stays. Returns report_error, or None (nothing changed) when the report has another PDF by now, or one the
    client uploaded: this is looked at under the write lock."""
    with Session(engine) as session, session.begin():
        lock_for_writing(session)               # the client may be uploading a PDF to this report right now
        r = session.get(Report, report_id)
        if r is None or r.pdf_sha256 != sha256 or r.pdf_source != PDF_SOURCE_DOWNLOAD:
            return None
        why = " ".join(reason.replace(REASON_SEPARATOR, "，").split())[:200]
        error = redact(_other_document(r.pdf_url or "", why))[:MAX_ERROR_CHARS]
        files = [x for x in _refused_files(r.pdf_refused)[0] if x["sha256"] != sha256]
        files = [*files, {"sha256": sha256, "url": (r.pdf_url or "")[:MAX_LINK_CHARS], "reason": redact(why)}]
        urls = {x.get("url") for x in files}
        others = any(display_url(x["url"]) not in urls for x in _stored_links(r.report_links) or [])
        r.pdf_refused = _refused_json(files[-MAX_REFUSED_FILES:], others and len(files) < MAX_REFUSED_FILES)
        form, saved_at = _stored_form(r.form_fields), r.pdf_fetched_at
        if _needs_form(form):
            r.report_access, r.access_evidence = ACCESS_FORM, redact(_form_evidence(form, r.final_url or r.url))
            r.form_page_url = redact(display_url(r.final_url or r.url))
        else:
            r.report_access, r.access_evidence = ACCESS_FAILED, EVIDENCE_FAILED + error
        r.report_error = error
        r.pdf_url = r.pdf_sha256 = r.pdf_bytes = r.pdf_pages = r.pdf_source = r.pdf_fetched_at = None
        r.pdf_title = r.pdf_link_text = r.pdf_checked_sha256 = None
        r.report_text = r.full_text_tries = None
    remove_unreferenced_pdf(engine, sha256, report_id=report_id, run_id=run_id, saved_at=saved_at)
    return error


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
        selected = select_report_ids(session, settings, ids, redo)
    todo = selected[:limit] if limit else selected
    summary.waiting = len(selected) - len(todo)
    if ids:
        summary.skipped = explain_unselected(engine, ids, todo, settings, redo=redo)

    try:
        for report_id in todo:
            with Session(engine, expire_on_commit=False) as session:
                report = session.get(Report, report_id)
            if redo:
                report.pdf_refused = None           # only here, for the search; _store writes it
            try:
                result = find_full_report(report, fetcher, settings)
            except Exception as exc:  # noqa: BLE001 - one report never stops the run; written as failed below
                message = redact(f"{type(exc).__name__}: {exc}")
                result = Result(ACCESS_FAILED, EVIDENCE_FAILED + message[:200], error=message)
            result.forget_refused = redo
            if not redo and report.report_access is not None:       # --redo starts counting again
                after_refusal = _refused_files(report.pdf_refused)[1]       # no failed download: not counted
                result.retries = report.report_retries if after_refusal else (report.report_retries or 0) + 1
            try:
                access, kept = _store(engine, report_id, result)
            except Exception as exc:  # noqa: BLE001 - a result that cannot be written is one failed report too
                if isinstance(exc, OSError) and result.pdf:     # the file; its path is in the error, not in the reason
                    message = f"{WHY_WRITE}（{type(exc).__name__}）：{_shown(result.pdf.url)}"
                else:
                    # only the first line: the rest of a database error repeats the values it was given
                    first_line = (storable(str(exc)).strip().splitlines() or [""])[0]
                    message = redact(f"{WHY_STORE}（{type(exc).__name__}: {first_line[:200]}）")
                unstored, result = result.pdf, Result(ACCESS_FAILED, EVIDENCE_FAILED + message, error=message,
                                                      retries=result.retries, forget_refused=redo)
                if unstored and unstored.written:
                    remove_unreferenced_pdf(engine, unstored.sha256, report_id=report_id, run_id=summary.run_id)
                try:
                    access, kept = _store(engine, report_id, result)
                except Exception:  # noqa: BLE001 - the database refuses this report: logged below, the run goes on
                    access, kept = ACCESS_FAILED, False
            summary.counts[access] += 1
            summary.report_ids.append(report_id)
            if result.pdf and result.pdf.written and not result.upload_kept:
                summary.saved += 1
            if result.needs_rewrite:
                summary.waiting_for_rewrite.append(report_id)
            if result.replaced_sha256:
                remove_unreferenced_pdf(engine, result.replaced_sha256, report_id=report_id, run_id=summary.run_id)

            error = redact(result.error)[:MAX_ERROR_CHARS] if result.access == ACCESS_FAILED and result.error else None
            detail = f"report_id={report_id} | access={access} | {result.evidence}"
            if result.upload_kept and result.pdf and result.pdf.written:
                remove_unreferenced_pdf(engine, result.pdf.sha256, report_id=report_id, run_id=summary.run_id,
                                        saved_at=datetime.now(UTC))
            if kept:
                detail = (f"report_id={report_id} | access={access} | "
                          f"{UPLOAD_KEPT_NOTE if result.upload_kept else KEPT_NOTE} "
                          f"(this try: {result.access}, {result.evidence})")
            elif result.pdf:
                detail += (f" | pages={result.pdf.pages} | bytes={result.pdf.size} | chars={len(result.pdf.text)}"
                           f" | file={'written' if result.pdf.written else 'already saved'}"
                           + (" | summary not written from this PDF yet" if result.needs_rewrite else ""))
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
                     reason=f"{counted or 'no reports'} | saved={summary.saved}"
                            + (f" | waiting={summary.waiting}" if summary.waiting else ""),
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
            elif r.pdf_source == PDF_SOURCE_UPLOAD:
                why = "PDF 是自己上傳的，不會重新下載"
            elif r.duplicate_of is not None:
                why = f"和 #{r.duplicate_of} 近似重複，不處理"
            elif (r.report_access is not None and not redo
                  and not _refused_files(r.pdf_refused)[1]
                  and not worth_another_try(r.report_access, r.report_error, r.report_retries, settings)):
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
          + f"；新存 PDF {s.saved} 份（資料夾：{pdf_dir()}）"
          + (f"；還有 {s.waiting} 篇沒有處理" if s.waiting else ""))
    if s.waiting_for_rewrite:
        print("這些報告的摘要還不是依現在的 PDF 寫的，之後的摘要步驟會重寫（python -m mir.summarize）："
              + "、".join(f"#{rid}" for rid in s.waiting_for_rewrite))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
