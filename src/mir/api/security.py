"""Request checks shared by the routes: real client IP, login required, JSON only."""

from __future__ import annotations

import ipaddress

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from mir.api.auth_store import SessionInfo
from mir.api.config import IpNetwork

COOKIE_NAME = "mir_session"
NOT_LOGGED_IN = "請先登入"


def _ip(value: str):
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def _trusted(value: str, networks: tuple[IpNetwork, ...]) -> bool:
    ip = _ip(value)
    return ip is not None and any(ip in net for net in networks)


def client_ip(request: Request) -> str:
    """The connection's IP. X-Forwarded-For is used only when the connection comes from a
    TRUSTED_PROXIES address (addition C); then the right-most hop that is not a trusted proxy
    is the client. Without trusted proxies a forged header changes nothing."""
    peer = request.client.host if request.client else "unknown"
    networks = request.app.state.settings.trusted_proxies
    if not networks or not _trusted(peer, networks):
        return peer
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    for hop in reversed(hops):
        if _ip(hop) is None:
            return peer              # garbage in the header: do not trust any of it
        if not _trusted(hop, networks):
            return hop
    return hops[0] if hops else peer


async def require_session(request: Request) -> SessionInfo:
    """Dependency for every protected route: 401 unless the cookie is a live session."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail=NOT_LOGGED_IN)
    session = await run_in_threadpool(request.app.state.auth.get_session, token)
    if session is None:
        raise HTTPException(status_code=401, detail=NOT_LOGGED_IN)
    request.state.session = session
    return session


def require_json(request: Request) -> None:
    """Login and logout accept JSON only (with SameSite=Strict this blocks cross-site form posts)."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="只接受 Content-Type: application/json")
