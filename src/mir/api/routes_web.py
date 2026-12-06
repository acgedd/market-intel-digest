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

from mir.api.config import ApiConfigError, check_web_dist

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
LONG_CACHED = (".js", ".css", ".woff", ".woff2")   # the build puts a content hash in these names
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
# The same policy written into the page itself (docs/features/csp_proxy.feature): the public proxy replaces
# the header with "frame-ancestors *", and a <meta> policy is applied on top of whatever header arrives.
# frame-ancestors cannot be given in a <meta> (browsers ignore it and warn), so it is left out here;
# the page refuses to show itself inside a frame instead (web/src/lib/framed.ts).
META_CONTENT_SECURITY_POLICY = "; ".join(
    rule for rule in CONTENT_SECURITY_POLICY.split("; ") if not rule.startswith("frame-ancestors ")
)
CHARSET_META = re.compile(rb"<meta\s+charset=[^>]*>", re.IGNORECASE)
ANY_CSP_META = re.compile(rb"<meta[^>]+http-equiv\s*=\s*[\"']?content-security-policy", re.IGNORECASE)
FIRST_LOAD_TAG = re.compile(rb"<(?:script|link)\b", re.IGNORECASE)
# The paths of web/src/App.tsx. /reports/{report_id} is added separately (digits only).
SPA_PATHS = ("/", "/login", "/activity", "/reports", "/upload", "/curate", "/newsletter", "/settings")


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


def with_csp_meta(index: bytes, dist: Path) -> bytes:
    """index.html with the CSP <meta> right after <meta charset>, before any script or stylesheet.

    Refuses (ApiConfigError, the API does not start) when there is no <meta charset> to put it after, when
    a script or stylesheet comes before it, or when the page already has a CSP meta of its own.
    """
    def wrong(why: str) -> ApiConfigError:
        return ApiConfigError(f"MIR_WEB_DIST 的 index.html {why}：{dist}（重新執行 npm run build）")

    if ANY_CSP_META.search(index):
        raise wrong("已經有 Content-Security-Policy 的 meta，伺服器不會再加一份")
    charsets = CHARSET_META.findall(index)
    if len(charsets) != 1:
        raise wrong("要剛好有一個 <meta charset>，CSP meta 要放在它後面")
    charset = CHARSET_META.search(index)
    first_load = FIRST_LOAD_TAG.search(index)
    if first_load is not None and first_load.start() < charset.start():
        raise wrong("在 <meta charset> 之前就有 script 或 link")
    meta = f'<meta http-equiv="Content-Security-Policy" content="{META_CONTENT_SECURITY_POLICY}">'.encode()
    return index[:charset.end()] + meta + index[charset.end():]


def register(app: FastAPI) -> None:
    """Call only when settings.web_dist is set. Routes are added to the app itself (see routes_auth)."""
    dist: Path = app.state.settings.web_dist
    check_web_dist(dist)
    index = with_csp_meta((dist / "index.html").read_bytes(), dist)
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
