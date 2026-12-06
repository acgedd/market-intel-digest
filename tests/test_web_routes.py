"""Tests for web mode (MIR_WEB_DIST): the API also serves the built front end (frontend plan 6.3).

Everything runs on a fake web/dist in tmp_path and a temporary database: no real
.env, mir.db, data/ or built front end is read.
"""

from __future__ import annotations

import contextlib
import http.client
import re
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.routing import Mount

from mir import db
from mir.api.config import ApiConfigError, load_api_settings
from tests.test_api import (ALLOWED_NON_API, PUBLIC_ROUTES, TEST_HASH, TEST_PASSWORD, TEST_PEPPER, TEST_USER,
                            WRITE_ROUTES, FakeClock, add_report, build_app, get_routes, login, make_settings,
                            summarized)

MARKER = "ZZ-WEB-MODE-SECRET-4419"
INDEX_HTML = (
    '<!doctype html><html lang="zh-Hant-TW"><head><meta charset="UTF-8" />'
    '<script type="module" crossorigin src="/assets/index-AbC_1.js"></script>'
    '<link rel="stylesheet" crossorigin href="/assets/index-XyZ-2.css">'
    '</head><body><div id="root"></div></body></html>'
)
JS_BODY = "console.log('app');\n"
CSS_BODY = "body{margin:0}\n"

SPA_PATHS = ["/", "/login", "/activity", "/reports", "/reports/1", "/reports/987654", "/upload", "/curate",
             "/newsletter", "/settings", "/login?next=%2Freports"]
SPA_ROUTES = {"/", "/login", "/activity", "/reports", "/reports/{report_id}", "/upload", "/curate",
              "/newsletter", "/settings"}
ASSET_ROUTE = "/assets/{name}"
LONG_CACHE = "public, max-age=31536000, immutable"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def dist(tmp_path) -> Path:
    """A fake project root: web/dist with real assets, plus secret files all around it."""
    root = tmp_path / "web" / "dist"
    write(root / "index.html", INDEX_HTML)
    write(root / "assets" / "index-AbC_1.js", JS_BODY)
    write(root / "assets" / "index-XyZ-2.css", CSS_BODY)
    write(root / "assets" / "logo-1.svg", "<svg xmlns='http://www.w3.org/2000/svg'/>")
    write(root / "assets" / "x-abc123.woff2", "wOF2-fake-font")
    write(root / "assets" / "y-abc123.woff", "wOFF-fake-font")
    # things that must never be served, even though they are inside or next to dist
    write(root / ".env", f"ANTHROPIC_API_KEY={MARKER}\n")
    write(root / "notes.txt", MARKER)
    write(root / "assets" / ".env", MARKER)
    write(root / "assets" / "mir.db", MARKER)
    write(root / "assets" / "dump.sqlite", MARKER)
    write(root / "assets" / "with space.js", MARKER)
    write(root / "assets" / "nested" / "deep.js", MARKER)
    for rel in (".env", "mir.db", "data/mir.db", "data/auth.db", "data/backups/x.db", "output/x.md",
                "uploads/x.pdf", "web/.env", "server.log", "requirements.txt"):
        write(tmp_path / rel, MARKER)
    return root


@pytest.fixture
def mir_db_path(tmp_path) -> Path:
    path = tmp_path / "db" / "mir-web-test.db"
    path.parent.mkdir()
    db.init_db(db.get_engine(f"sqlite:///{path.as_posix()}"))
    return path


@pytest.fixture
def clock_and_sleeps():
    return FakeClock(), []


@pytest.fixture
def web_app(mir_db_path, tmp_path, dist, clock_and_sleeps):
    app = build_app(make_settings(mir_db_path, tmp_path, web_dist=dist), *clock_and_sleeps)
    add_report(app.state.engine, 1, extracted_text=f"Full text. {MARKER}", **summarized(n=1))
    return app


@pytest.fixture
def web(web_app):
    with TestClient(web_app, follow_redirects=False) as c:
        yield c


# ---------- settings ----------

def base_env(mir_db_path: Path, tmp_path: Path, **extra) -> dict[str, str]:
    return {"MIR_ADMIN_USERNAME": TEST_USER, "MIR_ADMIN_PASSWORD_HASH": TEST_HASH,
            "MIR_SESSION_PEPPER": TEST_PEPPER, "MIR_DB_PATH": str(mir_db_path),
            "MIR_AUTH_DB_PATH": str(tmp_path / "auth.db"), **extra}


@pytest.mark.parametrize("extra", [{}, {"MIR_WEB_DIST": ""}, {"MIR_WEB_DIST": "   "}])
def test_web_mode_off_by_default(extra, mir_db_path, tmp_path):
    assert load_api_settings(base_env(mir_db_path, tmp_path, **extra)).web_dist is None


def test_web_dist_setting_absolute_path(mir_db_path, tmp_path, dist):
    assert load_api_settings(base_env(mir_db_path, tmp_path, MIR_WEB_DIST=str(dist))).web_dist == dist.resolve()


def test_web_dist_relative_path_is_from_project_root(mir_db_path, tmp_path, dist, monkeypatch):
    """Not from the current folder: MIR_WEB_DIST=web/dist works however the API was started."""
    from mir.api import config
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.chdir(tmp_path / "db")
    assert load_api_settings(base_env(mir_db_path, tmp_path, MIR_WEB_DIST="web/dist")).web_dist == dist.resolve()


@pytest.mark.parametrize("broken", ["missing_folder", "no_index", "no_assets", "empty_assets",
                                    "index_names_missing_asset"])
def test_bad_web_dist_refuses_to_start(broken, mir_db_path, tmp_path, dist, clock_and_sleeps):
    """A wrong folder stops the API with a message; it never starts without the front end silently."""
    target = dist
    if broken == "missing_folder":
        target = tmp_path / "nope"
    elif broken == "no_index":
        (dist / "index.html").unlink()
    elif broken == "no_assets":
        target = tmp_path / "only-index"
        write(target / "index.html", INDEX_HTML)
    elif broken == "empty_assets":
        target = tmp_path / "empty-assets"
        write(target / "index.html", INDEX_HTML)
        (target / "assets").mkdir()
    else:
        (dist / "assets" / "index-AbC_1.js").unlink()
    with pytest.raises(ApiConfigError, match="MIR_WEB_DIST"):
        settings = load_api_settings(base_env(mir_db_path, tmp_path, MIR_WEB_DIST=str(target)))
        build_app(settings, *clock_and_sleeps)


def test_web_mode_off_adds_no_routes(mir_db_path, tmp_path, dist, clock_and_sleeps):
    app = build_app(make_settings(mir_db_path, tmp_path), *clock_and_sleeps)
    paths = {p for _m, p in get_routes(app)}
    assert not paths & (SPA_ROUTES | {ASSET_ROUTE})
    with TestClient(app) as c:
        for path in ("/", "/login", "/reports", "/assets/index-AbC_1.js"):
            assert c.get(path).status_code == 404, path


# ---------- the pages ----------

@pytest.mark.parametrize("path", SPA_PATHS)
def test_spa_paths_return_index(web, path):
    r = web.get(path)
    assert r.status_code == 200
    # the built index.html, with only the CSP meta added (docs/features/csp_proxy.feature C-01)
    assert without_csp_meta(r.text) == INDEX_HTML
    assert r.headers["content-type"] == "text/html; charset=utf-8"
    assert r.headers.get_list("cache-control") == ["no-store"]
    assert r.headers["x-content-type-options"] == "nosniff"


# ---------- docs/features/csp_proxy.feature: the CSP also lives in the page (C-01, C-02, C-03, C-05) ----------

CSP_META = re.compile(r'<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]*)"\s*/?>', re.IGNORECASE)


def without_csp_meta(html: str) -> str:
    return CSP_META.sub("", html, count=1)


def csp_rules(policy: str) -> dict[str, str]:
    return dict(part.strip().split(" ", 1) for part in policy.split(";") if part.strip())


def test_c02_index_has_content_security_policy(web):
    csp = web.get("/").headers["content-security-policy"]
    rules = csp_rules(csp)
    assert rules["default-src"] == "'self'"
    assert rules["script-src"] == "'self'"
    assert rules["object-src"] == "'none'"
    assert rules["frame-ancestors"] == "'none'"
    assert rules["base-uri"] == "'none'"
    assert "unsafe" not in csp and "*" not in csp and "http" not in csp


@pytest.mark.parametrize("path", ["/", "/curate", "/reports/1"])
def test_c01_page_carries_one_csp_meta_equal_to_the_header_without_frame_ancestors(web, path):
    r = web.get(path)
    metas = CSP_META.findall(r.text)
    assert len(metas) == 1, metas
    meta_rules = csp_rules(metas[0])
    header_rules = csp_rules(r.headers["content-security-policy"])
    assert "frame-ancestors" not in meta_rules            # a meta cannot carry it; browsers warn about it
    assert meta_rules == {k: v for k, v in header_rules.items() if k != "frame-ancestors"}
    assert meta_rules["script-src"] == "'self'" and meta_rules["default-src"] == "'self'"


def test_c01_csp_meta_comes_after_charset_and_before_every_script_and_stylesheet(web):
    html = web.get("/").text
    meta_at = CSP_META.search(html).start()
    assert html.lower().index("<meta charset") < meta_at
    assert meta_at < html.index("<script")
    assert meta_at < html.index("<link")
    assert meta_at < html.lower().index("</head>")


def test_c01_get_on_a_real_server_has_the_meta_and_head_has_no_body(live_web):
    status, body, _headers = exchange(live_web, "GET", "/curate")
    assert status == 200 and len(CSP_META.findall(body.decode("utf-8"))) == 1
    status, body, _headers = exchange(live_web, "HEAD", "/curate")
    assert status == 200 and body == b""


@pytest.mark.parametrize("broken", ["no_charset", "already_has_csp_meta"])
def test_c03_index_without_charset_or_with_a_csp_meta_refuses_to_start(broken, mir_db_path, tmp_path, dist,
                                                                      clock_and_sleeps):
    if broken == "no_charset":
        html = INDEX_HTML.replace('<meta charset="UTF-8" />', "")
    else:
        html = INDEX_HTML.replace('<meta charset="UTF-8" />',
                                  '<meta charset="UTF-8" /><meta http-equiv="Content-Security-Policy" '
                                  "content=\"default-src 'self'\">")
    write(dist / "index.html", html)
    with pytest.raises(ApiConfigError, match="MIR_WEB_DIST") as caught:
        settings = load_api_settings(base_env(mir_db_path, tmp_path, MIR_WEB_DIST=str(dist)))
        build_app(settings, *clock_and_sleeps)
    assert "index.html" in str(caught.value)


def test_c05_dev_index_html_has_no_csp_meta():
    """npm run dev serves web/index.html with inline scripts of its own: a meta there would block them."""
    source = (Path(__file__).resolve().parents[1] / "web" / "index.html").read_text(encoding="utf-8")
    assert "content-security-policy" not in source.lower()


def test_spa_pages_need_no_login_but_data_does(web):
    assert web.get("/reports/1").status_code == 200
    assert web.get("/api/reports/1").status_code == 401


# ---------- assets ----------

@pytest.mark.parametrize("name, content_type, body", [
    ("index-AbC_1.js", "text/javascript; charset=utf-8", JS_BODY),
    ("index-XyZ-2.css", "text/css; charset=utf-8", CSS_BODY),
])
def test_js_and_css_are_cached_long(web, name, content_type, body):
    r = web.get(f"/assets/{name}")
    assert r.status_code == 200
    assert r.text == body
    assert r.headers["content-type"] == content_type
    assert r.headers.get_list("cache-control") == [LONG_CACHE]   # not also the API's no-store
    assert r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("name, content_type", [
    ("x-abc123.woff2", "font/woff2"),
    ("y-abc123.woff", "font/woff"),
])
def test_font_assets_long_cached(web, name, content_type):
    """Hashed font files (ui dark redesign) are cached like js and css, not re-downloaded on every visit."""
    r = web.get(f"/assets/{name}")
    assert r.status_code == 200
    assert r.headers["content-type"] == content_type
    assert r.headers.get_list("cache-control") == [LONG_CACHE]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_other_asset_types_are_not_cached_long(web):
    r = web.get("/assets/logo-1.svg")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/svg+xml"
    assert r.headers.get_list("cache-control") == ["no-store"]


def test_skipped_asset_files_are_reported(mir_db_path, tmp_path, dist, clock_and_sleeps, capsys):
    """Never silent: a file in dist/assets that will not be served is printed at start-up."""
    build_app(make_settings(mir_db_path, tmp_path, web_dist=dist), *clock_and_sleeps)
    err = capsys.readouterr().err
    for name in (".env", "mir.db", "dump.sqlite", "with space.js", "nested"):
        assert name in err


def test_asset_list_is_fixed_at_startup(web, dist):
    """A file dropped into dist/assets later is not served (the API restarts after every update)."""
    write(dist / "assets" / "late-1.js", MARKER)
    r = web.get("/assets/late-1.js")
    assert r.status_code == 404 and MARKER not in r.text


def test_asset_content_is_read_at_startup(web, dist):
    """No file is opened while answering a request."""
    write(dist / "assets" / "index-AbC_1.js", MARKER)
    write(dist / "index.html", MARKER)
    assert web.get("/assets/index-AbC_1.js").text == JS_BODY
    assert without_csp_meta(web.get("/").text) == INDEX_HTML


# ---------- everything else stays 404 ----------

BLOCKED_PATHS = [
    "/.env", "/mir.db", "/data/mir.db", "/data/auth.db", "/data/backups/x.db", "/output/x", "/output/x.md",
    "/uploads/x", "/uploads/x.pdf", "/web/.env", "/web/dist/index.html", "/index.html", "/notes.txt",
    "/server.log", "/requirements.txt", "/src/mir/api/config.py", "/favicon.ico",
    "/assets", "/assets/", "/assets/.env", "/assets/mir.db", "/assets/dump.sqlite", "/assets/with%20space.js",
    "/assets/nested/deep.js", "/assets/nested%2fdeep.js", "/assets/missing.js", "/assets/..",
    "/assets/../.env", "/assets/../index.html", "/assets/%2e%2e/.env", "/assets/%2e%2e%2f.env",
    "/assets/..%2f.env", "/assets/..%2f..%2f..%2f.env", "/assets/..%5c.env", "/assets/%252e%252e%252f.env",
    "/assets/index-AbC_1.js%00.env", "/assets/index-AbC_1.js/../../.env",
    "/reports/.env", "/reports/..%2f.env", "/reports/%2e%2e/.env", "/reports/abc", "/reports/1/.env",
    "/reports/1.env", "/reports/..%2f..%2fdata%2fauth.db", "/login/.env", "/activity/../.env",
    "/%2e%2e/.env", "/..%5c..%5c.env", "//.env", "/nothing-here", "/docs/../.env", "/api/../.env",
    "/api/nothing-here", "/api/reports/..%2f..%2f.env",
]


def assert_blocked(status: int, body: str, path: str) -> None:
    assert status in (404, 422), f"{path} -> {status}"
    assert MARKER not in body, path
    assert "ANTHROPIC_API_KEY" not in body and "TAVILY_API_KEY" not in body, path
    assert '<div id="root">' not in body, path


@contextlib.contextmanager
def running(app):
    """A real uvicorn server on a free local port, set up like `python -m mir api`."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning",
                                           proxy_headers=False, server_header=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "測試伺服器沒有啟動"
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@pytest.fixture
def live_web(web_app):
    with running(web_app) as port:
        yield port


def raw_request(port: int, path: str, headers: dict | None = None) -> tuple[int, str, dict[str, str]]:
    """The path goes on the wire exactly as written (no client-side cleaning of ".." or %2e)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", path, headers=headers or {})
        r = conn.getresponse()
        return r.status, r.read().decode("utf-8", "replace"), {k.lower(): v for k, v in r.getheaders()}
    finally:
        conn.close()


def session_cookie(web_app) -> dict[str, str]:
    from mir.api.security import COOKIE_NAME
    token, _info = web_app.state.auth.create_session(TEST_USER)
    return {"Cookie": f"{COOKIE_NAME}={token}"}


@pytest.mark.parametrize("logged_in", [False, True])
def test_blocked_paths_on_a_real_server(live_web, web_app, logged_in):
    """What anyone on the public URL can send: raw dot segments and encoded traversal."""
    headers = session_cookie(web_app) if logged_in else {}
    for path in BLOCKED_PATHS:
        status, body, _headers = raw_request(live_web, path, headers)
        assert_blocked(status, body, path)
    status, body, got = raw_request(live_web, "/assets/index-AbC_1.js")
    assert (status, body, got["cache-control"]) == (200, JS_BODY, LONG_CACHE)


# Behind a TLS proxy (proxy_headers=False) Starlette's slash redirect names an http:// address, so a
# browser following it would leave https. Outside /api/ nothing may redirect.
TRAILING_SLASH_PATHS = [
    "/data/auth.db/", "/.env/", "/output/x.md/", "/uploads/x.pdf/", "/assets/.env/", "/login/", "/login//",
    "/activity/", "/reports/", "/reports//", "/reports/1/", "/upload/", "/curate/", "/newsletter/",
    "/settings/", "/assets/", "/assets/x/", "/assets/index-AbC_1.js/", "/assets/index-AbC_1.js//",
    "/login%2F", "/docs/", "/openapi.json/", "/login/?next=%2Freports", "/nothing-here/",
]


@pytest.mark.parametrize("path", TRAILING_SLASH_PATHS)
@pytest.mark.parametrize("method", ["GET", "HEAD", "POST"])
def test_trailing_slash_is_404_without_a_redirect(web, method, path):
    r = web.request(method, path)           # the client does not follow redirects
    assert r.status_code == 404, f"{method} {path} -> {r.status_code} {r.headers.get('location')}"
    assert "location" not in r.headers
    assert MARKER not in r.text and '<div id="root">' not in r.text
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_trailing_slash_behind_a_tls_proxy_on_a_real_server(live_web):
    """What the proxy sends: the public host name and X-Forwarded-Proto. No answer may point to http://."""
    headers = {"Host": "mir.example.test", "X-Forwarded-Proto": "https"}
    for path in [*TRAILING_SLASH_PATHS, "//"]:      # "//" only on the wire: TestClient reads it as a URL
        status, _body, got = raw_request(live_web, path, headers)
        assert status == 404 and "location" not in got, f"{path} -> {status} {got.get('location')}"


# Under /api/ the rule holds with and without web mode: a redirect of POST /api/auth/login/ to an
# http:// address would send the password again, unencrypted.
ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
MODES = pytest.mark.parametrize("web_mode", [False, True], ids=["api-only", "web"])


def either_app(web_mode: bool, mir_db_path, tmp_path, dist, clock_and_sleeps):
    settings = make_settings(mir_db_path, tmp_path, web_dist=dist if web_mode else None)
    app = build_app(settings, *clock_and_sleeps)
    add_report(app.state.engine, 1, **summarized(n=1))
    return app


def api_slash_paths(app) -> list[str]:
    """Every API route with a slash added (so a new route is covered too), and odd spellings."""
    routes = {r.path.replace("{report_id}", "1") for r in app.routes
              if isinstance(r, APIRoute) and r.path.startswith("/api/")}
    assert {"/api/auth/login", "/api/reports/1", "/api/curation/export", "/api/activity/stream"} <= routes
    return sorted(path + "/" for path in routes) + [
        "/api/", "/api/nothing/", "/api/health//", "/api/health%2F", "/api/reports/?page=1",
        "/api/reports/filters//", "/api/reports/abc/", "/api/auth/login/?next=%2F"]


@MODES
@pytest.mark.parametrize("logged_in", [False, True], ids=["anon", "logged-in"])
def test_api_trailing_slash_is_the_normal_404(web_mode, logged_in, mir_db_path, tmp_path, dist, clock_and_sleeps):
    app = either_app(web_mode, mir_db_path, tmp_path, dist, clock_and_sleeps)
    with TestClient(app, follow_redirects=False) as c:
        if logged_in:
            assert login(c).status_code == 204
        normal = c.get("/api/nothing")
        assert (normal.status_code, normal.json()) == (404, {"detail": "Not Found", "code": "request.not_found"})
        for path in api_slash_paths(app):
            for method in ALL_METHODS:
                r = c.request(method, path)
                assert r.status_code == 404, f"{method} {path} -> {r.status_code} {r.headers.get('location')}"
                assert dict(r.headers) == dict(normal.headers), f"{method} {path}"     # so no Location
                assert r.content == normal.content or method == "HEAD", f"{method} {path}"


@MODES
def test_api_trailing_slash_does_nothing(web_mode, mir_db_path, tmp_path, dist, clock_and_sleeps):
    """A request with a slash never reaches its route: no login, logout, write or export."""
    app = either_app(web_mode, mir_db_path, tmp_path, dist, clock_and_sleeps)
    with TestClient(app, follow_redirects=False) as c:
        r = c.post("/api/auth/login/", json={"username": TEST_USER, "password": TEST_PASSWORD})
        assert r.status_code == 404 and "set-cookie" not in r.headers
        assert c.get("/api/auth/me").status_code == 401
        assert login(c).status_code == 204
        assert c.post("/api/auth/logout/", json={}).status_code == 404
        assert c.get("/api/auth/me").status_code == 200                      # still logged in
        before = len(db.recent_activity(100, engine=app.state.engine))
        for url, body in [("/api/reports/1/decision/", {"decision": "adopted"}),
                          ("/api/reports/1/classification/", {"category": "Technology"})]:
            assert c.put(url, json=body, headers={"X-MIR-Request": "1"}).status_code == 404
        assert c.get("/api/curation/export/").status_code == 404
        assert c.get("/api/reports/1/curation").json()["curation"]["decision"] == "undecided"
        assert len(db.recent_activity(100, engine=app.state.engine)) == before


@MODES
def test_api_trailing_slash_behind_a_tls_proxy_on_a_real_server(web_mode, mir_db_path, tmp_path, dist,
                                                                clock_and_sleeps):
    app = either_app(web_mode, mir_db_path, tmp_path, dist, clock_and_sleeps)
    proxy = {"Host": "mir.example.test", "X-Forwarded-Proto": "https"}
    headers = {**proxy, **session_cookie(app)}
    with running(app) as port:
        for path in api_slash_paths(app):
            status, body, got = raw_request(port, path, headers)
            assert (status, body) == (404, '{"detail":"Not Found","code":"request.not_found"}'), path
            assert "location" not in got, f"{path} -> {got.get('location')}"
        status, _body, got = raw_request(port, "/api/reports", headers)      # without the slash: as before
        assert status == 200 and "location" not in got


# ---------- HEAD (curl -I, uptime monitors) ----------

def exchange(port: int, method: str, path: str) -> tuple[int, bytes, dict[str, str]]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path)
        r = conn.getresponse()
        headers = {k.lower(): v for k, v in r.getheaders() if k.lower() != "date"}
        return r.status, r.read(), headers
    finally:
        conn.close()


@pytest.mark.parametrize("path", ["/", "/login", "/activity", "/reports", "/reports/1", "/upload", "/curate",
                                  "/newsletter", "/settings", "/assets/index-AbC_1.js",
                                  "/assets/index-XyZ-2.css", "/assets/logo-1.svg"])
def test_head_is_get_without_a_body(live_web, path):
    got_status, got_body, got_headers = exchange(live_web, "GET", path)
    status, body, headers = exchange(live_web, "HEAD", path)
    assert (got_status, status) == (200, 200)
    assert body == b"" and got_body != b""
    assert headers == got_headers and headers["content-length"] == str(len(got_body))


def test_head_nothing_follows_the_head_headers_on_the_wire(live_web):
    with socket.create_connection(("127.0.0.1", live_web), timeout=10) as sock:
        sock.sendall(b"HEAD /assets/index-AbC_1.js HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        raw = b""
        while chunk := sock.recv(4096):
            raw += chunk
    assert raw.startswith(b"HTTP/1.1 200") and raw.endswith(b"\r\n\r\n") and raw.count(b"\r\n\r\n") == 1


@pytest.mark.parametrize("path", ["/.env", "/assets/missing.js", "/assets/.env", "/reports/abc", "/data/mir.db"])
def test_head_of_a_blocked_path_is_404(web, path):
    assert web.head(path).status_code == 404


@pytest.mark.parametrize("path", ["/login", "/", "/reports/1", "/assets/index-AbC_1.js"])
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_other_methods_stay_405(web, method, path):
    assert web.request(method, path).status_code == 405


# ---------- route list in web mode ----------

def test_web_mode_routes_are_exactly_known(web_app):
    extra = set()
    for route in web_app.routes:
        assert not isinstance(route, Mount), f"不能掛載資料夾：{route.path}"
        assert isinstance(route, APIRoute), f"不認得的路由：{route!r}"
        if not (route.path.startswith("/api/") or route.path in ALLOWED_NON_API):
            extra.add(route.path)
    assert extra == SPA_ROUTES | {ASSET_ROUTE}


def test_web_mode_adds_only_public_get_routes(web_app, web):
    """Login protection of every API route is unchanged, and there is still no new write route."""
    routes = get_routes(web_app)
    assert {(m, p) for m, p in routes if m not in ("GET", "HEAD")} == WRITE_ROUTES
    assert {(m, p) for m, p in routes if p in SPA_ROUTES | {ASSET_ROUTE}} == {
        (m, p) for m in ("GET", "HEAD") for p in SPA_ROUTES | {ASSET_ROUTE}}
    open_api = set()
    for method, path in routes:
        if path in SPA_ROUTES or path == ASSET_ROUTE:
            continue
        r = web.request(method, path.replace("{report_id}", "1"), json={} if method == "POST" else None)
        if r.status_code != 401:
            open_api.add((method, path))
    assert open_api == PUBLIC_ROUTES


def test_web_routes_are_not_in_openapi(web):
    assert login(web).status_code == 204
    paths = web.get("/openapi.json").json()["paths"]
    assert all(p.startswith("/api/") for p in paths)


def test_api_responses_unchanged_in_web_mode(mir_db_path, tmp_path, dist, clock_and_sleeps):
    """Web mode adds pages only: same API status, body and headers as without it."""
    answers = []
    for i, web_dist in enumerate((None, dist)):
        settings = make_settings(mir_db_path, tmp_path, web_dist=web_dist, auth_db_path=tmp_path / f"auth{i}.db")
        app = build_app(settings, *clock_and_sleeps)
        with TestClient(app) as c:
            def snapshot(path):
                r = c.get(path)
                return (r.status_code, r.content if path != "/api/auth/me" else None,
                        r.headers.get("cache-control"), r.headers.get("content-security-policy"))
            out = [snapshot(p) for p in ("/api/health", "/api/auth/me", "/api/reports")]
            assert login(c).status_code == 204
            out += [snapshot(p) for p in ("/api/reports", "/api/reports/999", "/api/activity/runs")]
        answers.append(out)
    assert answers[0] == answers[1]
