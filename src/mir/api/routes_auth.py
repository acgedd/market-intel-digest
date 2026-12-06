"""Login, logout, who am I, and the login-protected API docs."""

from __future__ import annotations

import asyncio
import hmac
import sys
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, Response
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from mir.api.auth_store import EVENT_LOCKED, EVENT_LOGIN_FAIL, EVENT_LOGIN_OK, EVENT_LOGOUT, SessionInfo
from mir.api.errors import ApiError
from mir.api.passwords import verify_password
from mir.api.security import (COOKIE_NAME, client_ip, rate_limit_key, require_json, require_login_origin,
                              require_session)
from mir.api.timefmt import from_epoch
from mir.db import log_activity

WRONG_LOGIN = "帳號或密碼錯誤"     # the same text whether the name, the password or both are wrong

class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(max_length=200)
    password: str = Field(max_length=1024)


def record_auth(request: Request, event: str, ip: str, reason: str | None = None) -> None:
    """auth.db auth_events always; activity_log in mir.db when it is not busy (never the password)."""
    app = request.app
    app.state.auth.event(event, ip, reason)
    try:
        log_activity("auth", source=ip, reason=event + (f" | {reason}" if reason else ""),
                     engine=app.state.auth_log_engine)
    except Exception:
        print(f"[api] 登入事件 {event} 寫不進 mir.db 的動態紀錄，已保留在 auth.db 的 auth_events", file=sys.stderr)


def debug_login_ip(request: Request, ip: str, key: str, what: str) -> None:
    """MIR_DEBUG_LOGIN_IP=true only: print which IP a failed (or locked-out) login is counted under, for the
    deployment check. Never the name or the password. Header values are cut short and quoted,
    because a client can put anything in them."""
    if not request.app.state.settings.debug_login_ip:
        return
    peer = request.client.host if request.client else "unknown"

    def header(name: str) -> str:
        return repr(", ".join(request.headers.getlist(name))[:100])

    print(f"[api] MIR_DEBUG_LOGIN_IP {what}：計數用的 IP={ip}（計數鍵={key}，連線來源={peer}，"
          f"收到的 X-Real-IP={header('x-real-ip')}，收到的 X-Forwarded-For={header('x-forwarded-for')}）",
          file=sys.stderr)


def _credentials_ok(settings, username: str, password: str) -> bool:
    # Always run the slow hash, even for a wrong name, so timing does not reveal the name.
    password_ok = verify_password(password, settings.admin_password_hash)
    name_ok = hmac.compare_digest(username.encode("utf-8"), settings.admin_username.encode("utf-8"))
    return password_ok and name_ok


@asynccontextmanager
async def _one_at_a_time(app: FastAPI, key: str):
    """Logins from the same IP (or IPv6 /64) run one after another, so parallel requests
    cannot all pass the lock check before the fifth failure is recorded."""
    locks: dict = app.state.login_locks
    entry = locks.setdefault(key, [asyncio.Lock(), 0])
    entry[1] += 1
    try:
        async with entry[0]:
            yield
    finally:
        entry[1] -= 1
        if entry[1] == 0:
            locks.pop(key, None)


async def login(body: LoginBody, request: Request) -> Response:
    app = request.app
    store, s = app.state.auth, app.state.settings
    ip = client_ip(request)
    key = rate_limit_key(ip)

    if await run_in_threadpool(store.global_failures) >= s.global_fail_limit:
        await app.state.sleep(s.global_fail_delay_seconds)     # slow down, never lock everyone out

    async with _one_at_a_time(app, key):
        retry = await run_in_threadpool(store.lock_retry_after, key)
        if retry:
            debug_login_ip(request, ip, key, "鎖定中仍嘗試登入")
            await run_in_threadpool(record_auth, request, EVENT_LOCKED, ip, "鎖定中仍嘗試登入")
            minutes = (retry + 59) // 60
            raise ApiError(429, f"登入失敗太多次，請 {minutes} 分鐘後再試", code="auth.login_locked",
                           params={"minutes": minutes}, headers={"Retry-After": str(retry)})

        if not await run_in_threadpool(_credentials_ok, s, body.username, body.password):
            debug_login_ip(request, ip, key, "登入失敗")
            locked = await run_in_threadpool(store.record_attempt, key, False)
            await run_in_threadpool(record_auth, request, EVENT_LOGIN_FAIL, ip, WRONG_LOGIN)
            if locked:
                await run_in_threadpool(record_auth, request, EVENT_LOCKED, ip,
                                        f"{s.ip_fail_limit} 次失敗，鎖 {s.ip_lock_seconds // 60} 分鐘")
            raise ApiError(401, WRONG_LOGIN, code="auth.bad_credentials")

        await run_in_threadpool(store.record_attempt, key, True)
    await run_in_threadpool(store.purge_expired)
    token, _info = await run_in_threadpool(store.create_session, s.admin_username)
    await run_in_threadpool(record_auth, request, EVENT_LOGIN_OK, ip)
    response = Response(status_code=204)
    response.set_cookie(COOKIE_NAME, token, max_age=s.session_max_seconds, path="/", httponly=True,
                        samesite="strict", secure=s.cookie_secure)
    return response


async def logout(request: Request) -> Response:
    """Ends the session on the server (the old cookie stops working at once). 204 even if not logged in."""
    s = request.app.state.settings
    if await run_in_threadpool(request.app.state.auth.delete_session, request.cookies.get(COOKIE_NAME)):
        await run_in_threadpool(record_auth, request, EVENT_LOGOUT, client_ip(request))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="strict", secure=s.cookie_secure)
    return response


def me(session: SessionInfo = Depends(require_session)) -> dict:
    return {"username": session.username, "expires_at": from_epoch(session.expires_at)}


def register(app: FastAPI) -> None:
    """Routes are added to the app itself (not an APIRouter), so app.routes lists every route
    and the route-list security test sees them all."""
    app.state.login_locks = {}
    checks = [Depends(require_login_origin), Depends(require_json)]     # origin first, before any counting
    app.add_api_route("/api/auth/login", login, methods=["POST"], status_code=204, tags=["auth"],
                      dependencies=checks,
                      responses={401: {"description": WRONG_LOGIN}, 429: {"description": "失敗太多次，暫時鎖定"}})
    app.add_api_route("/api/auth/logout", logout, methods=["POST"], status_code=204, tags=["auth"],
                      dependencies=checks)
    app.add_api_route("/api/auth/me", me, methods=["GET"], tags=["auth"])
    add_docs_routes(app)


def add_docs_routes(app: FastAPI) -> None:
    """/docs and /openapi.json need login (decision 3). DOCS_ENABLED=false: not registered at all (404)."""
    if not app.state.settings.docs_enabled:
        return

    @app.get("/openapi.json", include_in_schema=False, dependencies=[Depends(require_session)])
    def openapi_json() -> JSONResponse:
        return JSONResponse(app.openapi())

    @app.get("/docs", include_in_schema=False, dependencies=[Depends(require_session)])
    def docs():
        return get_swagger_ui_html(openapi_url="/openapi.json", title="MIR API")
