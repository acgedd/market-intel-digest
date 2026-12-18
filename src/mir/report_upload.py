"""Full report C: the PDF the client got by registering on a site, uploaded to the report it belongs to.

The system never fills in a form and never registers. The client downloads the file and uploads it on the page of the
report; the file then takes the place of whatever PDF was saved for it, and process_report_pdf.py writes the summary
again from its text. The report stays what it was: a public-source report with its own address, folder and history.

This module holds what the route (api/routes_uploads.py) does with the report and the file, without any web code:
which reports take a PDF, the checks of the file (the functions of mir.upload; only PDF, every refusal is 422), the
columns an accepted file changes, and what happens to a report whose child process died.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from mir import curation, fullreport, upload
from mir.db import (BASIS_REPORT_PDF, CONTENT_FULL_REPORT, PDF_SOURCE_UPLOAD, REPORT_UPLOAD_DONE, REPORT_UPLOAD_FAILED,
                    REPORT_UPLOAD_PROCESSING, STATUS_EXCLUDED, Report, ReportCuration, is_pdf_sha256, lock_for_writing, log_activity,
                    redact)
from mir.upload import UploadError, UploadSettings

STEP = "upload"                        # the route; same steps as the internal uploads
STEP_PROCESS = "upload_process"        # the child process
MAX_ERROR_CHARS = 1000
NOT_SAVED = "伺服器無法保存這份 PDF，報告沒有改變"
_LONG_AGO = datetime(1970, 1, 1)


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# ---------- the report ----------

def check_report(session: Session, report_id: int) -> Report:
    """The report, when it takes a PDF: it exists, is no internal purchase, and the type in use (the client's choice,
    else the AI's) is Full Report. Its access does not matter: a failed or paid one can be completed by hand too."""
    # below 1 there is no report; not asking also keeps huge negative numbers away from SQLite
    report = session.get(Report, report_id, options=[defer(Report.extracted_text), defer(Report.report_text)]
                         ) if report_id >= 1 else None
    if report is None:
        raise UploadError(404, "report.not_found", "找不到這篇報告")
    if report.source_type == "upload":
        raise UploadError(409, "report_pdf.internal_report", "內部購買的報告不能再上傳 PDF")
    if curation.effective_content_type(report, session.get(ReportCuration, report_id)) != CONTENT_FULL_REPORT:
        raise UploadError(422, "report_pdf.not_full_report", "只有 Full Report 可以上傳完整報告 PDF")
    if report.status == STATUS_EXCLUDED:          # a new summary would bring a report of an excluded site back
        raise UploadError(409, "report_pdf.excluded", "這篇報告的來源已被排除，不能上傳 PDF")
    return report


def check_not_busy(session: Session) -> None:
    if upload.processing_upload_id(session) is not None:
        raise UploadError(409, "busy", upload.BUSY_MESSAGE)


def check_not_elsewhere(session: Session, report_id: int, sha256: str) -> None:
    """The same PDF at another report (409 duplicate), or again at this report after its summary was written from it
    (409 already_done: no second paid summary). After a failed processing the same file may be sent again."""
    other = session.scalar(select(Report.id).where(Report.pdf_sha256 == sha256, Report.id != report_id)
                           .order_by(Report.id).limit(1))
    if other is not None:
        raise UploadError(409, "report_pdf.duplicate", f"這份 PDF 已經在報告 #{other}，不能再放到另一篇報告",
                          extra={"report_id": other})
    done = session.scalar(select(Report.id).where(Report.id == report_id, Report.pdf_sha256 == sha256,
                                                  Report.report_upload_status == REPORT_UPLOAD_DONE))
    if done is not None:
        raise UploadError(409, "report_pdf.already_done", "這份 PDF 已經是這篇報告的全文，不用再上傳")


# ---------- the file ----------

@dataclass(frozen=True)
class CheckedPdf:
    data: bytes
    sha256: str
    pages: int
    text: str


def _check_is_pdf(data: bytes, settings: UploadSettings) -> None:
    """Not a PDF at all: type_mismatch. A PDF with something in front of %PDF- opens in most readers, but a saved file
    that does not start with it is never served: refused with what to do about it."""
    try:
        upload.detect_kind(data, ".pdf", settings)
    except UploadError as exc:
        raise UploadError(422, exc.code, exc.detail, log=exc.log) from None
    if not data.startswith(fullreport.PDF_START):
        raise UploadError(422, "report_pdf.leading_bytes",
                          "這份 PDF 的開頭多了其他內容，系統不能保存。請用 PDF 閱讀器開啟，另存成新的 PDF 再上傳")


def check_file(filename: str, data: bytes, settings: UploadSettings) -> CheckedPdf:
    """The checks of an internal upload in their order, for a PDF only. Raises UploadError; nothing is stored here."""
    if len(data) > settings.max_file_bytes:
        raise too_large(settings)
    if not data:
        raise UploadError(422, "empty", "檔案是空的")
    if upload.file_extension(filename) != ".pdf":
        raise UploadError(422, "unsupported_type", "只能上傳 PDF 檔")
    with upload.validation_slot():                    # one file is opened at a time; another request waits as 409
        _check_is_pdf(data, settings)
        upload.check_not_confidential(filename, data, "pdf", settings)
        pages, text = upload.check_pdf_pages_and_text(data, settings)
    text = upload.check_enough_text(fullreport.storable(text))
    return CheckedPdf(data, upload.content_hash(data), pages, text)


def too_large(settings: UploadSettings) -> UploadError:
    return UploadError(413, "too_large", f"檔案超過 {settings.max_file_mb:g} MB 上限",
                       params={"max_mb": settings.max_file_mb})


def not_saved(exc: OSError) -> UploadError:
    """The disk refused the file. The reason names no path."""
    return UploadError(500, "server.internal_error", NOT_SAVED, log=f"寫入失敗（{type(exc).__name__}）")


def write_file(pdf: CheckedPdf) -> bool:
    """Put the file into the PDF folder before the transaction, so the write lock is not held while a large file is
    written (store looks under the lock whether it is still there). True when it was not there before: the caller takes
    it away again (fullreport.remove_unreferenced_pdf) when the upload is refused after all."""
    try:
        return fullreport._write_pdf(pdf.data, pdf.sha256)
    except OSError as exc:
        raise not_saved(exc) from None


@dataclass(frozen=True)
class Replaced:
    """The PDF a report had before. saved_at: when the report got it (UTC)."""
    sha256: str
    saved_at: datetime | None


def store(session: Session, report_id: int, pdf: CheckedPdf) -> Replaced | None:
    """Give the report this PDF and mark it as being processed. One short transaction, in the order every program that
    stores a PDF keeps (fullreport.remove_unreferenced_pdf): the write lock, the file, the row. What is checked here
    again is still true at the commit. Returns the PDF that was replaced by another, if any: its file is the caller's
    to remove, after the commit.

    The summary is not touched. The PDF columns, report_text and the state of the upload change; what was found out
    about an earlier PDF goes (which link it came from, whether it is the report, why it was refused, failed tries).
    One more column is written when the summary came from a PDF and it was not recorded from which one (as in
    fullreport._store), so it is never called a summary of the new file."""
    lock_for_writing(session)
    report = check_report(session, report_id)
    check_not_busy(session)
    check_not_elsewhere(session, report_id, pdf.sha256)
    try:
        fullreport._write_pdf(pdf.data, pdf.sha256)     # normally there already (write_file): only marked as used
    except OSError as exc:
        raise not_saved(exc) from None
    old, now = Replaced(report.pdf_sha256, report.pdf_fetched_at), _utcnow()
    if report.summary_basis == BASIS_REPORT_PDF and old.sha256 != pdf.sha256 and report.summary_pdf_sha256 is None:
        report.summary_pdf_sha256 = old.sha256
    report.pdf_sha256, report.pdf_bytes, report.pdf_pages = pdf.sha256, len(pdf.data), pdf.pages
    report.pdf_source, report.pdf_url, report.pdf_fetched_at = PDF_SOURCE_UPLOAD, None, now
    report.pdf_title = report.pdf_link_text = report.pdf_checked_sha256 = None
    report.full_text_tries = report.report_retries = None
    report.report_text, report.report_error = pdf.text, None
    report.report_upload_status, report.report_processing_started_at = REPORT_UPLOAD_PROCESSING, now
    return old if is_pdf_sha256(old.sha256) and old.sha256 != pdf.sha256 else None


# ---------- a child process that never finished ----------

def _is_stale(settings: UploadSettings, now: datetime | None):
    limit = (now or _utcnow()) - timedelta(hours=settings.stale_processing_hours)
    return (Report.report_upload_status == REPORT_UPLOAD_PROCESSING,
            func.coalesce(Report.report_processing_started_at, _LONG_AGO) < limit)


def has_stale(session: Session, settings: UploadSettings, now: datetime | None = None) -> bool:
    """Read-only look (no write lock): is there a report that reap_in_session would fail?"""
    return session.scalar(select(Report.id).where(*_is_stale(settings, now)).limit(1)) is not None


def reap_in_session(session: Session, settings: UploadSettings, now: datetime | None = None) -> list[int]:
    """Fail every report whose uploaded PDF is "processing" for more than stale_processing_hours: its process is gone.
    Returns the ids; the caller writes the activity rows (log_reaped) after its transaction."""
    ids = []
    for report in session.scalars(select(Report).where(*_is_stale(settings, now))):
        report.report_upload_status, report.report_error = REPORT_UPLOAD_FAILED, upload.STALE_MESSAGE
        ids.append(report.id)
    return ids


def log_reaped(engine, ids: list[int]) -> None:
    for report_id in ids:
        log_failure(engine, report_id, upload.STALE_MESSAGE)


def reap_stale(engine, settings: UploadSettings, *, now: datetime | None = None) -> int:
    """At the start of the API, on every upload request and before the summary step of a collection run. Takes the write
    lock only when there is something to do."""
    with Session(engine) as session:
        if not has_stale(session, settings, now):
            return 0
    with Session(engine) as session, session.begin():
        lock_for_writing(session)
        ids = reap_in_session(session, settings, now)
    log_reaped(engine, ids)
    return len(ids)


def log_failure(engine, report_id: int, message: str, *, run_id: str | None = None) -> None:
    """One red activity row. A log that cannot be written is printed, never raised."""
    try:
        log_activity(STEP_PROCESS, run_id=run_id, source="upload", reason=f"report_id={report_id} | 完整報告 PDF",
                     error=message, engine=engine)
    except Exception as exc:  # noqa: BLE001 - log_activity already printed why
        print(f"[upload] report_id={report_id}: {redact(message)}（動態紀錄寫不進去：{type(exc).__name__}）",
              file=sys.stderr)
