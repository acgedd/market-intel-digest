"""Web mode (MIR_WEB_DIST set): serve the built front end on the same address as the API
(front-end plan 6.3). Not registered at all when the setting is empty.

No folder is mounted and no request ever opens a file: index.html and the files
listed in dist/assets/ are read into memory once, at start-up. A request can only
pick a name from that list, so .env, databases, uploads/ and output/ cannot be
reached whatever the path says. A new build needs an API restart.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import JSONResponse

from mir.api.config import check_web_dist

ASSET_NAME = re.compile(r"[A-Za-z0-9._-]+")
REPORT_ID = re.compile(r"[0-9]{1,18}")
# Written out instead of using mimetypes: the Windows registry can give .js a wrong type.
# A file with any other extension (.db, .env, .map, .json ...) is never served.
CONTENT_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}
LONG_CACHED = (".js", ".css")          # the build puts a content hash in these names
LONG_CACHE = "public, max-age=31536000, immutable"
CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
))
# The paths of web/src/App.tsx. /reports/{report_id} is added separately (digits only).
SPA_PATHS = ("/", "/login", "/activity", "/reports", "/upload", "/curate", "/newsletter", "/settings")


class NoSlashRedirect:
    """Outside /api/, a path ending in "/" (other than "/" itself) is 404.

    Starlette would otherwise redirect /login/ to /login. Behind a TLS proxy (proxy_headers=False) the
    Location it writes starts with http://, so the browser would leave https and could send the password
    unencrypted. /api/ paths are passed on untouched. Pure ASGI, so SSE is not buffered.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope["path"]
            if path != "/" and path.endswith("/") and not path.startswith("/api/"):
                return await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, send)
        await self.app(scope, receive, send)


def load_assets(folder: Path) -> dict[str, tuple[bytes, str]]:
    """name -> (content, content type) for the files directly in dist/assets/.
    Anything else found there is skipped and printed, never silently."""
    assets: dict[str, tuple[bytes, str]] = {}
    for entry in sorted(folder.iterdir()):
        content_type = CONTENT_TYPES.get(entry.suffix.lower())
        if (entry.is_symlink() or not entry.is_file() or entry.name.startswith(".")
                or not ASSET_NAME.fullmatch(entry.name) or content_type is None):
            print(f"[api] 前端建置資料夾的 assets/{entry.name} 不提供下載（不是允許的前端檔案）", file=sys.stderr)
            continue
        assets[entry.name] = (entry.read_bytes(), content_type)
    return assets


def register(app: FastAPI) -> None:
    """Call only when settings.web_dist is set. Routes are added to the app itself (see routes_auth)."""
    dist: Path = app.state.settings.web_dist
    check_web_dist(dist)
    index = (dist / "index.html").read_bytes()
    assets = load_assets(dist / "assets")

    async def asset(name: str) -> Response:
        found = assets.get(name) if ASSET_NAME.fullmatch(name) else None
        if found is None:
            raise HTTPException(status_code=404)
        content, content_type = found
        headers = {"content-type": content_type}
        if Path(name).suffix.lower() in LONG_CACHED:
            headers["cache-control"] = LONG_CACHE      # otherwise SecurityHeaders adds no-store
        return Response(content, headers=headers)

    def index_response() -> Response:
        return Response(index, headers={"content-type": "text/html; charset=utf-8",
                                        "cache-control": "no-store",
                                        "content-security-policy": CONTENT_SECURITY_POLICY})

    async def page() -> Response:
        return index_response()

    async def report_page(report_id: str) -> Response:
        if not REPORT_ID.fullmatch(report_id):
            raise HTTPException(status_code=404)
        return index_response()

    # HEAD as well, for curl -I and uptime monitors: same status and headers, the server drops the body.
    methods = ["GET", "HEAD"]
    app.add_api_route("/assets/{name}", asset, methods=methods, include_in_schema=False)
    for path in SPA_PATHS:
        app.add_api_route(path, page, methods=methods, include_in_schema=False)
    app.add_api_route("/reports/{report_id}", report_page, methods=methods, include_in_schema=False)
