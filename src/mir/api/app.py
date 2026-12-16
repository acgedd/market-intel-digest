"""FastAPI application factory.

Only routes written out under /api/ exist (plus the login-protected /docs and
/openapi.json; with MIR_WEB_DIST set, also the front-end pages in routes_web.py).
No route opens a file named by a request, so .env, *.db, output/ and uploads/ can
never be read through the API. No CORS: in development the Vite dev server
forwards /api to this server, so the browser sees one origin.
"""

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from http import HTTPStatus
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from sqlalchemy import Engine, create_engine
from starlette.concurrency import run_in_threadpool

from mir.api import (routes_activity, routes_auth, routes_curate, routes_english, routes_newsletter, routes_reports,
                     routes_settings, routes_uploads, routes_web)
from mir.api.auth_store import AuthStore, AuthStoreBusy
from mir.api.config import ApiSettings, check_auth_settings
from mir.api.database import ReportDbBusy, make_write_engine, open_report_db
from mir.api.errors import (INVALID, NOT_FOUND, SERVER_BUSY, SERVER_BUSY_NOT_SAVED, SERVER_ERROR, ApiError, code_for_status,
                            error_body)
from mir import llm, report_upload, upload
from mir.db import log_activity, redact
from mir.scheduler import SchedulerLoop, reap_stale, spawn_scheduled_run
from mir.settings import load_schedule_settings

INTERNAL_ERROR = "伺服器內部錯誤，已記錄。請稍後再試"
BUSY = "系統忙碌，請稍後再試"
NOT_SAVED_BUSY = "系統忙碌（資料正在更新，可能正在跑品質檢查），這次沒有儲存，請稍後再試"
BUSY_RETRY_SECONDS = 60
SECURITY_HEADERS = [(b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer")]


class SecurityHeaders:
    """Pure ASGI middleware (does not buffer streaming responses such as SSE)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                names = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [
                    h for h in SECURITY_HEADERS if h[0] not in names]
            await send(message)

        await self.app(scope, receive, send_with_headers)


class NoSlashRedirect:
    """A path ending in "/" is 404: under /api/ always, and in web mode every path except "/".

    Starlette would otherwise answer 307 with the address without the slash. Behind a TLS proxy
    (proxy_headers=False) that Location starts with http://, so the client would leave https: a POST to
    /api/auth/login/ would send the password again, unencrypted. Pure ASGI, so SSE is not buffered.
    """

    def __init__(self, app, *, pages: bool):
        self.app = app
        self.pages = pages             # web mode: the rule covers page and file paths too

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope["path"]
            if path != "/" and path.endswith("/") and (self.pages or path.startswith("/api/")):
                return await JSONResponse({"detail": "Not Found", "code": NOT_FOUND}, status_code=404)(scope, receive, send)
        await self.app(scope, receive, send)


def _status_phrase(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "Error"


def _validation_message(exc: RequestValidationError) -> str:
    parts = []
    for err in exc.errors():
        where = ".".join(str(x)[:32] for x in err.get("loc", ())      # a key the client sent is echoed cut
                         if x not in ("query", "body", "path", "header"))
        parts.append(f"{where or '參數'}：{err.get('msg', '格式錯誤')}")
    return "參數錯誤：" + "；".join(parts)


def log_api_error(app: FastAPI, where: str, exc: BaseException, *, engine: Engine | None = None) -> None:
    """Never silent: print to the server log and write an activity_log row (if mir.db accepts it)."""
    message = redact(f"{type(exc).__name__}: {exc}")
    print(f"[api] {where} 失敗：{message}", file=sys.stderr)
    try:
        log_activity("api_error", source=where, error=message, engine=engine or app.state.engine)
    except Exception:  # log_activity already printed why it failed
        print(f"[api] {where} 的錯誤寫不進動態紀錄，只留在這份日誌", file=sys.stderr)


def _setup_scheduler(app: FastAPI, settings: ApiSettings, engine: Engine) -> None:
    """Collection runs (s23). `app.state.spawn(row_id) -> pid` starts the child process; the settings route
    and tests may replace it. A run a former server left `running` is marked `interrupted` at every start
    (also with the scheduler off), so it can never hold the lock for ever. The weekly loop exists only with
    MIR_SCHEDULER=true and runs while the app runs (lifespan)."""
    db_path = Path(engine.url.database).resolve()
    app.state.spawn = lambda row_id: spawn_scheduled_run(row_id, db_path, settings.keywords_path)
    try:
        reap_stale(app.state.write_engine)
    except Exception as exc:                    # never silent, but a busy database must not stop the server
        log_api_error(app, "start-up reap_stale", exc)
    app.state.scheduler = None
    if settings.scheduler_enabled:
        app.state.scheduler = SchedulerLoop(engine, app.state.write_engine, load_schedule_settings(),
                                            lambda row_id: app.state.spawn(row_id))


def create_app(settings: ApiSettings, *, engine: Engine | None = None,
               clock: Callable[[], float] = time.time,
               sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> FastAPI:
    """`clock` and `sleep` are swapped in tests (fake time, no real waiting)."""
    check_auth_settings(settings)          # no account configured: refuse to start
    if engine is None:
        engine, _ = open_report_db(settings)
    llm.fake_ai_enabled(engine.url.database)   # MIR_FAKE_AI=1 in an unsafe set-up: refuse to start (LLMError)
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        loop = _app.state.scheduler
        if loop is not None:
            loop.start()
        try:
            yield
        finally:
            if loop is not None:
                await run_in_threadpool(loop.stop)

    app = FastAPI(title="MIR 市場情資 API", version="0.1.0",
                  docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    # login events go to activity_log with a short lock wait, so a long pipeline write never stalls login
    app.state.auth_log_engine = create_engine(engine.url, connect_args={"timeout": 1})
    app.state.write_engine = make_write_engine(engine, settings.write_busy_seconds)     # curation writes
    app.state.clock = clock
    app.state.sleep = sleep
    app.state.auth = AuthStore(settings, clock)
    _setup_scheduler(app, settings, engine)
    db_path = Path(engine.url.database).resolve()
    app.state.upload_runner = lambda report_id: routes_uploads.spawn_upload(report_id, db_path, settings.keywords_path)
    app.state.report_pdf_runner = lambda report_id: routes_uploads.spawn_report_pdf(report_id, db_path,
                                                                                    settings.keywords_path)
    try:
        upload.reap_stale_uploads(app.state.write_engine, upload.load_upload_settings())
        report_upload.reap_stale(app.state.write_engine, upload.load_upload_settings())
    except Exception as exc:                    # never silent, but a busy database must not stop the server
        log_api_error(app, "start-up reap_stale_uploads", exc)
    app.add_middleware(NoSlashRedirect, pages=settings.web_dist is not None)  # first: SecurityHeaders wraps it
    app.add_middleware(SecurityHeaders)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"detail": _validation_message(exc), "code": INVALID})

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, exc: StarletteHTTPException):
        """Every HTTP error answers {detail, code[, params]}: an ApiError brings its own code, the router's own
        404 / 405 get a generic one. Headers (Retry-After) are kept; a status without a body stays bodiless."""
        headers = getattr(exc, "headers", None)
        if exc.status_code in (204, 304) or 100 <= exc.status_code < 200:
            return Response(status_code=exc.status_code, headers=headers)
        if isinstance(exc, ApiError):
            body = error_body(exc.detail, exc.code, exc.params)
        else:
            # a detail that is not text (a list or an object some library raised) is never echoed: the status phrase instead
            detail = exc.detail if isinstance(exc.detail, str) else _status_phrase(exc.status_code)
            body = error_body(detail, code_for_status(exc.status_code))
        return JSONResponse({**body}, status_code=exc.status_code, headers=headers)     # body: detail, code, params

    @app.exception_handler(AuthStoreBusy)
    async def _auth_busy(request: Request, exc: AuthStoreBusy):
        log_api_error(app, f"{request.method} {request.url.path}", exc)
        return JSONResponse(status_code=503, content={"detail": BUSY, "code": SERVER_BUSY})

    @app.exception_handler(ReportDbBusy)
    async def _report_db_busy(request: Request, exc: ReportDbBusy):
        # the lock is probably still held: wait only 1 s for the error row, off the event loop
        await run_in_threadpool(log_api_error, app, f"{request.method} {request.url.path}", exc,
                                engine=app.state.auth_log_engine)
        return JSONResponse(status_code=503, content={"detail": NOT_SAVED_BUSY, "code": SERVER_BUSY_NOT_SAVED},
                            headers={"Retry-After": str(BUSY_RETRY_SECONDS)})

    @app.exception_handler(Exception)
    async def _internal_error(request: Request, exc: Exception):
        log_api_error(app, f"{request.method} {request.url.path}", exc)
        return JSONResponse(status_code=500, content={"detail": INTERNAL_ERROR, "code": SERVER_ERROR})

    @app.get("/api/health", tags=["system"])
    def health() -> dict:
        """Liveness only. No version, path or database state."""
        return {"ok": True}

    routes_auth.register(app)
    routes_reports.register(app)
    routes_activity.register(app)
    routes_curate.register(app)
    routes_english.register(app)
    routes_newsletter.register(app)
    routes_settings.register(app)
    routes_uploads.register(app)
    if settings.web_dist is not None:
        routes_web.register(app)           # production only: pages and assets on the same address
    return app
