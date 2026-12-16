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
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from mir import curation, fullreport, upload
from mir.db import (BASIS_REPORT_PDF, CONTENT_FULL_REPORT, PDF_SOURCE_UPLOAD, REPORT_UPLOAD_FAILED,
                    REPORT_UPLOAD_PROCESSING, Report, ReportCuration, is_pdf_sha256, lock_for_write, log_activity,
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
    return report


def check_not_busy(session: Session) -> None:
    if upload.processing_upload_id(session) is not None:
        raise UploadError(409, "busy", upload.BUSY_MESSAGE)


def check_not_elsewhere(session: Session, report_id: int, sha256: str) -> None:
    other = session.scalar(select(Report.id).where(Report.pdf_sha256 == sha256, Report.id != report_id)
                           .order_by(Report.id).limit(1))
    if other is not None:
        raise UploadError(409, "report_pdf.duplicate", f"這份 PDF 已經在報告 #{other}，不能再放到另一篇報告",
                          extra={"report_id": other})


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


@contextmanager
def staged(pdf: CheckedPdf) -> Iterator[Path]:
    """The file under a temporary name in the PDF folder. accept() gives it its final name; whatever else happens, it
    is gone at the end."""
    try:
        path = fullreport.stage_pdf(pdf.data, pdf.sha256)
    except OSError as exc:
        raise not_saved(exc) from None
    try:
        yield path
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            print(f"[upload] 暫存檔刪不掉：{type(exc).__name__}", file=sys.stderr)


def accept(session: Session, report_id: int, pdf: CheckedPdf, path: Path) -> str | None:
    """Give the report this PDF (the staged file `path`) and mark it as being processed. The session holds the write
    lock (BEGIN IMMEDIATE), so what is checked here is still true at the commit. Returns the sha256 of the PDF that was
    replaced, if any: its file is the caller's to remove, after the commit.

    The summary is not touched. Only the PDF columns, report_text, report_error and the state of the upload change, and
    one more when the summary was written from a PDF and that was not recorded: which one (as in fullreport._store),
    so it is never called a summary of the new file."""
    report = check_report(session, report_id)
    check_not_busy(session)
    check_not_elsewhere(session, report_id, pdf.sha256)
    old, now = report.pdf_sha256, _utcnow()
    if report.summary_basis == BASIS_REPORT_PDF and old != pdf.sha256 and report.summary_pdf_sha256 is None:
        report.summary_pdf_sha256 = old
    report.pdf_sha256, report.pdf_bytes, report.pdf_pages = pdf.sha256, len(pdf.data), pdf.pages
    report.pdf_source, report.pdf_url, report.pdf_fetched_at = PDF_SOURCE_UPLOAD, None, now
    report.report_text, report.report_error = pdf.text, None
    report.report_upload_status, report.report_processing_started_at = REPORT_UPLOAD_PROCESSING, now
    session.flush()
    fullreport.publish_pdf(path, pdf.sha256)          # last: nothing after it but the commit
    return old if is_pdf_sha256(old) and old != pdf.sha256 else None


def forget_unstored_file(session: Session, sha256: str) -> None:
    """The file got its name and the transaction then failed: delete it unless a report uses it. The session holds the
    write lock, so no other upload can take the file meanwhile."""
    if session.scalar(select(Report.id).where(Report.pdf_sha256 == sha256).limit(1)) is None:
        fullreport.pdf_path(sha256).unlink(missing_ok=True)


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
        report.full_text_tries = None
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
        lock_for_write(session)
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
