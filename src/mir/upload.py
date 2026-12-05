"""s20 upload: checks for an uploaded (internal purchase) report, text extraction, background processing.

The original file is never stored: the route keeps it in memory, extract_text() reads it, and only the text is
saved. Confidential is decided by this code (file name and document properties), never by the AI, and nothing
that was in a rejected file (name, property value, text) is logged.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import re
import tomllib
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from mir.db import (DATE_OK, EXTRACT_OK, PROJECT_ROOT, STATUS_FILTERED_OUT, STATUS_SUMMARIZED, Report, init_db,
                    log_activity, redact)

UPLOAD_SETTINGS_PATH = PROJECT_ROOT / "config" / "upload.toml"
INTERNAL_LIBRARY = "Internal Insight"
MIB = 1024 * 1024
NEW_FORMATS = {".docx", ".pptx", ".xlsx"}
OLD_FORMATS = {".doc": ".docx", ".ppt": ".pptx", ".xls": ".xlsx"}
MACRO_FORMATS = {".docm", ".pptm", ".xlsm"}
OFFICE_MAIN_PART = {".docx": "word/document.xml", ".pptx": "ppt/presentation.xml", ".xlsx": "xl/workbook.xml"}
OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
CONFIDENTIAL = re.compile("confidential|機密", re.IGNORECASE)
MSIP_NAME = re.compile(r"^MSIP_Label_.*_Name$", re.IGNORECASE)
SHAREPOINT_HOST = "sharepoint.com"


@dataclass(frozen=True)
class UploadSettings:
    max_file_mb: float
    max_unzipped_mb: float
    form_slack_mb: float
    max_zip_entries: int
    max_license_chars: int
    max_title_chars: int
    max_publisher_chars: int
    stale_processing_hours: float

    @property
    def max_file_bytes(self) -> int:
        return int(self.max_file_mb * MIB)

    @property
    def max_body_bytes(self) -> int:
        """The whole request body: the file limit plus room for the form fields and multipart overhead."""
        return self.max_file_bytes + int(self.form_slack_mb * MIB)


def load_upload_settings(path: Path = UPLOAD_SETTINGS_PATH) -> UploadSettings:
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    names = [f.name for f in dataclasses.fields(UploadSettings)]
    missing = [k for k in names if k not in data]
    if missing:
        raise ValueError(f"{Path(path).name}：缺少 {', '.join(missing)}")
    ints = {"max_zip_entries", "max_license_chars", "max_title_chars", "max_publisher_chars"}
    return UploadSettings(**{k: (int(data[k]) if k in ints else float(data[k])) for k in names})


class UploadError(Exception):
    """A rejected upload: HTTP status, code (API 合約) and a plain Chinese message. `log` is what the activity
    row says; it never holds the file name, a property value or any text from the file."""

    def __init__(self, status: int, code: str, detail: str, *, log: str | None = None, extra: dict | None = None):
        super().__init__(detail)
        self.status, self.code, self.detail, self.extra = status, code, detail, extra or {}
        self.log = log or f"拒絕：{code}"


# ---------- form fields ----------

def clean_text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def parse_published_at(raw: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise UploadError(422, "invalid_field", "發布日期格式要是 YYYY-MM-DD")
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        raise UploadError(422, "invalid_field", "發布日期不是正確的日期") from None
    if day.toordinal() > datetime.now(UTC).date().toordinal() + 1:       # a day of slack for time zones
        raise UploadError(422, "future_date", "發布日期不能晚於今天")
    return day


def check_sharepoint_url(raw: str) -> str | None:
    link = raw.strip()
    if not link:
        return None
    bad = UploadError(422, "bad_sharepoint_url", "SharePoint 連結只接受 https:// 開頭、網域是 sharepoint.com 的網址")
    if len(link) > 2048 or any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in link):
        raise bad
    try:
        parts = urlsplit(link)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        raise bad from None
    if parts.scheme != "https" or "@" in parts.netloc or port not in (None, 443):
        raise bad
    if host != SHAREPOINT_HOST and not host.endswith("." + SHAREPOINT_HOST):
        raise bad
    return link


def file_extension(filename: str) -> str:
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    return "." + name.rsplit(".", 1)[1].lower() if "." in name else ""


def check_extension(ext: str) -> None:
    if ext in OLD_FORMATS:
        raise UploadError(415, "old_format", f"舊格式 {ext} 不收，請另存成 {OLD_FORMATS[ext]} 再上傳")
    if ext in MACRO_FORMATS:
        raise UploadError(415, "macro", "含巨集的檔案不收，請另存成不含巨集的格式")
    if ext not in NEW_FORMATS and ext != ".pdf":
        raise UploadError(415, "unsupported_type", "只收 PDF、PowerPoint（.pptx）、Word（.docx）、Excel（.xlsx）")


# ---------- the file itself ----------

def _mismatch() -> UploadError:
    return UploadError(415, "type_mismatch", "副檔名和檔案內容不符")


def _encrypted() -> UploadError:
    return UploadError(422, "encrypted", "檔案有密碼保護，請先解除密碼再上傳")


def _utf16(text: str) -> bytes:
    return text.encode("utf-16-le")


def _bomb() -> UploadError:
    return UploadError(422, "bad_structure", "檔案結構異常（解壓後太大或檔案數過多），已拒絕")


def _check_infos(infos, settings: UploadSettings) -> None:
    """Zip headers only; nothing is decompressed. Over the limits is a zip bomb."""
    if len(infos) > settings.max_zip_entries or sum(i.file_size for i in infos) > settings.max_unzipped_mb * MIB:
        raise _bomb()


def _read_member(z: zipfile.ZipFile, name: str, limit: int = MIB) -> bytes:
    """One zip member, never more than `limit` bytes decompressed: a longer one is rejected, not truncated."""
    with z.open(name) as member:
        data = member.read(limit + 1)
    if len(data) > limit:
        raise _bomb()
    return data


def detect_kind(data: bytes, ext: str, settings: UploadSettings | None = None) -> str:
    """"pdf", "office" or "encrypted_office". Raises 415 for a mismatch and for a macro-enabled file.
    The zip limits are checked before any member is read, and every read is bounded."""
    if ext == ".pdf":
        if b"%PDF-" not in data[:1024]:
            raise _mismatch()
        return "pdf"
    if data[:8] == OLE_MAGIC:
        if _utf16("EncryptionInfo") in data and _utf16("EncryptedPackage") in data:
            return "encrypted_office"
        raise _mismatch()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            _check_infos(z.infolist(), settings or load_upload_settings())
            names = set(z.namelist())
            if "[Content_Types].xml" not in names or OFFICE_MAIN_PART[ext] not in names:
                raise _mismatch()
            if b"macroEnabled" in _read_member(z, "[Content_Types].xml"):
                raise UploadError(415, "macro", "含巨集的檔案不收，請另存成不含巨集的格式")
    except zipfile.BadZipFile:
        raise _mismatch() from None
    return "office"


def check_zip_limits(data: bytes, settings: UploadSettings) -> None:
    """Headers only, nothing is unzipped. Over the limits is a zip bomb."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
    except zipfile.BadZipFile:
        raise UploadError(422, "bad_structure", "檔案已損壞，讀不出來") from None
    _check_infos(infos, settings)


def _safe_xml(raw: bytes):
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    return etree.fromstring(raw, parser)


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


CORE_LABELS = {"title": "標題", "subject": "主旨", "keywords": "關鍵字", "category": "類別", "description": "註解"}


def office_confidential_property(data: bytes, settings: UploadSettings | None = None) -> str | None:
    """Label of the first document property (core, app, custom) that says confidential, else None.
    Raises UploadError (zip bomb) before any part is read; a part over 1 MiB is rejected too."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        _check_infos(z.infolist(), settings or load_upload_settings())
        names = set(z.namelist())

        def read(name: str) -> bytes | None:
            return _read_member(z, name) if name in names else None

        raw = read("docProps/core.xml")
        if raw:
            for el in _safe_xml(raw):
                label = CORE_LABELS.get(_local(el.tag))
                if label and CONFIDENTIAL.search("".join(el.itertext())):
                    return label
        raw = read("docProps/app.xml")
        if raw:
            for el in _safe_xml(raw):
                if _local(el.tag) in ("Company", "Manager") and CONFIDENTIAL.search("".join(el.itertext())):
                    return "文件屬性"
        raw = read("docProps/custom.xml")
        if raw:
            for el in _safe_xml(raw):
                if _local(el.tag) == "property" and CONFIDENTIAL.search("".join(el.itertext())):
                    return "敏感度標籤" if MSIP_NAME.match(el.get("name") or "") else "自訂屬性"
    return None


def pdf_confidential_property(data: bytes) -> str | None:
    try:
        from pypdf import PdfReader
        meta = PdfReader(io.BytesIO(data)).metadata
        if not meta:
            return None
        for key, label in (("/Title", "Title"), ("/Subject", "Subject"), ("/Keywords", "Keywords")):
            if CONFIDENTIAL.search(str(meta.get(key) or "")):
                return label
    except Exception:  # noqa: BLE001 - a PDF pypdf cannot read is rejected later by the structure step
        return None
    return None


def check_not_confidential(filename: str, data: bytes, kind: str, settings: UploadSettings | None = None) -> None:
    """Names and properties only. The text of the file is never read for this (see D11)."""
    if CONFIDENTIAL.search(filename or ""):
        raise UploadError(422, "confidential_filename", "檔名有標示機密（Confidential 或「機密」），已拒絕",
                          log="拒絕：標示機密")
    if kind == "encrypted_office":
        return
    try:
        label = pdf_confidential_property(data) if kind == "pdf" else office_confidential_property(data, settings)
    except UploadError:
        raise
    except Exception:  # noqa: BLE001 - broken XML in a property part: the structure step reports it
        label = None
    if label:
        raise UploadError(422, "confidential_property", f"文件屬性（{label}）標示機密，已拒絕", log="拒絕：標示機密")


def check_structure_and_text(data: bytes, ext: str, kind: str, settings: UploadSettings) -> str:
    """Encryption, zip bomb, page count, enough text. Returns the extracted text."""
    if kind == "encrypted_office" or (kind == "pdf" and b"/Encrypt" in data[-4096:]):
        raise _encrypted()
    if kind == "office":
        check_zip_limits(data, settings)
    try:
        text = extract_text(data, ext)
    except Exception as exc:  # noqa: BLE001 - any parser failure is a damaged file
        message = str(exc)
        if "password" in message.lower():
            raise _encrypted() from None
        if "pages (limit" in message:
            raise UploadError(422, "too_many_pages", "PDF 超過 300 頁，已拒絕") from None
        raise UploadError(422, "bad_structure", "檔案已損壞或結構異常，讀不出來") from None
    from mir.settings import load_extract_settings
    minimum = load_extract_settings().min_text_chars
    if len(text.strip()) < minimum:
        raise UploadError(422, "no_text", f"抽不到足夠的文字（少於 {minimum} 字）。目前不支援掃描檔（沒有 OCR）")
    return text


# ---------- text extraction ----------

def extract_text(data: bytes, ext: str) -> str:
    """Text of an uploaded file. ext is lower case with the dot. Raises on a file it cannot read."""
    if ext == ".pdf":
        from mir.extract import parse_pdf_isolated
        from mir.settings import load_extract_settings
        outcome = parse_pdf_isolated(data, "upload://", load_extract_settings())
        if outcome.status != EXTRACT_OK:
            raise ValueError(outcome.reason)
        return outcome.text or ""
    if ext == ".docx":
        return _docx_text(data)
    if ext == ".pptx":
        return _pptx_text(data)
    if ext == ".xlsx":
        return _xlsx_text(data)
    raise ValueError(f"unsupported extension {ext}")


def _docx_text(data: bytes) -> str:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    document = docx.Document(io.BytesIO(data))
    lines: list[str] = []
    for child in document.element.body.iterchildren():
        name = _local(child.tag)
        if name == "p":
            lines.append(Paragraph(child, document).text)
        elif name == "tbl":
            for row in Table(child, document).rows:
                cells: list[str] = []
                for cell in row.cells:
                    if cell.text not in cells:                  # merged cells repeat
                        cells.append(cell.text)
                lines.append(" | ".join(cells))
    seen: set[str] = set()
    for section in document.sections:
        for part in (section.header, section.footer):
            text = "\n".join(p.text for p in part.paragraphs if p.text.strip())
            if text and text not in seen:
                seen.add(text)
                lines.append(text)
    return "\n".join(line for line in lines if line.strip())


def _pptx_text(data: bytes) -> str:
    from pptx import Presentation
    prs = Presentation(io.BytesIO(data))
    lines: list[str] = []

    def walk(shapes) -> None:
        for shape in shapes:
            if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                lines.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    lines.append(" | ".join(cell.text for cell in row.cells))
            if shape.shape_type == 6:                       # group
                walk(shape.shapes)

    for slide in prs.slides:
        walk(slide.shapes)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text
            if notes.strip():
                lines.append(notes)
    return "\n".join(lines)


def _xlsx_text(data: bytes) -> str:
    import openpyxl
    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines: list[str] = []
    try:
        for sheet in workbook.worksheets:
            if sheet.sheet_state != "visible":
                continue
            for row in sheet.iter_rows(values_only=True):
                cells = [str(v).strip() for v in row if v is not None and str(v).strip()]
                if cells:
                    lines.append(" | ".join(cells))
    finally:
        workbook.close()
    return "\n".join(lines)


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------- creating the report ----------

def new_report(*, sha: str, text: str, title: str, publisher: str, published_at: date, license_scope: str,
               sharepoint_url: str | None) -> Report:
    now = datetime.now(UTC).replace(tzinfo=None)
    return Report(
        url=f"upload://{sha}", content_hash=sha, title=title, publisher=publisher, published_at=published_at,
        source_type="upload", internal_only=True, library=INTERNAL_LIBRARY,
        extracted_text=text, extract_status=EXTRACT_OK, extracted_at=now, date_status=DATE_OK, status="new",
        license_scope=license_scope, sharepoint_url=sharepoint_url, upload_status="processing", uploaded_at=now,
        created_at=now)


def processing_upload_id(session: Session) -> int | None:
    return session.scalar(select(Report.id).where(Report.source_type == "upload",
                                                  Report.upload_status == "processing").limit(1))


# ---------- background processing ----------

def _fail(engine, report_id: int, message: str, exc: BaseException | None = None) -> None:
    message = redact(message)
    with Session(engine) as session, session.begin():
        r = session.get(Report, report_id)
        r.upload_status, r.upload_error, r.summary_pending = "failed", message[:1000], True
    try:
        log_activity("upload_process", source="upload", reason=f"report_id={report_id}", error=exc or message,
                     engine=engine)
    except Exception as log_exc:  # noqa: BLE001 - already failed; never raise from here
        print(f"[upload] report_id={report_id}: {message}（動態紀錄也寫不進去：{type(log_exc).__name__}）")


def process_upload(report_id: int, *, engine, client=None, config=None) -> None:
    """Relevance, summary and quality checks for one uploaded report. Never raises: a failure keeps the report,
    marks it failed (and 待摘要, so the weekly run picks it up) and writes a red activity row."""
    try:
        from mir.filter import check_relevance
        from mir.keywords import load_pipeline_keywords
        from mir.quality import run_quality
        from mir.settings import load_summarize_settings
        from mir.summarize import summarize_reports
        engine = init_db(engine)
        config = config or load_pipeline_keywords()
        check_relevance(config, ids=[report_id], engine=engine, client=client)
        with Session(engine) as session, session.begin():
            r = session.get(Report, report_id)
            if r.relevance_level is None:
                raise RuntimeError(f"相關度判斷失敗：{r.filter_error or '沒有結果'}")
            if r.status == STATUS_FILTERED_OUT:             # an upload is kept whatever the AI thinks (D3)
                r.status, r.status_reason = "new", None
        settings = dataclasses.replace(load_summarize_settings(), relevance_levels=("高", "中", "低", "無關"))
        summarize_reports(config, settings, ids=[report_id], engine=engine, client=client)
        with Session(engine) as session:
            r = session.get(Report, report_id)
            if r.status != STATUS_SUMMARIZED:
                raise RuntimeError(f"摘要失敗：{r.summary_error or r.status_reason or r.status}")
        run_quality(config, engine=engine)
        with Session(engine) as session, session.begin():
            r = session.get(Report, report_id)
            r.upload_status, r.upload_error, r.summary_pending = "done", None, False
    except Exception as exc:  # noqa: BLE001 - never raise (see docstring)
        _fail(engine, report_id, f"{type(exc).__name__}: {exc}", exc)


STEP_RETRY = "upload_retry"


@dataclass
class RetryResult:
    found: int = 0               # uploads that were failed when the retry started
    marked_done: int = 0         # already summarized: only the upload status was fixed (no AI call)
    retried_ok: int = 0          # processed again and now done
    still_failed: int = 0        # processed again, failed again (stays 待摘要 for the next run)
    not_tried: int = 0           # left alone because the monthly AI budget ran out
    budget_stop: bool = False

    @property
    def detail(self) -> str:
        text = (f"失敗的上傳 {self.found} 份：已有摘要改回完成 {self.marked_done}、重跑成功 {self.retried_ok}、"
                f"仍失敗 {self.still_failed}、未重跑 {self.not_tried}")
        return text + "；達到本月 AI 花費上限，停止重跑" if self.budget_stop else text


def retry_failed_uploads(engine, config=None, client=None, *, run_id: str | None = None,
                         echo=None) -> RetryResult:
    """D10: the weekly run retries every failed upload, whatever its relevance level.

    A failed upload that already has a summary is only marked done again. The others run process_upload once
    more. When this month's AI budget is used up it stops at once (the rest stay failed and 待摘要) and says so.
    Nothing is written when there is no failed upload. Never raises."""
    from mir.budget import budget_status
    from mir.llm import MonthlyBudgetExceeded
    result = RetryResult()
    echo = echo or (lambda *_: None)
    try:
        engine = init_db(engine)
        with Session(engine) as session:
            ids = list(session.scalars(select(Report.id).where(Report.source_type == "upload",
                                                               Report.upload_status == "failed")
                                       .order_by(Report.id)))
        result.found = len(ids)
        for position, report_id in enumerate(ids):
            if budget_status(engine)["exceeded"]:
                result.budget_stop, result.not_tried = True, len(ids) - position
                break
            with Session(engine) as session, session.begin():
                r = session.get(Report, report_id)
                if r.status == STATUS_SUMMARIZED and r.summary:
                    r.upload_status, r.upload_error, r.summary_pending = "done", None, False
                    result.marked_done += 1
                    continue
                r.upload_status = "processing"          # a new upload waits (409) while this one runs
            process_upload(report_id, engine=engine, client=client, config=config)
            with Session(engine) as session:
                r = session.get(Report, report_id)
                status, error = r.upload_status, r.upload_error or ""
            if status == "done":
                result.retried_ok += 1
                continue
            result.still_failed += 1
            if error.startswith(MonthlyBudgetExceeded.__name__):
                result.budget_stop, result.not_tried = True, len(ids) - position - 1
                break
        if result.found:
            echo(f"  {result.detail}")
            log_activity(STEP_RETRY, run_id=run_id, source="upload", result_count=result.found,
                         kept_count=result.marked_done + result.retried_ok, reason=result.detail,
                         error="達到本月 AI 花費上限，停止重跑" if result.budget_stop else
                         (f"{result.still_failed} 份仍失敗" if result.still_failed else None), engine=engine)
    except Exception as exc:  # noqa: BLE001 - logged and shown, never raised into the weekly run
        try:
            log_activity(STEP_RETRY, run_id=run_id, source="upload", reason="重試失敗的上傳時出錯", error=exc,
                         engine=engine)
        except Exception as log_exc:  # noqa: BLE001
            print(f"[upload] 重試失敗的上傳：{type(exc).__name__}（動態紀錄也寫不進去：{type(log_exc).__name__}）")
        result.still_failed = max(result.still_failed, 1)
    return result


def reap_stale_uploads(engine, settings: UploadSettings) -> int:
    """At start-up: an upload still `processing` after many hours lost its worker; mark it failed."""
    limit = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=settings.stale_processing_hours)
    count = 0
    with Session(engine) as session, session.begin():
        for r in session.scalars(select(Report).where(Report.source_type == "upload",
                                                      Report.upload_status == "processing",
                                                      Report.uploaded_at < limit)):
            r.upload_status, r.upload_error, r.summary_pending = "failed", "處理中斷（伺服器重開或處理程序被終止）", True
            count += 1
    return count
