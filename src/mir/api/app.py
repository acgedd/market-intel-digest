"""FastAPI application factory.

Only routes written out under /api/ exist (plus the login-protected /docs and
/openapi.json). Nothing serves files from disk, so .env, *.db, output/ and
uploads/ can never be read through the API. No CORS: in development the Vite
dev server forwards /api to this server, so the browser sees one origin.
"""

from __future__ import annotations

import sys

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine

from mir.api.config import ApiSettings
from mir.api.database import open_report_db
from mir.db import log_activity, redact

INTERNAL_ERROR = "伺服器內部錯誤，已記錄。請稍後再試"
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


def _validation_message(exc: RequestValidationError) -> str:
    parts = []
    for err in exc.errors():
        where = ".".join(str(x) for x in err.get("loc", ()) if x not in ("query", "body", "path", "header"))
        parts.append(f"{where or '參數'}：{err.get('msg', '格式錯誤')}")
    return "參數錯誤：" + "；".join(parts)


def log_api_error(app: FastAPI, where: str, exc: BaseException) -> None:
    """Never silent: print to the server log and write an activity_log row (if mir.db accepts it)."""
    message = redact(f"{type(exc).__name__}: {exc}")
    print(f"[api] {where} 失敗：{message}", file=sys.stderr)
    try:
        log_activity("api_error", source=where, error=message, engine=app.state.engine)
    except Exception:  # log_activity already printed why it failed
        pass


def create_app(settings: ApiSettings, *, engine: Engine | None = None) -> FastAPI:
    if engine is None:
        engine, _ = open_report_db(settings)
    app = FastAPI(title="MIR 市場情資 API", version="0.1.0",
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.engine = engine
    app.add_middleware(SecurityHeaders)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"detail": _validation_message(exc)})

    @app.exception_handler(Exception)
    async def _internal_error(request: Request, exc: Exception):
        log_api_error(app, f"{request.method} {request.url.path}", exc)
        return JSONResponse(status_code=500, content={"detail": INTERNAL_ERROR})

    @app.get("/api/health", tags=["system"])
    def health() -> dict:
        """Liveness only. No version, path or database state."""
        return {"ok": True}

    return app
