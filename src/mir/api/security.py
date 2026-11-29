"""Request checks shared by the routes: real client IP, login required, same origin, JSON only."""

from __future__ import annotations

import ipaddress
import sys
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from mir.api.auth_store import SessionInfo
from mir.api.config import DEFAULT_PORTS, IpNetwork, host_port

COOKIE_NAME = "mir_session"
NOT_LOGGED_IN = "請先登入"
CSRF_HEADER = "x-mir-request"                    # the front end sends X-MIR-Request: 1 on every write
MISSING_CSRF_HEADER = "缺少安全標頭，請從儀表板操作"
BAD_ORIGIN = "請求來源不符，已拒絕"


def _ip(value: str):
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def _trusted(value: str, networks: tuple[IpNetwork, ...]) -> bool:
    ip = _ip(value)
    return ip is not None and any(ip in net for net in networks)


def client_ip(request: Request) -> str:
    """The IP the login limit counts. Normally the connection's own IP.

    Only when the connection comes from a TRUSTED_PROXIES address is X-Real-IP read: the Agent37
    proxy overwrites that header with the real client IP. X-Forwarded-For is never read: that proxy
    passes a client's own X-Forwarded-For through unchanged, so it could be forged. A missing,
    repeated or malformed X-Real-IP falls back to the proxy's IP. Without trusted proxies, or from
    any other address, every forwarding header is ignored."""
    peer = request.client.host if request.client else "unknown"
    networks = request.app.state.settings.trusted_proxies
    if not networks or not _trusted(peer, networks):
        return peer
    values = request.headers.getlist("x-real-ip")
    if len(values) != 1:
        return peer                  # missing, or added twice (one copy may come from the client)
    real = _ip(values[0])
    if real is None or getattr(real, "scope_id", None):
        return peer                  # not one plain IP (an IPv6 zone id like %eth0 is never a client's)
    return str(real)


def rate_limit_key(ip: str) -> str:
    """Key for the per-IP failure limit. IPv6 clients usually own a whole /64, so the limit
    counts the /64, not single addresses (otherwise rotating addresses bypasses it)."""
    addr = _ip(ip)
    if addr is None:
        return ip
    if addr.version == 6:
        if addr.ipv4_mapped is not None:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr)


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


def requested_host(request: Request) -> str:
    """The host the browser asked for: the Host header. When the connection comes from a
    TRUSTED_PROXIES address and has X-Forwarded-Host, that header instead. It may be a list
    (also over repeated header lines); the right-most entry counts, the one our proxy added.
    Anything left of it may come from the client."""
    peer = request.client.host if request.client else ""
    forwarded = request.headers.getlist("x-forwarded-host")
    if forwarded and _trusted(peer, request.app.state.settings.trusted_proxies):
        return ",".join(forwarded).split(",")[-1].strip()
    return request.headers.get("host", "")


def _reject(request: Request, message: str) -> None:
    """403 for a request that fails the cross-site checks. Never silent; no cookie in the log."""
    print(f"[api] 拒絕寫入請求 {request.method} {request.url.path}：{message}"
          f"（Origin={request.headers.get('origin', '')[:200]!r}，比對的主機={requested_host(request)[:200]!r}）",
          file=sys.stderr)
    raise HTTPException(status_code=403, detail=message)


def _check_source(request: Request, source: str) -> None:
    """403 unless `source` (an Origin or Referer value) names the requested host, or is listed
    in MIR_ALLOWED_ORIGINS. The scheme is not compared with the host: a proxy may end https."""
    try:
        u = urlsplit(source)
    except ValueError:
        u = None
    if u is None or u.scheme not in DEFAULT_PORTS or not u.netloc:     # includes "null" and ""
        _reject(request, BAD_ORIGIN)
    netloc = host_port(u.netloc, u.scheme)
    if netloc == host_port(requested_host(request), u.scheme):
        return
    if f"{u.scheme}://{netloc}" in request.app.state.settings.allowed_origins:
        return
    _reject(request, BAD_ORIGIN)


def require_login_origin(request: Request) -> None:
    """Login and logout: an Origin header, when sent, must be this site. It runs before the
    password check, so a rejected request never counts as a failed login. Without Origin
    (not a browser) nothing changes; Referer and X-MIR-Request are not asked for."""
    origin = request.headers.get("origin")
    if origin is not None:
        _check_source(request, origin)


def require_same_origin(request: Request) -> None:
    """CSRF check for the write routes (s21 plan 3.2), on top of SameSite=Strict, which treats
    sibling subdomains as the same site.

    1. X-MIR-Request: 1. A page from another origin needs a CORS preflight to send it, and
       this API allows no CORS.
    2. Origin (else Referer), when present, must pass _check_source."""
    if request.headers.get(CSRF_HEADER) != "1":
        _reject(request, MISSING_CSRF_HEADER)
    source = request.headers.get("origin")
    if source is None:
        source = request.headers.get("referer")
    if source is not None:
        _check_source(request, source)


def require_json(request: Request) -> None:
    """Login, logout and the write routes accept JSON only (with SameSite=Strict this blocks
    cross-site form posts)."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="只接受 Content-Type: application/json")
