"""上傳: the two write routes that are not JSON (multipart).

POST /api/uploads and GET /api/uploads (s20, an internal purchase). Contract: docs/planning/s20_upload_plan.md. Order: login, same origin, AI key (501), month budget (429), another upload
still processing (409), form fields (422), size (413), extension and content (415), Confidential name and
properties (422), structure / encryption / pages / text (422), duplicate (409), then the report is created and the
background process starts (202). The file stays in memory; only its text is saved. Every rejection writes an
activity row that never holds the file name, a property value or text from the file.

POST /api/reports/{id}/report-pdf (full report C): the PDF the client got by registering on a site, for a report that is
already there. Contract: tests/test_full_report_c.py, section 4; what it does with the report: mir/report_upload.py.
Order: login, same origin, report number (422), multipart (415), declared size (413), the report (404, 409, 422),
another file still processing (409), AI key (501), month budget (429), the file (413, 422), the same PDF at another
report (409); then the PDF is kept and the background process starts (202). Nothing is stored on a refusal.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException

from mir import fullreport, llm, report_upload, upload
from mir.api.database import write_session
from mir.api.ids import BoundedId
from mir.api.security import require_same_origin, require_session
from mir.api.timefmt import iso_utc
from mir.budget import budget_status, exceeded_message, exceeded_params
from mir.db import (PROJECT_ROOT, REPORT_UPLOAD_FAILED, REPORT_UPLOAD_PROCESSING, Report, log_activity, redact,
                    when_not_locked)
from mir.upload import UploadError

LIST_LIMIT = 20
FORM_MAX_FIELDS = 12                       # the real form has 6 text fields; one file only
BUSY_MESSAGE = upload.BUSY_MESSAGE
STEP = "upload"
LOG_NAME = "upload_process.log"
REPORT_PDF_LOG_NAME = "report_pdf_process.log"
LOG_MAX_BYTES = 1024 * 1024               # the log is moved aside (kept once as .1) when it is bigger at a start


def spawn_upload(report_id: int, db_path: Path, keywords_path: Path | None = None) -> int:
    """Start `python -m mir process-upload --id N` as its own process (same pattern as the weekly run)."""
    return _spawn("process-upload", report_id, db_path, keywords_path, LOG_NAME)


def spawn_report_pdf(report_id: int, db_path: Path, keywords_path: Path | None = None) -> int:
    """Start `python -m mir process-report-pdf --id N` the same way."""
    return _spawn("process-report-pdf", report_id, db_path, keywords_path, REPORT_PDF_LOG_NAME)


def _spawn(command: str, report_id: int, db_path: Path, keywords_path: Path | None, log_name: str) -> int:
    db_path = Path(db_path).resolve()
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    env["PYTHONIOENCODING"] = "utf-8"
    if keywords_path is not None:
        env["MIR_KEYWORDS"] = str(Path(keywords_path).resolve())
    detach = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
              else {"start_new_session": True})
    log_path = db_path.parent / log_name
    _rotate_log(log_path)
    with open(log_path, "ab") as log:                  # the child masks key-like text itself (process_upload.py)
        proc = subprocess.Popen([sys.executable, "-m", "mir", command, "--id", str(report_id)],
                                cwd=PROJECT_ROOT, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, **detach)
    # nobody else waits for the child: without this an exited child stays a zombie until the server stops
    threading.Thread(target=proc.wait, name=f"upload-child-{proc.pid}", daemon=True).start()
    return proc.pid


def _rotate_log(path: Path, max_bytes: int | None = None) -> None:
    """Keep the child log small: one that is bigger than the limit is moved to <name>.1 (replacing the old .1)."""
    try:
        if path.exists() and path.stat().st_size > (LOG_MAX_BYTES if max_bytes is None else max_bytes):
            os.replace(path, path.with_name(path.name + ".1"))
    except OSError as exc:                              # never silent, never stops the upload
        print(f"[api] {path.name} 無法換檔：{type(exc).__name__}", file=sys.stderr)


class _BodyTooLarge(Exception):
    """Raised from the receive wrapper as soon as the streamed body passes the limit."""


def _counting_receive(receive, limit: int):
    """Wrap the ASGI receive: count body bytes as they arrive (works without Content-Length, e.g. chunked)."""
    total = 0

    async def wrapped():
        nonlocal total
        message = await receive()
        if message.get("type") == "http.request":
            total += len(message.get("body", b""))
            if total > limit:
                raise _BodyTooLarge
        return message

    return wrapped


def _error(exc: UploadError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"detail": exc.detail, "code": exc.code, **exc.extra,
                                                         **({"params": exc.params} if exc.params else {})})


def _log(app: FastAPI, reason: str, *, error: str | None = None) -> None:
    try:
        log_activity(STEP, reason=reason, error=error, engine=app.state.write_engine)
    except Exception as exc:  # the answer is still right; the log failure is printed, never silent
        print(f"[api] 上傳的動態紀錄寫不進去：{redact(type(exc).__name__)}", file=sys.stderr)


def _reap_stale(app: FastAPI, settings: upload.UploadSettings) -> None:
    """An upload whose worker died long ago must not block every new upload (it is failed and logged)."""
    try:
        with Session(app.state.engine) as session:                # a plain read first: no write lock on every POST
            stale = upload.has_stale_uploads(session, settings, legacy=False)
            stale_reports = report_upload.has_stale(session, settings)
        if stale:
            upload.reap_stale_uploads(app.state.write_engine, settings, legacy=False)
        if stale_reports:
            report_upload.reap_stale(app.state.write_engine, settings)
    except Exception as exc:                                      # a busy database: the busy check below decides
        _log(app, "處理中的上傳逾時檢查失敗", error=f"{type(exc).__name__}")


def _precheck(app: FastAPI, settings: upload.UploadSettings) -> None:
    """501, 429 and 409 (busy): no body needed."""
    _check_ai(app)
    _reap_stale(app, settings)
    with Session(app.state.engine) as session:
        report_upload.check_not_busy(session)


def _check_ai(app: FastAPI) -> None:
    """501 without an AI key, 429 when the month's AI budget is used up."""
    try:
        fake = llm.fake_ai_enabled(app.state.engine.url.database)
    except llm.LLMError as exc:                                   # MIR_FAKE_AI=1 in an unsafe set-up
        raise UploadError(501, "no_ai_key", f"伺服器的 AI 設定不安全，無法處理上傳：{exc}") from None
    if not (fake or llm.has_api_key()):
        raise UploadError(501, "no_ai_key", "伺服器沒有設定 AI key（ANTHROPIC_API_KEY），無法處理上傳")
    status = budget_status(app.state.engine)
    if status["exceeded"]:
        raise UploadError(429, "monthly_budget", exceeded_message(status), params=exceeded_params(status))


def _fields(form, settings: upload.UploadSettings) -> dict:
    file = form.get("file")
    values = {k: upload.clean_text(form.get(k)) for k in ("title", "publisher", "published_at", "license_scope")}
    if not isinstance(file, UploadFile) or any(not v for v in values.values()):
        raise UploadError(422, "missing_field", "請填寫所有必填欄位（檔案、標題、發布單位、發布日期、授權範圍）")
    if form.get("confirm_not_confidential") != "true":
        raise UploadError(422, "not_confirmed", "請勾選「確認這份文件不是 Confidential」")
    if len(values["license_scope"]) > settings.max_license_chars:
        raise UploadError(422, "invalid_field", f"授權範圍最多 {settings.max_license_chars} 字",
                          params={"field": "license_scope", "problem": "too_long", "max": settings.max_license_chars})
    if len(values["title"]) > settings.max_title_chars or len(values["publisher"]) > settings.max_publisher_chars:
        raise UploadError(422, "invalid_field", "標題或發布單位太長",
                          params={"field": "title_or_publisher", "problem": "too_long"})
    published = upload.parse_published_at(values["published_at"])
    link = upload.check_sharepoint_url(upload.clean_text(form.get("sharepoint_url")))
    return {**values, "published_at": published, "sharepoint_url": link, "file": file}


def _validate_and_create(app: FastAPI, fields: dict, filename: str, data: bytes,
                         settings: upload.UploadSettings) -> int:
    if len(data) > settings.max_file_bytes:
        raise report_upload.too_large(settings)
    if not data:
        raise UploadError(422, "empty", "檔案是空的")
    ext = upload.file_extension(filename)
    upload.check_extension(ext)
    with upload.validation_slot():                    # one file is opened at a time; another request waits as 409
        kind = upload.detect_kind(data, ext, settings)
        upload.check_not_confidential(filename, data, kind, settings)
        text = upload.check_structure_and_text(data, ext, kind, settings)
    sha = upload.content_hash(data)
    report = upload.new_report(sha=sha, text=text, title=fields["title"], publisher=fields["publisher"],
                               published_at=fields["published_at"], license_scope=fields["license_scope"],
                               sharepoint_url=fields["sharepoint_url"])
    busy, existing, reaped, reaped_reports = False, None, [], []
    with write_session(app.state.write_engine) as session:       # BEGIN IMMEDIATE: checks and insert are one step
        reaped = upload.reap_stale_in_session(session, settings, legacy=False)      # a dead worker must not block this one
        reaped_reports = report_upload.reap_in_session(session, settings)
        session.flush()
        if upload.processing_upload_id(session) is not None:
            busy = True
        else:
            existing = session.scalar(select(Report.id).where(Report.url == report.url))
            if existing is None:
                session.add(report)
                session.flush()
    upload.log_reaped(app.state.write_engine, reaped)             # after the transaction: it held the lock
    report_upload.log_reaped(app.state.write_engine, reaped_reports)
    if busy:
        raise UploadError(409, "busy", BUSY_MESSAGE)
    if existing is not None:
        raise UploadError(409, "duplicate", f"這份檔案已經上傳過（#{existing}）", extra={"report_id": existing})
    return report.id


def _check_declared_size(request: Request, settings: upload.UploadSettings) -> None:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > settings.max_body_bytes:
        raise report_upload.too_large(settings)


async def _read_form(request: Request, settings: upload.UploadSettings):
    """The multipart form with at most one file, read while its bytes are counted (413 as soon as they are too many)."""
    # a second Request over the same scope, whose receive counts bytes while the form is parsed
    counted = Request(request.scope, _counting_receive(request.receive, settings.max_body_bytes))
    try:
        return await counted.form(max_files=1, max_fields=FORM_MAX_FIELDS)
    except _BodyTooLarge:
        raise report_upload.too_large(settings) from None
    except HTTPException:                                              # too many parts, malformed multipart
        raise UploadError(400, "bad_form", "表單格式不正確") from None


async def create_upload(request: Request):
    app = request.app
    settings = upload.load_upload_settings()
    form = None
    try:
        await run_in_threadpool(_precheck, app, settings)
        _check_declared_size(request, settings)
        form = await _read_form(request, settings)
        fields = _fields(form, settings)
        file: UploadFile = fields["file"]
        data = await file.read(settings.max_file_bytes + 1)          # one byte over the limit is enough to refuse
        report_id = await run_in_threadpool(_validate_and_create, app, fields, file.filename or "", data, settings)
    except UploadError as exc:
        await run_in_threadpool(_log, app, exc.log)
        return _error(exc)
    finally:
        if form is not None:
            await form.close()
        data = b""                                                    # drop the original as soon as possible
    await run_in_threadpool(_log, app, f"上傳成功 report_id={report_id}")
    try:
        await run_in_threadpool(app.state.upload_runner, report_id)
    except Exception as exc:
        message = f"無法啟動背景處理：{type(exc).__name__}"
        with write_session(app.state.write_engine) as session:
            row = session.get(Report, report_id)
            row.upload_status, row.upload_error, row.summary_pending = "failed", message, True
        print(f"[api] POST /api/uploads 背景處理無法啟動：{redact(f'{type(exc).__name__}: {exc}')}", file=sys.stderr)
        _log(app, f"report_id={report_id}", error=message)
        return JSONResponse(status_code=500, content={"detail": f"檔案已收下，但{message}（報告 #{report_id}）",
                                                      "code": "start_failed", "report_id": report_id})
    return JSONResponse(status_code=202, content={"id": report_id, "upload_status": "processing"})


def list_uploads(request: Request) -> dict:
    with Session(request.app.state.engine) as session:
        rows = session.scalars(select(Report).where(Report.source_type == "upload")
                               .order_by(Report.uploaded_at.desc(), Report.id.desc()).limit(LIST_LIMIT))
        items = [{"id": r.id, "title": r.title, "uploaded_at": iso_utc(r.uploaded_at),
                  "upload_status": r.upload_status, "upload_error": r.upload_error} for r in rows]
    return {"items": items}


# ---------- the full report PDF of an existing report (full report C) ----------

def _precheck_report(app: FastAPI, report_id: int, settings: upload.UploadSettings) -> None:
    """The report, then busy, then the AI: no body needed."""
    _reap_stale(app, settings)
    with Session(app.state.engine) as session:
        report_upload.check_report(session, report_id)
        report_upload.check_not_busy(session)
    _check_ai(app)


def _keep_report_pdf(app: FastAPI, report_id: int, filename: str, data: bytes,
                     settings: upload.UploadSettings) -> tuple[int, int]:
    """Check the file and give it to the report. Reading it and writing it to the disk happen before the transaction;
    everything about the report is checked again inside. Returns (pages, bytes)."""
    writer = app.state.write_engine
    pdf = report_upload.check_file(filename, data, settings)
    with Session(app.state.engine) as session:           # before a large file is written for nothing
        report_upload.check_not_elsewhere(session, report_id, pdf.sha256)
    written = report_upload.write_file(pdf)
    try:
        with write_session(writer) as session:
            replaced = report_upload.store(session, report_id, pdf)
    except BaseException:
        if written:                                      # refused after all, or the database did not take it
            _remove_file(app, report_id, pdf.sha256, datetime.now(UTC))
        raise
    if replaced:
        _remove_file(app, report_id, replaced.sha256, replaced.saved_at)
    return pdf.pages, len(pdf.data)


def _remove_file(app: FastAPI, report_id: int, sha256: str, saved_at: datetime | None) -> None:
    """Delete a file no report uses, also a young one when nobody has used it since saved_at. Never raises."""
    try:
        fullreport.remove_unreferenced_pdf(app.state.write_engine, sha256, report_id=report_id, saved_at=saved_at)
    except Exception as exc:                             # its own log row could not be written
        print(f"[api] report_id={report_id} 的 PDF 檔案沒有清掉：{type(exc).__name__}", file=sys.stderr)


def _start_failed(app: FastAPI, report_id: int, exc: Exception) -> JSONResponse:
    message = f"無法啟動背景處理：{type(exc).__name__}"
    print(f"[api] report_id={report_id} 完整報告 PDF 的背景處理無法啟動：{redact(f'{type(exc).__name__}: {exc}')}",
          file=sys.stderr)

    def write() -> None:
        with Session(app.state.write_engine) as session, session.begin():
            row = session.get(Report, report_id)
            row.report_upload_status, row.report_error = REPORT_UPLOAD_FAILED, message

    try:
        when_not_locked(write)                       # the PDF is stored: a busy database is waited for, not a 503
    except Exception as exc2:  # noqa: BLE001 - the report stays "processing" until it counts as stale
        print(f"[api] report_id={report_id} 的失敗狀態寫不進資料庫：{type(exc2).__name__}", file=sys.stderr)
        _log(app, f"report_id={report_id}",
             error=f"{message}；失敗狀態寫不進資料庫（{type(exc2).__name__}），逾時後才會標為失敗")
    else:
        _log(app, f"report_id={report_id}", error=message)
    return JSONResponse(status_code=500, content={"detail": f"檔案已收下，但{message}（報告 #{report_id}）",
                                                  "code": "start_failed", "report_id": report_id})


async def upload_report_pdf(report_id: BoundedId, request: Request):
    """把自己下載的完整報告 PDF 上傳到同一篇報告；背景讀全文、重寫摘要."""
    app = request.app
    settings = upload.load_upload_settings()
    form, data = None, b""
    try:
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "multipart/form-data":
            raise UploadError(415, "bad_form", "只接受 multipart/form-data 表單")
        _check_declared_size(request, settings)
        await run_in_threadpool(_precheck_report, app, report_id, settings)
        form = await _read_form(request, settings)
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise UploadError(422, "missing_field", "請選擇要上傳的 PDF 檔")
        data = await file.read(settings.max_file_bytes + 1)          # one byte over the limit is enough to refuse
        pages, size = await run_in_threadpool(_keep_report_pdf, app, report_id, file.filename or "", data, settings)
    except UploadError as exc:
        await run_in_threadpool(_log, app, f"report_id={report_id} | 完整報告 PDF | {exc.log}",
                                error=exc.detail if exc.status >= 500 else None)
        return _error(exc)
    finally:
        if form is not None:
            await form.close()
        data = b""                                                    # drop the file as soon as possible
    await run_in_threadpool(_log, app, f"report_id={report_id} | 已收下完整報告 PDF（{pages} 頁，{size} bytes）")
    try:
        await run_in_threadpool(app.state.report_pdf_runner, report_id)
    except Exception as exc:
        return await run_in_threadpool(_start_failed, app, report_id, exc)
    return JSONResponse(status_code=202, content={"id": report_id, "report_upload_status": REPORT_UPLOAD_PROCESSING})


def register(app: FastAPI) -> None:
    app.add_api_route("/api/uploads", list_uploads, methods=["GET"], tags=["upload"],
                      dependencies=[Depends(require_session)])
    # login first, then the cross-site checks. No require_json: these are the two multipart routes.
    app.add_api_route("/api/uploads", create_upload, methods=["POST"], tags=["upload"], status_code=202,
                      dependencies=[Depends(require_session), Depends(require_same_origin)])
    app.add_api_route("/api/reports/{report_id}/report-pdf", upload_report_pdf, methods=["POST"], tags=["upload"],
                      status_code=202, dependencies=[Depends(require_session), Depends(require_same_origin)])
