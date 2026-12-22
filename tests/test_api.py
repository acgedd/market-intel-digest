"""Tests for the stage 2 backend API (docs/planning/stage2_backend_plan.md, section 7).

Everything runs on temporary SQLite files and test-only settings: no real .env,
mir.db or data/ is read, nothing goes to the internet, nothing costs money.
"""

from __future__ import annotations

import dataclasses
import ipaddress
import sqlite3
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.routing import Mount

from mir import db
from mir.api.app import create_app
from mir.api.auth_store import AuthStoreBusy
from mir.api.cli import fake_activity_command, hash_password_command
from mir.api.config import BACKUPS_DIR, ApiConfigError, ApiSettings, load_api_settings
from mir.api.database import open_report_db
from mir.api.passwords import hash_password, verify_password
from mir.api.security import COOKIE_NAME, rate_limit_key

ALLOWED_NON_API = {"/docs", "/openapi.json"}
PUBLIC_ROUTES = {("GET", "/api/health"), ("POST", "/api/auth/login"), ("POST", "/api/auth/logout")}
WRITE_ROUTES = {("POST", "/api/auth/login"), ("POST", "/api/auth/logout"),
                ("PUT", "/api/reports/{report_id}/decision"), ("PUT", "/api/reports/{report_id}/classification"),
                ("PUT", "/api/reports/{report_id}/english"),
                ("PUT", "/api/reports/{report_id}/newsletter-use"),
                ("PUT", "/api/newsletter/{reader_key}/generate"), ("PUT", "/api/newsletter/{reader_key}"),
                ("PUT", "/api/settings"), ("PUT", "/api/settings/run-now"),
                ("POST", "/api/uploads"), ("POST", "/api/reports/{report_id}/report-pdf")}

TEST_USER = "client"
TEST_PASSWORD = "correct-horse-battery-staple"
TEST_HASH = hash_password(TEST_PASSWORD, n=2 ** 10)     # small n: fast tests
TEST_PEPPER = "test-pepper-" + "x" * 32
HOUR = 3600


class FakeClock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


# ---------- fixtures ----------

@pytest.fixture
def mir_db(tmp_path) -> Path:
    path = tmp_path / "mir-test.db"
    db.init_db(db.get_engine(f"sqlite:///{path.as_posix()}"))
    return path


def make_settings(mir_db: Path, tmp_path: Path, **changes) -> ApiSettings:
    base = ApiSettings(admin_username=TEST_USER, admin_password_hash=TEST_HASH, session_pepper=TEST_PEPPER,
                       cookie_secure=False, db_path=mir_db, auth_db_path=tmp_path / "auth.db")
    return dataclasses.replace(base, **changes)


@pytest.fixture
def settings(mir_db, tmp_path) -> ApiSettings:
    return make_settings(mir_db, tmp_path)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def sleeps() -> list[float]:
    return []


def build_app(settings: ApiSettings, clock: FakeClock, sleeps: list[float]):
    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
    return create_app(settings, clock=clock, sleep=fake_sleep)


@pytest.fixture
def app(settings, clock, sleeps):
    return build_app(settings, clock, sleeps)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def login(client, username: str = TEST_USER, password: str = TEST_PASSWORD, **kwargs):
    return client.post("/api/auth/login", json={"username": username, "password": password}, **kwargs)


@pytest.fixture
def authed(client):
    assert login(client).status_code == 204
    return client


def get_routes(app) -> list[tuple[str, str]]:
    return [(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in r.methods]


def concrete(path: str) -> str:
    return path.replace("{report_id}", "1")


# ---------- A1: skeleton ----------

def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    assert r.headers["cache-control"] == "no-store"


def test_routes_only_api_and_docs(app):
    """26. Only explicit /api/ routes and the login-protected docs. A static-file mount fails this test."""
    for route in app.routes:
        assert not isinstance(route, Mount), f"不能掛載資料夾：{route.path}"
        path = route.path
        assert path.startswith("/api/") or path in ALLOWED_NON_API, f"不允許的路徑：{path}"


def test_no_cors_headers(client):
    """Addition A: no CORS at all, never a wildcard."""
    r = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}
    r = client.options("/api/health", headers={"Origin": "https://evil.example",
                                                "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_db_missing_file_refused(tmp_path):
    with pytest.raises(ApiConfigError, match="找不到資料庫"):
        open_report_db(ApiSettings(db_path=tmp_path / "nope.db"))
    assert not (tmp_path / "nope.db").exists()      # never created


def test_db_backup_snapshot_refused():
    with pytest.raises(ApiConfigError, match="data/backups"):
        open_report_db(ApiSettings(db_path=BACKUPS_DIR / "any-snapshot.db"))   # refused before opening


def test_db_missing_column_refused_and_not_altered(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE reports (id INTEGER PRIMARY KEY, url TEXT)")
    con.execute("CREATE TABLE activity_log (id INTEGER PRIMARY KEY, step TEXT)")
    con.commit()
    con.close()
    with pytest.raises(ApiConfigError, match="缺欄位"):
        open_report_db(ApiSettings(db_path=path))
    con = sqlite3.connect(path)
    cols = [row[1] for row in con.execute("PRAGMA table_info(reports)")]
    con.close()
    assert cols == ["id", "url"]                     # structure unchanged


# ---------- A2: login ----------

def test_every_protected_route_needs_login(app, client):
    """1. (and done criterion 4) Every route except health/login/logout answers 401 without login."""
    checked = 0
    for method, path in get_routes(app):
        if (method, path) in PUBLIC_ROUTES:
            continue
        r = client.request(method, concrete(path))
        assert r.status_code == 401, f"{method} {path} -> {r.status_code}"
        assert r.json() == {"detail": "請先登入", "code": "auth.not_logged_in"}
        checked += 1
    assert checked >= 3            # /api/auth/me, /docs, /openapi.json at least


def test_login_sets_safe_cookie_and_me(client):
    """2."""
    r = login(client)
    assert r.status_code == 204
    cookie = r.headers["set-cookie"].lower()
    assert f"{COOKIE_NAME}=" in cookie
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    assert "; secure" not in cookie                       # COOKIE_SECURE=false here
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == TEST_USER
    assert me.json()["expires_at"].endswith("Z")


def test_cookie_secure_flag_from_settings(mir_db, tmp_path, clock, sleeps):
    """Addition B: COOKIE_SECURE=true marks the cookie Secure."""
    app = build_app(make_settings(mir_db, tmp_path, cookie_secure=True), clock, sleeps)
    with TestClient(app) as c:
        r = login(c)
    assert r.status_code == 204
    assert "; secure" in r.headers["set-cookie"].lower()


@pytest.mark.parametrize("username, password", [
    (TEST_USER, "wrong-password-123"), ("someone", TEST_PASSWORD), ("someone", "wrong-password-123")])
def test_wrong_login_same_message(client, username, password):
    """3."""
    r = login(client, username, password)
    assert r.status_code == 401
    assert r.json() == {"detail": "帳號或密碼錯誤", "code": "auth.bad_credentials"}
    assert COOKIE_NAME not in r.headers.get("set-cookie", "")


def test_lockout_after_five_failures(client, clock):
    """4. Sixth try is refused even with the right password; 15 minutes later login works."""
    for _ in range(5):
        assert login(client, password="wrong-password-123").status_code == 401
    r = login(client)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) == 15 * 60
    clock.advance(15 * 60 + 1)
    assert login(client).status_code == 204


def test_success_resets_failure_count(client):
    for _ in range(4):
        login(client, password="wrong-password-123")
    assert login(client).status_code == 204
    for _ in range(4):
        assert login(client, password="wrong-password-123").status_code == 401
    assert login(client).status_code == 204          # 4 + 4 failures, but a success in between


def test_forged_forwarding_headers_ignored_without_trusted_proxy(client):
    """Addition C: no TRUSTED_PROXIES, so new fake X-Real-IP and X-Forwarded-For on every try change nothing."""
    for i in range(5):
        r = login(client, password="wrong-password-123",
                  headers={"X-Real-IP": f"203.0.113.{i}", "X-Forwarded-For": f"198.51.100.{i}"})
        assert r.status_code == 401
    r = login(client, headers={"X-Real-IP": "203.0.113.77", "X-Forwarded-For": "198.51.100.77"})
    assert r.status_code == 429


def test_real_ip_used_only_from_trusted_proxy(mir_db, tmp_path, clock, sleeps):
    settings = make_settings(mir_db, tmp_path, trusted_proxies=(ipaddress.ip_network("10.0.0.0/8"),))
    app = build_app(settings, clock, sleeps)
    with TestClient(app, client=("10.0.0.5", 5000)) as via_proxy:
        for _ in range(5):
            login(via_proxy, password="wrong-password-123", headers={"X-Real-IP": "203.0.113.7"})
        assert login(via_proxy, headers={"X-Real-IP": "203.0.113.7"}).status_code == 429
        # another real client behind the same proxy is not locked
        assert login(via_proxy, headers={"X-Real-IP": "203.0.113.8"}).status_code == 204
    # a connection that is not from the proxy: its headers are ignored, its own IP counts
    with TestClient(app, client=("198.51.100.9", 5000)) as direct:
        for i in range(5):
            login(direct, password="wrong-password-123",
                  headers={"X-Real-IP": f"203.0.113.{100 + i}", "X-Forwarded-For": f"192.0.2.{i}"})
        assert login(direct, headers={"X-Real-IP": "203.0.113.200"}).status_code == 429


def test_forwarded_for_never_used_even_from_trusted_proxy(mir_db, tmp_path, clock, sleeps):
    """The Agent37 proxy passes a client's own X-Forwarded-For through, so it must not pick the IP."""
    settings = make_settings(mir_db, tmp_path, trusted_proxies=(ipaddress.ip_network("10.0.0.0/8"),))
    app = build_app(settings, clock, sleeps)
    with TestClient(app, client=("10.0.0.5", 5000)) as c:
        for i in range(5):   # same real client, a new fake X-Forwarded-For every time
            login(c, password="wrong-password-123",
                  headers={"X-Real-IP": "203.0.113.7", "X-Forwarded-For": f"192.0.2.{i}"})
        assert login(c, headers={"X-Real-IP": "203.0.113.7", "X-Forwarded-For": "192.0.2.99"}).status_code == 429
        # X-Forwarded-For alone (no X-Real-IP): counted under the proxy, not the header
        assert login(c, headers={"X-Forwarded-For": "192.0.2.50"}).status_code == 204


def _request_from(peer: str, settings, raw_headers: list[tuple[str, str]]):
    """A stand-in request with only what client_ip() reads."""
    from types import SimpleNamespace

    from starlette.datastructures import Headers
    return SimpleNamespace(client=SimpleNamespace(host=peer),
                           app=SimpleNamespace(state=SimpleNamespace(settings=settings)),
                           headers=Headers(raw=[(k.lower().encode(), v.encode()) for k, v in raw_headers]))


@pytest.mark.parametrize("raw_headers", [
    [],                                                       # missing
    [("X-Real-IP", "")],                                      # empty
    [("X-Real-IP", "not-an-ip")],                             # garbage
    [("X-Real-IP", "203.0.113.7, 203.0.113.8")],              # a list is not one IP
    [("X-Real-IP", "203.0.113.7:4444")],                      # with a port
    [("X-Real-IP", "fe80::1%eth0")],                          # IPv6 zone id
    [("X-Real-IP", "203.0.113.7"), ("X-Real-IP", "203.0.113.8")],   # sent twice
    [("X-Forwarded-For", "203.0.113.7")],                     # only the header that is never read
], ids=["missing", "empty", "garbage", "list", "port", "zone-id", "twice", "forwarded-for-only"])
def test_bad_real_ip_falls_back_to_the_proxy(mir_db, tmp_path, raw_headers):
    from mir.api.security import client_ip
    settings = make_settings(mir_db, tmp_path, trusted_proxies=(ipaddress.ip_network("10.0.0.0/8"),))
    assert client_ip(_request_from("10.0.0.5", settings, raw_headers)) == "10.0.0.5"


def test_real_ip_accepted_only_inside_trusted_network(mir_db, tmp_path):
    from mir.api.security import client_ip
    settings = make_settings(mir_db, tmp_path, trusted_proxies=(ipaddress.ip_network("10.90.0.1/32"),))
    assert client_ip(_request_from("10.90.0.1", settings, [("X-Real-IP", " 203.0.113.7 ")])) == "203.0.113.7"
    assert client_ip(_request_from("10.90.0.1", settings, [("X-Real-IP", "2001:DB8::1")])) == "2001:db8::1"
    assert client_ip(_request_from("10.90.0.2", settings, [("X-Real-IP", "203.0.113.7")])) == "10.90.0.2"
    no_proxies = make_settings(mir_db, tmp_path)
    assert client_ip(_request_from("10.90.0.1", no_proxies, [("X-Real-IP", "203.0.113.7")])) == "10.90.0.1"


def test_debug_login_ip_log(mir_db, tmp_path, clock, sleeps, capsys):
    """MIR_DEBUG_LOGIN_IP: a failed login prints the IP it is counted under; never the name or password."""
    nets = (ipaddress.ip_network("10.0.0.0/8"),)
    quiet = build_app(make_settings(mir_db, tmp_path, trusted_proxies=nets), clock, sleeps)
    with TestClient(quiet, client=("10.0.0.5", 5000)) as c:
        login(c, password="wrong-password-123", headers={"X-Real-IP": "203.0.113.7"})
    assert "MIR_DEBUG_LOGIN_IP" not in capsys.readouterr().err

    loud = build_app(make_settings(mir_db, tmp_path, trusted_proxies=nets, debug_login_ip=True), clock, sleeps)
    with TestClient(loud, client=("10.0.0.5", 5000)) as c:
        assert login(c, password="wrong-password-123",
                     headers={"X-Real-IP": "203.0.113.9", "X-Forwarded-For": "192.0.2.1"}).status_code == 401
        err = capsys.readouterr().err
        assert "計數用的 IP=203.0.113.9" in err and "計數鍵=203.0.113.9" in err and "連線來源=10.0.0.5" in err
        assert "'192.0.2.1'" in err                                  # shown, but not used
        assert TEST_USER not in err and "wrong-password-123" not in err and TEST_PASSWORD not in err
        assert login(c, headers={"X-Real-IP": "203.0.113.9"}).status_code == 204
        assert "MIR_DEBUG_LOGIN_IP" not in capsys.readouterr().err  # success: nothing printed


def test_parallel_wrong_logins_cannot_pass_the_limit(client):
    """Security review: 12 wrong logins at the same moment from one IP; at most 5 are checked."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=12) as pool:
        codes = list(pool.map(lambda _i: login(client, password="wrong-password-123").status_code, range(12)))
    assert codes.count(401) == 5
    assert codes.count(429) == 7


def test_rate_limit_key_groups_ipv6_by_64():
    assert rate_limit_key("203.0.113.5") == "203.0.113.5"
    assert rate_limit_key("2001:db8:0:0:aaaa::1") == "2001:db8::/64"
    assert rate_limit_key("2001:db8::ffff:1") == "2001:db8::/64"
    assert rate_limit_key("::ffff:203.0.113.5") == "203.0.113.5"
    assert rate_limit_key("testclient") == "testclient"


def test_ipv6_address_rotation_still_locked(mir_db, tmp_path, clock, sleeps):
    """Security review: new IPv6 addresses inside one /64 do not reset the count."""
    settings = make_settings(mir_db, tmp_path, trusted_proxies=(ipaddress.ip_network("10.0.0.0/8"),))
    app = build_app(settings, clock, sleeps)
    with TestClient(app, client=("10.0.0.5", 5000)) as c:
        for i in range(5):
            login(c, password="wrong-password-123", headers={"X-Real-IP": f"2001:db8::{i + 1:x}"})
        assert login(c, headers={"X-Real-IP": "2001:db8::abcd"}).status_code == 429
        assert login(c, headers={"X-Real-IP": "2001:db8:1::1"}).status_code == 204   # another /64


def test_global_failures_only_slow_down(mir_db, tmp_path, clock, sleeps):
    """4. (decision 2) 50 failures from all IPs in an hour: every login waits 2 s more, nobody is locked."""
    settings = make_settings(mir_db, tmp_path, trusted_proxies=(ipaddress.ip_network("10.0.0.0/8"),))
    app = build_app(settings, clock, sleeps)
    with TestClient(app, client=("10.0.0.5", 5000)) as c:
        for i in range(50):
            login(c, password="wrong-password-123", headers={"X-Real-IP": f"203.0.{i // 4}.{i % 4 + 1}"})
        assert sleeps == []
        assert login(c, headers={"X-Real-IP": "198.51.100.1"}).status_code == 204
        assert sleeps == [2.0]


def test_logout_kills_old_cookie(client):
    """5."""
    assert login(client).status_code == 204
    token = client.cookies.get(COOKIE_NAME)
    r = client.post("/api/auth/logout", json={})
    assert r.status_code == 204
    client.cookies.set(COOKIE_NAME, token)
    assert client.get("/api/auth/me").status_code == 401


def test_logout_without_login_is_fine(client):
    assert client.post("/api/auth/logout", json={}).status_code == 204


def test_session_idle_timeout(client, clock):
    """6. Idle 12 hours: logged out."""
    assert login(client).status_code == 204
    clock.advance(12 * HOUR + 1)
    assert client.get("/api/auth/me").status_code == 401


def test_session_max_age_even_when_active(client, clock):
    """6. Used every 11 hours, still logged out after 7 days."""
    assert login(client).status_code == 204
    for _ in range(15):                              # 165 hours < 168
        clock.advance(11 * HOUR)
        assert client.get("/api/auth/me").status_code == 200
    clock.advance(3 * HOUR + 1)                      # past 7 days since login
    assert client.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("value", ["forged-token", "", "x" * 500])
def test_forged_or_empty_cookie(client, value):
    """7."""
    client.cookies.set(COOKIE_NAME, value)
    assert client.get("/api/auth/me").status_code == 401


LOGIN_ENV = {"MIR_ADMIN_USERNAME": TEST_USER, "MIR_ADMIN_PASSWORD_HASH": TEST_HASH,
             "MIR_SESSION_PEPPER": TEST_PEPPER}


@pytest.mark.parametrize("missing", ["MIR_ADMIN_USERNAME", "MIR_ADMIN_PASSWORD_HASH", "MIR_SESSION_PEPPER"])
def test_refuses_to_start_without_login_settings(missing):
    """8."""
    env = {k: v for k, v in LOGIN_ENV.items() if k != missing}
    with pytest.raises(ApiConfigError, match=missing):
        load_api_settings(env)


@pytest.mark.parametrize("env_change, word", [
    ({"MIR_ADMIN_PASSWORD_HASH": "plain-text-password"}, "格式不對"),
    ({"MIR_ADMIN_PASSWORD_HASH": "scrypt$3$8$1$AAAAAAAAAAA=$AAAA"}, "格式不對"),
    ({"MIR_SESSION_PEPPER": "short"}, "太短"),
    ({"COOKIE_SECURE": "maybe"}, "COOKIE_SECURE"),
    ({"DOCS_ENABLED": "sometimes"}, "DOCS_ENABLED"),
    ({"TRUSTED_PROXIES": "not-an-ip"}, "TRUSTED_PROXIES"),
    ({"MIR_DEBUG_LOGIN_IP": "verbose"}, "MIR_DEBUG_LOGIN_IP")])
def test_refuses_bad_settings(env_change, word):
    """8."""
    with pytest.raises(ApiConfigError, match=word):
        load_api_settings({**LOGIN_ENV, **env_change})


def test_settings_defaults_are_safe():
    s = load_api_settings(dict(LOGIN_ENV))
    assert s.cookie_secure is True and s.docs_enabled is True and s.trusted_proxies == ()
    assert s.debug_login_ip is False
    assert load_api_settings({**LOGIN_ENV, "MIR_DEBUG_LOGIN_IP": "true"}).debug_login_ip is True
    assert s.session_idle_seconds == 12 * HOUR and s.session_max_seconds == 7 * 24 * HOUR
    s = load_api_settings({**LOGIN_ENV, "COOKIE_SECURE": "false", "DOCS_ENABLED": "false",
                           "TRUSTED_PROXIES": "127.0.0.1, 10.0.0.0/8"})
    assert s.cookie_secure is False and s.docs_enabled is False and len(s.trusted_proxies) == 2


def test_create_app_refuses_without_account(mir_db, tmp_path):
    """8. Even when settings are built in code, no account means no app."""
    with pytest.raises(ApiConfigError, match="MIR_ADMIN_PASSWORD_HASH"):
        create_app(make_settings(mir_db, tmp_path, admin_password_hash=""))


def test_hash_password_command(mir_db, tmp_path, clock, sleeps):
    """9. The printed hash logs in; the output never contains the password."""
    secret = "my-very-secret-pass-42"
    lines: list[str] = []
    code = hash_password_command(ask=lambda _p: "boss", ask_secret=lambda _p: secret, out=lines.append)
    assert code == 0
    assert secret not in "\n".join(lines)
    values = dict(line.split("=", 1) for line in lines if line.startswith("MIR_") and "=" in line)
    values = {k: v.strip("'") for k, v in values.items()}
    assert verify_password(secret, values["MIR_ADMIN_PASSWORD_HASH"])
    settings = make_settings(mir_db, tmp_path, admin_username=values["MIR_ADMIN_USERNAME"],
                             admin_password_hash=values["MIR_ADMIN_PASSWORD_HASH"],
                             session_pepper=values["MIR_SESSION_PEPPER"])
    with TestClient(build_app(settings, clock, sleeps)) as c:
        assert login(c, "boss", secret).status_code == 204


def test_hash_password_lines_read_by_dotenv(tmp_path):
    """The printed lines survive python-dotenv unchanged (the hash has $ signs)."""
    from dotenv import dotenv_values
    lines: list[str] = []
    hash_password_command(ask=lambda _p: "boss", ask_secret=lambda _p: "another-secret-pass-1",
                          out=lines.append)
    env_file = tmp_path / ".env"
    env_file.write_text("\n".join(line for line in lines if line.startswith("MIR_")) + "\n", encoding="utf-8")
    values = dotenv_values(env_file)
    assert verify_password("another-secret-pass-1", values["MIR_ADMIN_PASSWORD_HASH"])
    assert load_api_settings(values).admin_username == "boss"


@pytest.mark.parametrize("answers, word", [(["short", "short"], "太短"),
                                           (["long-enough-pass-1", "long-enough-pass-2"], "不一樣")])
def test_hash_password_command_rejects(answers, word):
    lines: list[str] = []
    it = iter(answers)
    code = hash_password_command(ask=lambda _p: "boss", ask_secret=lambda _p: next(it), out=lines.append)
    assert code == 2 and word in "\n".join(lines)
    assert not any(line.startswith("MIR_") for line in lines)


def test_auth_events_recorded_without_password(app, client, clock, settings):
    """10. login ok / fail / locked / logout are in auth_events (and activity_log); no password anywhere."""
    for _ in range(5):
        login(client, password="wrong-password-123")
    login(client)                                             # refused while locked
    clock.advance(15 * 60 + 1)
    assert login(client).status_code == 204
    client.post("/api/auth/logout", json={})
    events = [e for e, _ip, _reason in app.state.auth.events()]
    assert events.count("login_fail") == 5
    assert "locked" in events and "login_ok" in events and "logout" in events
    raw = Path(settings.auth_db_path).read_bytes()
    assert TEST_PASSWORD.encode() not in raw and b"wrong-password-123" not in raw
    rows = db.recent_activity(100, engine=app.state.engine)
    auth_reasons = {r.reason.split(" |")[0] for r in rows if r.step == "auth"}
    assert auth_reasons >= {"login_fail", "locked", "login_ok", "logout"}
    assert not any("wrong-password" in (r.reason or "") or TEST_PASSWORD in (r.reason or "") for r in rows)


def test_login_needs_json(client):
    r = client.post("/api/auth/login", data={"username": TEST_USER, "password": TEST_PASSWORD})
    assert r.status_code == 415
    r = client.post("/api/auth/logout", content=b"", headers={"Content-Type": "text/plain"})
    assert r.status_code == 415


# ---------- login and logout: the Origin check (user decision 2026-11-28) ----------

BAD_ORIGIN_BODY = {"detail": "請求來源不符，已拒絕", "code": "request.bad_origin"}
FOREIGN = {"Origin": "https://evil.example"}
PROXY_NET = (ipaddress.ip_network("10.0.0.0/8"),)
FROM_PROXY = ("10.0.0.5", 5000)


def auth_rows(settings) -> tuple[list, list]:
    """(login_attempts, auth_events) rows of auth.db."""
    con = sqlite3.connect(settings.auth_db_path)
    try:
        return (con.execute("SELECT ip, success FROM login_attempts ORDER BY id").fetchall(),
                con.execute("SELECT event FROM auth_events ORDER BY id").fetchall())
    finally:
        con.close()


@pytest.mark.parametrize("headers", [
    {},                                                   # no Origin (not a browser): as before
    {"Origin": "http://testserver"},
    {"Origin": "https://testserver"},                     # a proxy may end https
    {"Origin": "http://testserver:80"},
    {"Referer": "https://evil.example/page"},             # no Origin: login does not look at Referer
])
def test_login_and_logout_pass_with_same_or_no_origin(client, headers):
    assert login(client, headers=headers).status_code == 204       # no X-MIR-Request needed
    assert client.post("/api/auth/logout", json={}, headers=headers).status_code == 204
    assert client.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("origin", ["https://evil.example", "http://other.testserver", "http://testserver:9999",
                                    "http://testserver@evil.example", "ftp://testserver", "null", "",
                                    "http://[broken"])
def test_login_foreign_origin_rejected_before_the_password(client, settings, capsys, monkeypatch, origin):
    from mir.api import routes_auth
    checked = []
    monkeypatch.setattr(routes_auth, "verify_password", lambda *a: checked.append(a) or True)
    r = login(client, headers={"Origin": origin})                  # the right name and password
    assert (r.status_code, r.json()) == (403, BAD_ORIGIN_BODY)
    assert "set-cookie" not in r.headers
    assert checked == [] and auth_rows(settings) == ([], [])
    assert "/api/auth/login" in capsys.readouterr().err            # never silent


def test_rejected_origins_never_count_as_failed_logins(client, app, settings, sleeps):
    for _ in range(6):                                             # one more than the per-IP limit
        assert login(client, password="wrong-password-123", headers=FOREIGN).status_code == 403
    assert auth_rows(settings) == ([], [])
    assert login(client).status_code == 204                        # not locked
    for _ in range(60):                                            # more than the global limit of 50
        assert login(client, password="wrong-password-123", headers=FOREIGN).status_code == 403
    assert app.state.auth.global_failures() == 0
    assert login(client).status_code == 204
    assert sleeps == []                                            # no global slow-down
    attempts, events = auth_rows(settings)
    assert [ok for _ip, ok in attempts] == [1, 1]
    assert events == [("login_ok",), ("login_ok",)]


def test_foreign_origin_is_403_even_while_locked(client, settings):
    for _ in range(5):
        login(client, password="wrong-password-123")
    before = auth_rows(settings)
    assert login(client, headers=FOREIGN).status_code == 403       # not 429
    assert auth_rows(settings) == before                           # and no "locked" row


@pytest.mark.parametrize("url", ["/api/auth/login", "/api/auth/logout"])
@pytest.mark.parametrize("kwargs, content_type", [
    ({"content": b"username=a"}, "text/plain"),
    ({"data": {"username": "a"}}, None),
    ({"json": {"unexpected": 1}}, None),
])
def test_origin_is_checked_before_content_type_and_body(client, url, kwargs, content_type):
    headers = FOREIGN | ({"Content-Type": content_type} if content_type else {})
    r = client.post(url, headers=headers, **kwargs)
    assert (r.status_code, r.json()) == (403, BAD_ORIGIN_BODY)


def test_logout_foreign_origin_keeps_the_session(client, settings):
    assert login(client).status_code == 204
    before = auth_rows(settings)
    r = client.post("/api/auth/logout", json={}, headers=FOREIGN)
    assert (r.status_code, r.json()) == (403, BAD_ORIGIN_BODY)
    assert "set-cookie" not in r.headers                           # the cookie is not cleared
    assert client.get("/api/auth/me").status_code == 200
    assert auth_rows(settings) == before


def test_login_allowed_origins_fallback(mir_db, tmp_path, clock, sleeps):
    app = build_app(make_settings(mir_db, tmp_path, allowed_origins=("https://mir.example.com",)), clock, sleeps)
    allowed = {"Origin": "https://mir.example.com"}
    with TestClient(app) as c:
        assert login(c, headers=allowed).status_code == 204
        assert c.post("/api/auth/logout", json={}, headers=allowed).status_code == 204
        for origin in ("http://mir.example.com", "https://other.example.com"):   # the list includes the scheme
            assert login(c, headers={"Origin": origin}).status_code == 403


def proxy_client(mir_db, tmp_path, clock, sleeps, networks=PROXY_NET, peer=FROM_PROXY) -> TestClient:
    return TestClient(build_app(make_settings(mir_db, tmp_path, trusted_proxies=networks), clock, sleeps), client=peer)


@pytest.mark.parametrize("networks, peer", [((), FROM_PROXY), (PROXY_NET, FROM_PROXY),
                                            (PROXY_NET, ("198.51.100.9", 5000))],
                         ids=["no-trusted-proxies", "trusted-proxy", "other-peer"])
@pytest.mark.parametrize("forwarded_host", ["evil.example", "mir.example.com", "evil.example, mir.example.com",
                                            "testserver", ""])
def test_forwarded_host_is_never_read(mir_db, tmp_path, clock, sleeps, networks, peer, forwarded_host):
    """Only Host (and MIR_ALLOWED_ORIGINS) decides; a client's X-Forwarded-Host changes nothing,
    also when the connection comes from a trusted proxy (the Agent37 proxy does not set it)."""
    with proxy_client(mir_db, tmp_path, clock, sleeps, networks, peer) as c:
        for origin in ("https://evil.example", "https://mir.example.com"):
            headers = {"Origin": origin, "X-Forwarded-Host": forwarded_host}
            assert login(c, headers=headers).status_code == 403
            assert c.post("/api/auth/logout", json={}, headers=headers).status_code == 403
        same_host = {"Origin": "http://testserver", "X-Forwarded-Host": forwarded_host}
        assert login(c, headers=same_host).status_code == 204
        assert c.post("/api/auth/logout", json={}, headers=same_host).status_code == 204


def test_forwarded_host_on_two_header_lines_is_ignored(mir_db, tmp_path, clock, sleeps):
    lines = [("X-Forwarded-Host", "evil.example"), ("X-Forwarded-Host", "mir.example.com")]
    with proxy_client(mir_db, tmp_path, clock, sleeps) as c:
        assert login(c, headers=[("Origin", "https://evil.example"), *lines]).status_code == 403
        assert login(c, headers=[("Origin", "https://mir.example.com"), *lines]).status_code == 403
        assert login(c, headers=[("Origin", "http://testserver"), *lines]).status_code == 204


def test_rewritten_host_needs_allowed_origins(mir_db, tmp_path, clock, sleeps):
    """Agent37: the proxy rewrites Host to an internal address and sends no X-Forwarded-Host.
    Only MIR_ALLOWED_ORIGINS lets the public address in; a forged X-Forwarded-Host never does."""
    settings = make_settings(mir_db, tmp_path, trusted_proxies=PROXY_NET, allowed_origins=("https://mir.example.com",))
    with TestClient(build_app(settings, clock, sleeps), client=FROM_PROXY) as c:
        internal = {"Host": "10.90.0.101:8000"}
        assert login(c, headers={**internal, "Origin": "https://mir.example.com"}).status_code == 204
        forged = {**internal, "Origin": "https://evil.example", "X-Forwarded-Host": "evil.example"}
        assert login(c, headers=forged).status_code == 403


def test_docs_need_login(client):
    """5. (section 4) and decision 3."""
    assert client.get("/docs").status_code == 401
    assert client.get("/openapi.json").status_code == 401
    assert login(client).status_code == 204
    r = client.get("/docs")
    assert r.status_code == 200 and "swagger" in r.text.lower()
    spec = client.get("/openapi.json").json()
    assert "/api/auth/login" in spec["paths"]


def test_docs_can_be_switched_off(mir_db, tmp_path, clock, sleeps):
    app = build_app(make_settings(mir_db, tmp_path, docs_enabled=False), clock, sleeps)
    with TestClient(app) as c:
        assert login(c).status_code == 204
        assert c.get("/docs").status_code == 404
        assert c.get("/openapi.json").status_code == 404


def test_only_known_routes_write(app):
    """27. Login, logout, the s21 curation writes, the English summary, the s22 newsletter, the s23 settings, the s20
    upload and the PDF upload to an existing report (full report C); any other write route fails here."""
    writes = {(m, p) for m, p in get_routes(app) if m not in ("GET", "HEAD")}
    assert writes == WRITE_ROUTES


def test_auth_db_busy_gives_503(app, client, monkeypatch):
    assert login(client).status_code == 204

    def busy(*_a, **_k):
        raise AuthStoreBusy("auth.db 忙碌：database is locked")
    monkeypatch.setattr(app.state.auth, "get_session", busy)
    r = client.get("/api/auth/me")
    assert r.status_code == 503
    assert r.json() == {"detail": "系統忙碌，請稍後再試", "code": "server.busy"}
    assert any(row.step == "api_error" for row in db.recent_activity(20, engine=app.state.engine))


# ---------- A3: reports ----------

FULLTEXT_MARKER = "ZZ-FULLTEXT-ONLY-MARKER"
SNIPPET_LABEL = "【僅依搜尋摘要】"


def _json(value) -> str:
    import json
    return json.dumps(value, ensure_ascii=False)


def add_report(engine, rid: int, **fields) -> None:
    from datetime import datetime as dt
    from sqlalchemy.orm import Session
    base = dict(id=rid, url=f"https://example.com/r{rid}", title=f"Report {rid}", status="new",
                created_at=dt(2026, 11, rid, 10, 0))
    base.update(fields)
    with Session(engine) as s, s.begin():
        s.add(db.Report(**base))


def summarized(**fields) -> dict:
    return dict(status="summarized", summary=f"摘要 {fields.pop('n', '')}", summary_basis="full_text", **fields)


@pytest.fixture
def reports(app):
    """Ten reports. Hidden by default: 4 (near duplicate), 5 (excluded), 6 (內容不足)."""
    from datetime import date as d, datetime as dt
    e = app.state.engine
    full_text = ("The industrial Ethernet market reached USD 12.5 billion in 2025. "
                 f"{FULLTEXT_MARKER} this sentence has no data at all. "
                 "Shipments grew 8% year over year, driven by 3 regions."
                 + "\nBackground without any figures." * 20)        # long enough for the evidence limit
    add_report(e, 1, keyword_id="MT-08", topic_ids="MT-08", source_domain="marketsandmarkets.com",
               relevance_level="高", primary_reader="主管", category="Market Trend",
               published_at=d(2026, 3, 1), extracted_text=full_text,
               **summarized(n=1, key_points=_json(["市場 2025 年 USD 12.5 billion", "出貨成長 8%"]),
                            cited_numbers=_json([{"number": "12.5", "quote": "The industrial Ethernet market "
                                                  "reached USD 12.5 billion in 2025."}]),
                            key_numbers=_json([{"type": "市場規模", "value": "USD 12.5 billion",
                                                "quote": "The industrial Ethernet market reached USD 12.5 "
                                                         "billion in 2025."}]),
                            readers=_json([{"reader": r, "score": sc, "reason": f"{r} 理由"} for r, sc in
                                           [("業務", 1), ("研發", 2), ("PM", 2), ("主管", 3)]]),
                            summary_check="ok"))
    add_report(e, 2, keyword_id="CP-02", topic_ids="CP-02, MT-08", source_domain="news.belden.com",
               relevance_level="中", primary_reader="PM", category="Competitors",
               published_at=d(2026, 3, 15), **summarized(n=2))
    add_report(e, 3, keyword_id="TE-01", topic_ids="TE-01", source_domain="ieee.org", relevance_level="低",
               category="Technology", published_at=d(2025, 12, 31), status="filtered_out")
    add_report(e, 4, keyword_id="MT-08", topic_ids="MT-08", source_domain="giiresearch.com",
               relevance_level="高", duplicate_of=1, published_at=d(2026, 3, 2), **summarized(n=4))
    add_report(e, 5, keyword_id="MT-01", topic_ids="MT-01", source_domain="reddit.com", status="excluded")
    add_report(e, 6, keyword_id="MT-01", topic_ids="MT-01", source_domain="dataintelo.com",
               relevance_level="中", content_insufficient=True, snippet="Market grows 9% by 2030.",
               **{**summarized(n=6), "summary": SNIPPET_LABEL + "市場到 2030 年成長 9%。",
                  "summary_basis": "snippet_only", "filter_basis": "snippet_only"})
    add_report(e, 7, keyword_id="EV-01", topic_ids="EV-01", source_domain="hannovermesse.de",
               relevance_level="中", primary_reader="研發", category="Exhibition",
               **summarized(n=7, summary_check="needs_review"))
    add_report(e, 8, keyword_id="TE-02", topic_ids="TE-02,TE-01", source_domain="sub.ieee.org",
               relevance_level="無關", published_at=d(2026, 1, 10), status="filtered_out")
    add_report(e, 9, keyword_id="CP-01", topic_ids="CP-01", source_domain="cisco.com", relevance_level="高",
               primary_reader="主管", category="Competitors", published_at=d(2026, 2, 28), summary_pending=True)
    add_report(e, 10, keyword_id="MT-06", topic_ids="MT-06", source_domain="www.marketsandmarkets.com",
               relevance_level="中", primary_reader="PM", category="Market Trend",
               published_at=d(2026, 3, 31), created_at=dt(2026, 11, 10, 23, 30), **summarized(n=10))


def ids(client, query: str = "") -> list[int]:
    r = client.get("/api/reports" + query)
    assert r.status_code == 200, r.text
    return [x["id"] for x in r.json()["items"]]


@pytest.mark.parametrize("query, expected", [
    ("", [10, 9, 8, 7, 3, 2, 1]),
    ("?include_hidden=true", [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]),
    ("?topic=MT-08", [2, 1]),
    ("?topic=MT-08&include_hidden=true", [4, 2, 1]),
    ("?topic=TE-01", [8, 3]),
    ("?source=ieee.org", [8, 3]),
    ("?source=www.ieee.org", [8, 3]),
    ("?source=eee.org", []),
    ("?source=marketsandmarkets.com", [10, 1]),
    ("?relevance=高&relevance=中", [10, 9, 7, 2, 1]),
    ("?relevance=高&relevance=中&category=Competitors", [9, 2]),
    ("?primary_reader=PM", [10, 2]),
    ("?category=Exhibition", [7]),
    ("?date_from=2026-03-01&date_to=2026-03-31", [10, 2, 1]),
    ("?date_field=found&date_from=2026-11-11&date_to=2026-11-11", [10]),   # 11-10 23:30 UTC = Taipei 11-11 07:30
    ("?date_field=found&date_to=2026-11-02", [2, 1]),
    ("?summarized=true", [10, 7, 2, 1]),
    ("?summarized=false", [9, 8, 3]),
    ("?summarized=true&relevance=中&primary_reader=PM", [10, 2]),
])
def test_report_filters(authed, reports, query, expected):
    """11-14. Each filter and combinations return exactly the expected ids, newest found first."""
    assert ids(authed, query) == expected


@pytest.mark.parametrize("path", ["/api/reports", "/api/curation/reports"])
def test_found_date_filter_uses_taipei_days(authed, app, path):
    """The dashboard shows dates in Taipei time (UTC+8), so 找到日期 days start at 16:00 UTC the day before.
    A report found Monday 03:00 Taipei (Sunday 19:00 UTC, when the weekly schedule runs) belongs to Monday."""
    from datetime import datetime as dt
    e = app.state.engine
    add_report(e, 1, relevance_level="高", created_at=dt(2026, 12, 6, 19, 0))     # Taipei Monday 12-07 03:00
    add_report(e, 2, relevance_level="高", created_at=dt(2026, 12, 6, 15, 59))    # Taipei Sunday 12-06 23:59
    add_report(e, 3, relevance_level="高", created_at=dt(2026, 12, 6, 16, 0))     # Taipei Monday 12-07 00:00

    def found(query: str) -> list[int]:
        r = authed.get(f"{path}?date_field=found&{query}")
        assert r.status_code == 200, r.text
        return sorted(x["id"] for x in r.json()["items"])

    assert found("date_from=2026-12-07") == [1, 3]                  # from Monday: the 03:00 report is in
    assert found("date_to=2026-12-06") == [2]                       # up to Sunday: it is not
    assert found("date_from=2026-12-06&date_to=2026-12-06") == [2]
    assert found("date_from=2026-12-07&date_to=2026-12-07") == [1, 3]
    assert found("date_from=2026-12-06&date_to=2026-12-07") == [1, 2, 3]
    # the published-date filter is not touched
    assert authed.get(f"{path}?date_from=2026-12-07").json()["total"] == 0


@pytest.mark.parametrize("path", ["/api/reports", "/api/curation/reports"])
@pytest.mark.parametrize("field", ["published", "found"])
@pytest.mark.parametrize("param, value", [
    ("date_from", "0001-01-01"), ("date_from", "1969-12-31"), ("date_to", "0001-01-01"),
    ("date_to", "9999-12-31"), ("date_from", "9999-12-31"), ("date_to", "9999-01-01"),
])
def test_date_filter_out_of_range_is_422(authed, path, field, param, value):
    """A year before 1970 or after 9998 is a plain 422 (it used to be a 500 in the Taipei-day conversion)."""
    r = authed.get(f"{path}?date_field={field}&{param}={value}")
    assert r.status_code == 422, r.text
    assert isinstance(r.json()["detail"], str) and param in r.json()["detail"] and "參數錯誤" in r.json()["detail"]


@pytest.mark.parametrize("path", ["/api/reports", "/api/curation/reports"])
@pytest.mark.parametrize("field", ["published", "found"])
def test_date_filter_range_ends_are_accepted(authed, path, field):
    """1970-01-01 and 9998-12-31 are the inside ends of the allowed years."""
    r = authed.get(f"{path}?date_field={field}&date_from=1970-01-01&date_to=9998-12-31")
    assert r.status_code == 200, r.text


def test_report_paging(authed, reports):
    """15."""
    pages = [authed.get(f"/api/reports?page_size=3&page={p}").json() for p in (1, 2, 3)]
    assert [x["id"] for p in pages for x in p["items"]] == [10, 9, 8, 7, 3, 2, 1]
    assert all(p["total"] == 7 and p["page_size"] == 3 for p in pages)
    assert authed.get("/api/reports?page_size=101").status_code == 422
    assert authed.get("/api/reports?page=0").status_code == 422


@pytest.mark.parametrize("query, word", [
    ("?relevance=很高", "relevance"), ("?date_from=2026/01/01", "date_from"),
    ("?date_from=2026-02-30", "date_from"), ("?date_from=2026-03-02&date_to=2026-03-01", "date_from"),
    ("?category=Other", "category"), ("?date_field=updated", "date_field"),
    ("?primary_reader=老闆", "primary_reader"), ("?topic=MT_08%25", "topic"), ("?source=a%25b.com", "source")])
def test_report_bad_params(authed, reports, query, word):
    """16. 422 with a plain message naming the parameter."""
    r = authed.get("/api/reports" + query)
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str) and word in r.json()["detail"]


def test_report_list_item_fields(authed, reports):
    items = {x["id"]: x for x in authed.get("/api/reports?include_hidden=true").json()["items"]}
    one = items[1]
    assert one["found_at"] == "2026-11-01T10:00:00Z" and one["published_at"] == "2026-03-01"
    assert one["topic_ids"] == ["MT-08"] and one["newsletter_eligible"] is True
    assert items[2]["topic_ids"] == ["CP-02", "MT-08"]
    assert items[6]["snippet_only"] is True and items[6]["content_insufficient"] is True
    assert items[6]["newsletter_eligible"] is False and items[4]["duplicate_of"] == 1
    assert items[7]["needs_review"] is True and items[9]["summary_pending"] is True
    assert "extracted_text" not in one and "summary" not in one


def test_report_detail(authed, reports):
    """17, 29. All fields, number evidence, never the full text."""
    r = authed.get("/api/reports/1")
    assert r.status_code == 200
    body = r.json()
    for key in ("summary", "key_points", "key_numbers", "cited_numbers", "readers", "relevance_reason",
                "filter_basis", "report_type", "primary_reader", "reader_reason_flag", "summary_check",
                "summary_check_note", "category_note", "duplicate_of", "duplicate_reason", "extract_status",
                "extract_error", "final_url", "summarized_at", "summary_prompt_version",
                "filter_prompt_version", "number_evidence", "warnings"):
        assert key in body, key
    assert "extracted_text" not in body and FULLTEXT_MARKER not in r.text
    assert body["key_numbers"][0]["quote"].startswith("The industrial Ethernet market")
    assert {x["reader"]: x["score"] for x in body["readers"]} == {"業務": 1, "研發": 2, "PM": 2, "主管": 3}
    evidence = {e["number"]: e for e in body["number_evidence"]}
    assert evidence["12.5"]["cited_by_ai"] is True and evidence["12.5"]["found"] is True
    assert evidence["12.5"]["source_sentence"] == ("The industrial Ethernet market reached USD 12.5 billion "
                                                   "in 2025.")
    # 8% is in a key point but the AI did not cite it: the code finds the source sentence itself
    uncited = [e for e in body["number_evidence"] if not e["cited_by_ai"]]
    eight = next(e for e in uncited if "8" in e["number"])
    assert eight["found"] is True and eight["source_sentence"].startswith("Shipments grew 8%")
    assert any(p["field"].startswith("重點") for p in eight["places"])


def test_report_detail_snippet_only_and_404(authed, reports):
    body = authed.get("/api/reports/6").json()
    assert body["snippet_only"] is True and body["summary"].startswith(SNIPPET_LABEL)
    nine = next(e for e in body["number_evidence"] if "9" in e["number"])
    assert nine["source_sentence"] == "Market grows 9% by 2030."
    assert authed.get("/api/reports/999").status_code == 404
    assert authed.get("/api/reports/abc").status_code == 422


PADDING = "\n" + "Background without any figures.\n" * 250     # makes the 30% limit on evidence irrelevant


def long_sentence_report(app, sentence: str, number: str) -> None:
    add_report(app.state.engine, 1, extracted_text=sentence + PADDING,
               **summarized(n=1, cited_numbers=_json([{"number": number, "quote": sentence}])))


def test_report_detail_cuts_long_sentences_like_the_export(authed, app):
    """Same function as the zip export: no partial number, "…" only where text was cut,
    and the stored text is not changed."""
    from sqlalchemy.orm import Session
    from mir import export
    # a plain 600-character window around 77777 would start inside the first amount
    sentence = "前" * 400 + "1,500億美元" + "中" * 292 + "77777" + "後" * 600
    long_sentence_report(app, sentence, "77777")
    [evidence] = [e for e in authed.get("/api/reports/1").json()["number_evidence"] if e["cited_by_ai"]]
    shown = evidence["source_sentence"]
    assert shown == export.clip_quote(sentence, "77777")
    assert "77777" in shown and set(shown.strip("…")) <= set("前中後7")
    assert evidence["ai_quote"] == shown                       # the AI's quote is cut the same way
    with Session(app.state.engine) as s:
        assert s.get(db.Report, 1).extracted_text == sentence + PADDING


# --- the evidence must not hand out the full text ---

OMITTED = "對照省略：請看原文連結"


def article_report(app, article: str, summary: str, **fields) -> None:
    add_report(app.state.engine, 1, extracted_text=article, status="summarized", summary=summary,
               summary_basis="full_text", **fields)


def evidence_of(client) -> dict:
    body = client.get("/api/reports/1").json()
    return {e["number"]: e for e in body["number_evidence"]}


def returned_chars(evidence: dict) -> int:
    return sum(len(s) for s in {e["source_sentence"] for e in evidence.values() if e["source_sentence"]})


def chinese_sentence(text: str, length: int, ender: str = "。") -> str:
    """A sentence of exactly this many characters, without any space."""
    return text + "述" * (length - len(text) - len(ender)) + ender


@pytest.mark.parametrize("ender", ["。", "！", "？", "；"])
def test_chinese_article_without_spaces_is_split_into_sentences(authed, app, ender):
    wanted = chinese_sentence("公司營收達1,250億元", 58, ender)
    article = (chinese_sentence("本文介紹工業網路市場", 58, ender) + wanted
               + chinese_sentence("廠商持續投入研發", 58, ender) + chinese_sentence("以下為結論", 58, ender))
    assert len(article) == 232 and " " not in article
    article_report(app, article, "營收 1,250 億元")
    [evidence] = evidence_of(authed).values()
    assert evidence["found"] is True and evidence["source_sentence"] == wanted
    assert evidence["omitted"] is False and evidence["omitted_reason"] is None


def test_closing_quote_stays_with_its_chinese_sentence(authed, app):
    article = chinese_sentence("他表示：「市場很大", 40, "。」") + "營收達1,250億元。" + "結語" * 60 + "。"
    article_report(app, article, "營收 1,250 億元")
    [evidence] = evidence_of(authed).values()
    assert evidence["source_sentence"] == "營收達1,250億元。"


def test_article_without_any_sentence_end_is_not_returned_whole(authed, app):
    article = "公司營收達1,250億元" + "述" * 220
    article_report(app, article, "營收 1,250 億元")
    r = authed.get("/api/reports/1")
    [evidence] = r.json()["number_evidence"]
    assert evidence["found"] is True and evidence["source_sentence"] is None
    assert evidence["omitted"] is True and evidence["omitted_reason"] == OMITTED
    assert "述述述" not in r.text


UPLOAD_SHAREPOINT = "對照省略：請看 SharePoint 上的原檔"
UPLOAD_NO_PUBLIC = "對照省略：內部購買報告，沒有公開原文"


@pytest.mark.parametrize("fields, expected", [
    (dict(source_type="upload", sharepoint_url="https://contoso.sharepoint.com/sites/r/a.pdf"), UPLOAD_SHAREPOINT),
    (dict(source_type="upload", sharepoint_url=None), UPLOAD_NO_PUBLIC),
    (dict(source_type="upload", sharepoint_url=""), UPLOAD_NO_PUBLIC),
    (dict(source_type="search"), OMITTED),
    (dict(source_type=None), OMITTED),
], ids=["upload with link", "upload no link", "upload empty link", "collected", "no source type"])
def test_omitted_reason_depends_on_where_the_report_came_from(authed, app, fields, expected):
    """omit-wording: an uploaded report has no public original, so its reason points to SharePoint or says so."""
    article_report(app, "公司營收達1,250億元" + "述" * 220, "營收 1,250 億元", **fields)
    [evidence] = authed.get("/api/reports/1").json()["number_evidence"]
    assert evidence["omitted"] is True and evidence["omitted_reason"] == expected


def test_omitted_reason_of_quote_items_follows_the_same_rule(authed, app):
    """cited_numbers / key_numbers quotes that are left out use the same helper as the evidence table."""
    quote = "營收達1,250億元" + "述" * 300
    article_report(app, "營收達1,250億元。" + "結語" * 60 + "。", "營收 1,250 億元", source_type="upload",
                   sharepoint_url=None, cited_numbers=_json([{"number": "1,250", "quote": quote}]),
                   key_numbers=_json([{"value": "1,250 億元", "quote": "x" * 2500}]))
    body = authed.get("/api/reports/1").json()
    reasons = {i["omitted_reason"] for i in body["cited_numbers"] + body["key_numbers"] if i["omitted"]}
    assert reasons == {UPLOAD_NO_PUBLIC}


@pytest.mark.parametrize("sentences, limit", [(70, 1260), (400, 2000)], ids=["30 percent", "2000 characters"])
def test_evidence_total_is_capped(authed, app, sentences, limit):
    """A number in every sentence: together they would be the whole article."""
    parts = [chinese_sentence(f"項目營收為{3000 + i}億元", 60) for i in range(sentences)]
    article = "".join(parts)
    assert len(article) == 60 * sentences and min(len(article) * 30 // 100, 2000) == limit
    article_report(app, article, "、".join(f"{3000 + i} 億元" for i in range(sentences)))
    evidence = evidence_of(authed)
    assert len(evidence) == sentences and returned_chars(evidence) == limit // 60 * 60    # whole sentences
    shown = [e["source_sentence"] for e in evidence.values() if e["source_sentence"]]
    assert shown == parts[:limit // 60]                            # the first ones in the article
    left_out = [e for e in evidence.values() if e["source_sentence"] is None]
    assert len(left_out) == sentences - limit // 60
    assert all(e["found"] and e["omitted"] and e["omitted_reason"] == OMITTED for e in left_out)
    assert all(not e["omitted"] and e["omitted_reason"] is None
               for e in evidence.values() if e["source_sentence"])


def test_evidence_is_filled_in_the_order_of_the_article(authed, app):
    """Not in the order the numbers are listed: here the summary lists them backwards."""
    parts = [chinese_sentence(f"項目營收為{3000 + i}億元", 60) for i in range(10)]
    article_report(app, "".join(parts), "、".join(f"{3009 - i} 億元" for i in range(10)))
    evidence = evidence_of(authed)
    assert [n for n, e in evidence.items() if e["source_sentence"]] == ["3002", "3001", "3000"]


def test_evidence_counts_a_shared_sentence_once_and_still_takes_shorter_ones(authed, app):
    shared = chinese_sentence("營收為3001億元，出貨3002台", 100)
    too_long = chinese_sentence("毛利為3003億元", 80)
    short = chinese_sentence("淨利為3004億元", 20)
    article = shared + too_long + short + "述" * 199 + "。"                 # 400 characters: 120 allowed
    assert len(article) == 400
    article_report(app, article, "3001 億元、3002 台、3003 億元、3004 億元")
    evidence = evidence_of(authed)
    assert evidence["3001"]["source_sentence"] == evidence["3002"]["source_sentence"] == shared
    assert evidence["3003"]["source_sentence"] is None and evidence["3003"]["omitted"] is True
    assert evidence["3004"]["source_sentence"] == short and returned_chars(evidence) == 120


def test_evidence_cap_includes_the_sentences_the_ai_cited(authed, app):
    parts = [chinese_sentence(f"項目營收為{3000 + i}億元", 60) for i in range(10)]
    cited = [{"number": str(3000 + i), "quote": part} for i, part in enumerate(parts)]
    article_report(app, "".join(parts), "營收", cited_numbers=_json(cited))
    evidence = evidence_of(authed)
    assert returned_chars(evidence) == 180 and sum(e["omitted"] for e in evidence.values()) == 7


@pytest.mark.parametrize("length, shown", [(100, True), (99, False)])
def test_short_report_evidence_stays_within_30_percent(authed, app, length, shown):
    wanted = "營收達1,250億元，成長顯著，市場樂觀看待後續表現。"
    assert len(wanted) <= 30
    wanted = chinese_sentence(wanted[:-1], 30)
    article_report(app, wanted + "述" * (length - 31) + "。", "營收 1,250 億元")
    [evidence] = evidence_of(authed).values()
    assert (evidence["source_sentence"] == wanted) is shown and evidence["omitted"] is not shown


def test_number_that_is_not_in_the_text_is_not_called_omitted(authed, app):
    article_report(app, "公司沒有公布營收。" * 20, "營收 1,250 億元")
    [evidence] = evidence_of(authed).values()
    assert evidence["found"] is False and evidence["source_sentence"] is None
    assert evidence["omitted"] is False and evidence["omitted_reason"] is None


# --- the AI's quotes are original text too: same clipping, same limit ---

def quote_strings(body: dict) -> list[str]:
    """Every field of the detail that carries a quote or a source sentence."""
    found = [e[key] for e in body["number_evidence"] for key in ("source_sentence", "ai_quote")]
    found += [x["quote"] for key in ("cited_numbers", "key_numbers") for x in body[key]]
    return [s for s in found if s]


def strings_in(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from strings_in(item)


def copied_chars(body: dict, article: str) -> int:
    """Whatever field it is in: the total of the distinct strings taken from the full text."""
    return sum(len(s) for s in set(strings_in(body)) if len(s) >= 20 and s.strip("…") in article)


def quoting_report(app, article: str, quotes: list[tuple[str, str]], **fields) -> None:
    """The same quotes in cited_numbers and key_numbers, as summarize stores them."""
    article_report(app, article, "營收",
                   cited_numbers=_json([{"number": n, "quote": q} for n, q in quotes]),
                   key_numbers=_json([{"type": "金額", "value": f"{n} 億元", "quote": q} for n, q in quotes]),
                   **fields)


@pytest.mark.parametrize("sentences, limit", [(70, 1260), (400, 2000)], ids=["30 percent", "2000 characters"])
@pytest.mark.parametrize("width", [1, 3, 12], ids=["one sentence", "3 sentences", "12 sentences"])
def test_many_long_ai_quotes_cannot_pass_the_limit(authed, app, sentences, limit, width):
    parts = [chinese_sentence(f"項目營收為{3000 + i}億元", 60) for i in range(sentences)]
    article = "".join(parts)
    quotes = [(str(3000 + i), "".join(parts[i:i + width])) for i in range(60)]   # over the limit
    quoting_report(app, article, quotes)
    body = authed.get("/api/reports/1").json()
    shown = quote_strings(body)
    assert shown and sum(map(len, set(shown))) <= limit
    assert copied_chars(body, article) <= limit
    assert all(len(s) <= 602 for s in shown)
    for item in body["cited_numbers"] + body["key_numbers"]:
        assert {"quote", "omitted", "omitted_reason"} <= set(item)
        assert item["omitted"] is (item["quote"] is None)
        assert item["omitted_reason"] == (OMITTED if item["omitted"] else None)
    assert any(item["omitted"] for item in body["cited_numbers"])
    assert [x["number"] for x in body["cited_numbers"]] == [n for n, _q in quotes]   # nothing dropped
    assert [x["value"] for x in body["key_numbers"]] == [f"{n} 億元" for n, _q in quotes]
    assert all(e["omitted"] is True for e in body["number_evidence"]
               if e["cited_by_ai"] and (e["ai_quote"] is None or e["source_sentence"] is None))


def test_long_ai_quotes_are_clipped_like_source_sentences(authed, app):
    import json
    from sqlalchemy.orm import Session
    from mir import export
    sentence = "前" * 400 + "1,500億美元" + "中" * 292 + "77777" + "後" * 600
    quoting_report(app, sentence + PADDING, [("77777", sentence)])
    body = authed.get("/api/reports/1").json()
    cut = export.clip_quote(sentence, "77777", always_cut=True)
    assert len(cut) <= 602 and cut != sentence
    [evidence] = [e for e in body["number_evidence"] if e["cited_by_ai"]]
    assert evidence["ai_quote"] == evidence["source_sentence"] == cut
    assert body["cited_numbers"] == [{"number": "77777", "quote": cut, "omitted": False, "omitted_reason": None, "omitted_code": None}]
    assert body["key_numbers"][0]["quote"] == export.clip_quote(sentence, "77777 億元", always_cut=True)
    with Session(app.state.engine) as s:
        report = s.get(db.Report, 1)
        assert json.loads(report.cited_numbers)[0]["quote"] == sentence      # nothing stored changes
        assert json.loads(report.key_numbers)[0]["quote"] == sentence


def test_a_quote_shown_in_four_places_counts_once(authed, app):
    wanted = chinese_sentence("項目營收為3001億元", 60)
    article = wanted + "述" * 139 + "。"                                       # 200 characters: 60 allowed
    quoting_report(app, article, [("3001", wanted)])
    body = authed.get("/api/reports/1").json()
    assert quote_strings(body) == [wanted] * 4 and copied_chars(body, article) == 60
    assert not any(x["omitted"] for x in body["number_evidence"] + body["cited_numbers"] + body["key_numbers"])


def test_source_sentences_come_before_other_quotes(authed, app):
    """A quote that is not in the text is filled after every source sentence, even when its number
    is listed first."""
    wanted = chinese_sentence("毛利為3002億元", 100)
    article = wanted + "述" * 299 + "。"                                       # 400 characters: 120 allowed
    invented = chinese_sentence("原文沒有的引用3001億元", 100)
    article_report(app, article, "3002 億元", cited_numbers=_json([{"number": "3001", "quote": invented}]))
    body = authed.get("/api/reports/1").json()
    evidence = {e["number"]: e for e in body["number_evidence"]}
    assert evidence["3002"]["source_sentence"] == wanted and evidence["3002"]["omitted"] is False
    first = evidence["3001"]
    assert first["found"] is False and first["ai_quote"] is None
    assert first["omitted"] is True and first["omitted_reason"] == OMITTED
    assert body["cited_numbers"][0]["quote"] is None and body["cited_numbers"][0]["omitted"] is True
    assert invented not in authed.get("/api/reports/1").text


def test_snippet_only_report_has_the_2000_limit_only_and_keeps_its_marking(authed, app):
    """No full text, so no 30% share. The 僅依搜尋摘要 marking is what it was."""
    short = "Market grows 9% by 2030."
    add_report(app.state.engine, 1, snippet=short, status="summarized", summary=SNIPPET_LABEL + "成長 9%",
               summary_basis="snippet_only", cited_numbers=_json([{"number": "9%", "quote": short}]))
    body = authed.get("/api/reports/1").json()
    # the whole snippet is far more than 30% of itself, and it is shown
    assert body["cited_numbers"][0]["quote"] == body["number_evidence"][0]["source_sentence"] == short
    long_quotes = [{"number": str(i), "quote": f"{i} " + "x" * 500} for i in range(3000, 3012)]
    add_report(app.state.engine, 2, snippet=short, status="summarized", summary=SNIPPET_LABEL + "摘要",
               summary_basis="snippet_only", cited_numbers=_json(long_quotes))
    capped = authed.get("/api/reports/2").json()
    shown = set(quote_strings(capped))
    assert 1500 < sum(map(len, shown)) <= 2000                  # three quotes of 505 characters fit
    assert any(x["omitted"] for x in capped["cited_numbers"])
    for detail, text in ((body, "成長 9%"), (capped, "摘要")):
        assert detail["snippet_only"] is True and detail["summary_basis"] == "snippet_only"
        assert detail["summary"] == SNIPPET_LABEL + text and SNIPPET_LABEL in detail["summary_preview"]
        assert detail["warnings"] == []


@pytest.mark.parametrize("field", ["cited_numbers", "key_numbers"])
def test_quote_lists_with_unreadable_items_say_so(authed, app, field):
    """An item that is not an object cannot be limited, so it is not returned, with a warning."""
    leak = "原文" * 400
    article_report(app, leak + PADDING, "摘要", **{field: _json([leak, {"number": "1", "value": "1"}])})
    r = authed.get("/api/reports/1")
    body = r.json()
    assert r.status_code == 200 and leak not in r.text
    assert len(body[field]) == 1 and body[field][0]["quote"] is None and body[field][0]["omitted"] is False
    assert any(field in w for w in body["warnings"])


# --- "found" is false only when the number really is not in the source ---

@pytest.mark.parametrize("quote", ["公司的營收大約是1,250億元左右。", ""], ids=["miscopied quote", "no quote"])
def test_cited_number_with_a_wrong_quote_is_still_found_in_the_text(authed, app, quote):
    """The dashboard says 原文找不到這個數字 when found is false, so a quote the AI copied wrong
    must not be enough: the code looks for the number itself."""
    wanted = chinese_sentence("公司營收達1,250億元", 40)
    article_report(app, wanted + "述" * 199 + "。", "營收",
                   cited_numbers=_json([{"number": "1,250", "quote": quote}]))
    body = authed.get("/api/reports/1").json()
    [evidence] = body["number_evidence"]
    assert evidence["cited_by_ai"] is True and evidence["found"] is True
    assert evidence["source_sentence"] == wanted and evidence["omitted"] is False
    assert evidence["ai_quote"] == (quote or None)             # what the AI wrote stays as it wrote it


@pytest.mark.parametrize("number", ["7,777", "沒有數字"], ids=["not in the text", "value without digits"])
def test_cited_number_that_is_not_in_the_text_is_not_found(authed, app, number):
    article_report(app, chinese_sentence("公司營收達1,250億元", 40) + "述" * 199 + "。", "營收",
                   cited_numbers=_json([{"number": number, "quote": "原文沒有這一句。"}]))
    [evidence] = authed.get("/api/reports/1").json()["number_evidence"]
    assert evidence["found"] is False and evidence["source_sentence"] is None and evidence["omitted"] is False


# --- summary_check_note repeats the first 80 characters of each quote that failed the check ---

NOTE_PREFIX = "引用句不在原文中：「"
LEFT_OUT = "（內容省略）"


def stored_note(quotes: list[str]) -> str:
    """The note exactly as summarize.py stores it, for quotes that are not in the source."""
    from types import SimpleNamespace
    from mir.summarize import check_numbers
    output = SimpleNamespace(summary="", key_points=[], readers=[],
                             cited_numbers=[SimpleNamespace(number="1", quote=q) for q in quotes])
    return "；".join(check_numbers(output, "no such text"))


def noted_report(app, quotes: list[str], article: str = "", note: str | None = None, rid: int = 1) -> None:
    add_report(app.state.engine, rid, extracted_text=article or "述" * 7000, status="summarized",
               summary="摘要", summary_basis="full_text", summary_check="needs_review",
               cited_numbers=_json([{"number": "1", "quote": q} for q in quotes]),
               summary_check_note=stored_note(quotes) if note is None else note)


@pytest.mark.parametrize("phrase", ["1,500億美元", "USD 1,500.25 million", "新台幣 3 500 萬元", "12.5%至20%"])
def test_note_never_ends_inside_a_number_at_the_80_character_edge(authed, app, phrase):
    for rid, inside in enumerate(range(-1, len(phrase) + 2), 1):
        lead = 80 - inside                                     # the 80th character falls at `inside`
        quote = "營收如下，" + "前" * (lead - 5) + phrase + "，其後的說明文字。" + "後" * 40
        noted_report(app, [quote], rid=rid)
        note = authed.get(f"/api/reports/{rid}").json()["summary_check_note"]
        assert note.startswith(NOTE_PREFIX) and note.endswith("」"), note
        shown = note[len(NOTE_PREFIX):-1]
        body = shown.removesuffix("…")
        assert quote.startswith(body) and len(shown) <= 81, (inside, shown)
        assert phrase in body or not any(ch.isdigit() for ch in body), (inside, shown)
        assert shown.endswith("…")                             # the quote goes on after what is shown


def test_note_keeps_a_short_quote_and_the_other_messages(authed, app):
    short = "原文沒有的「引用」；營收 1,500 億元。"             # has the note's own punctuation in it
    note = stored_note([short]) + "；數字「9」不在原文中；讀者沒有評分：PM"
    noted_report(app, [short], note=note)
    assert authed.get("/api/reports/1").json()["summary_check_note"] == note


def test_note_without_quotes_is_unchanged(authed, app):
    noted_report(app, [], note="數字 3 在原文找不到")
    assert authed.get("/api/reports/1").json()["summary_check_note"] == "數字 3 在原文找不到"


def test_note_fragment_without_its_stored_quote_is_left_out(authed, app):
    """Where it was cut cannot be known without the whole quote."""
    note = NOTE_PREFIX + "某段對不上的原文 1,5」；摘要有 400 字，超過 300 字；" + NOTE_PREFIX + "沒有結尾 12"
    noted_report(app, ["另一句引用。"], note=note)
    shown = authed.get("/api/reports/1").json()["summary_check_note"]
    assert shown == NOTE_PREFIX + LEFT_OUT + "」；摘要有 400 字，超過 300 字；" + NOTE_PREFIX + LEFT_OUT + "」"


@pytest.mark.parametrize("in_article", [True, False], ids=["from the article", "invented"])
def test_note_fragments_share_the_limit(authed, app, in_article):
    """60 failed quotes: every message stays, the quoted text stays within the limit."""
    import re
    parts = [chinese_sentence(f"項目營收為{3000 + i}億元", 120) for i in range(60)]
    article = "".join(parts) if in_article else "述" * 7200
    noted_report(app, parts, article)
    body = authed.get("/api/reports/1").json()
    note = body["summary_check_note"]
    assert note.count(NOTE_PREFIX) == 60 and LEFT_OUT in note
    fragments = {f for f in re.findall(NOTE_PREFIX + "(.*?)」", note) if f != LEFT_OUT}
    assert sum(map(len, set(quote_strings(body)) | fragments)) <= 2000
    assert len(note) < 2000 + 60 * 25


def test_note_fragments_are_filled_after_everything_else(authed, app):
    wanted = chinese_sentence("公司營收達1,250億元", 60)
    article = wanted + "述" * 139 + "。"                                       # 200 characters: 60 allowed
    invented = "原文沒有的引用" * 4
    article_report(app, article, "營收 1,250 億元", summary_check_note=stored_note([invented]),
                   cited_numbers=_json([{"number": "1,250", "quote": wanted}]))
    body = authed.get("/api/reports/1").json()
    assert body["number_evidence"][0]["source_sentence"] == body["cited_numbers"][0]["quote"] == wanted
    assert body["summary_check_note"] == NOTE_PREFIX + LEFT_OUT + "」"


# --- a "number" the AI wrote is short; a long one is text in disguise ---

def valued_report(app, number: str, quote: str, article: str) -> None:
    """One good item and one whose number value is `number`, stored as summarize does."""
    from types import SimpleNamespace
    from mir.summarize import check_numbers
    cited = [{"number": "1,250", "quote": quote}, {"number": number, "quote": quote}]
    note = "；".join(check_numbers(SimpleNamespace(summary="", key_points=[], readers=[],
                                                  cited_numbers=[SimpleNamespace(**c) for c in cited]), article))
    article_report(app, article, "營收 1,250 億元", summary_check_note=note or None, cited_numbers=_json(cited),
                   key_numbers=_json([{"type": "金額", "value": c["number"], "quote": quote} for c in cited]))


def test_a_long_number_value_is_not_returned(authed, app):
    quote = "公司營收達1,250億元。"
    leak = "".join(chinese_sentence(f"分區營收為{5000 + i}億元", 60) for i in range(25))     # 1500 characters
    article = quote + leak + "述" * 1000 + "。"
    valued_report(app, leak, quote, article)
    r = authed.get("/api/reports/1")
    body = r.json()
    assert r.status_code == 200 and leak[:60] not in r.text
    assert [x["number"] for x in body["cited_numbers"]] == ["1,250"]
    assert [x["value"] for x in body["key_numbers"]] == ["1,250"]
    assert [e["number"] for e in body["number_evidence"]] == ["1,250"]
    assert body["warnings"] == ["cited_numbers 有無法讀取的項目，沒有顯示", "key_numbers 有無法讀取的項目，沒有顯示"]
    assert body["summary_check_note"] == f"數字「{LEFT_OUT}」不在它的引用句裡"      # the message stays
    assert copied_chars(body, article) <= 2000


@pytest.mark.parametrize("length, kept", [(50, True), (51, False)])
def test_number_value_limit_is_50_characters(authed, app, length, kept):
    number = "9" + "元" * (length - 1)
    quote = "公司營收達1,250億元。"
    valued_report(app, number, quote, quote + "述" * 1000 + "。")
    body = authed.get("/api/reports/1").json()
    for field, key in (("cited_numbers", "number"), ("key_numbers", "value"), ("number_evidence", "number")):
        assert (number in [x[key] for x in body[field]]) is kept, field
    assert bool(body["warnings"]) is not kept
    assert (number in (body["summary_check_note"] or "")) is kept


def test_english_sentence_split_is_unchanged():
    """A full stop, ! or ? still only ends an English sentence when a space or line follows."""
    from mir.review import find_source_sentence
    text = "See v2.0!Now. Revenue rose 12% in 2025.It fell later? Yes.\nShipments reached 3,000 units"
    assert find_source_sentence("12%", text) == "Revenue rose 12% in 2025.It fell later?"
    assert find_source_sentence("3,000", text) == "Shipments reached 3,000 units"


def test_report_detail_has_no_ellipsis_where_nothing_was_cut(authed, app):
    sentence = "前" * 900 + "營收 77777 元"
    long_sentence_report(app, sentence, "77777")
    shown = authed.get("/api/reports/1").json()["number_evidence"][0]["source_sentence"]
    assert shown.startswith("…") and shown.endswith("營收 77777 元")


@pytest.mark.parametrize("sentence, number, shows", [
    # appears twice: around the first place
    ("前" * 900 + " 成長 5 倍 " + "中" * 900 + " 約 5 倍 " + "後" * 900, "5", "成長 5 倍"),
    # not written that way anywhere: the start of the sentence
    ("甲" * 900 + "營收達十二億元" + "乙" * 900, "12", "甲甲"),
    # one "number" longer than the limit: dropped whole
    ("前" * 900 + " " + "7-" * 400 + "7 " + "後" * 900, "7", "前前"),
    # nothing but that long "number" around it: only the ellipsis is left
    ("7-" * 900 + "7", "7", "…"),
])
def test_report_detail_never_returns_a_long_piece_of_the_text(authed, app, sentence, number, shows):
    """A "sentence" without punctuation can be the whole text, so the detail always cuts at
    600 characters, also when it cannot tell where the number is."""
    long_sentence_report(app, sentence, number)
    shown = authed.get("/api/reports/1").json()["number_evidence"][0]["source_sentence"]
    assert len(shown) <= 602 and shown.strip("…") in sentence and shows in shown
    if shows != "成長 5 倍":
        assert "7" not in shown


def test_checked_fields_match_stage1_review(app, reports):
    """The API evidence reads the same fields as the stage 1 manual spot-check list."""
    import json
    from sqlalchemy.orm import Session
    from mir.api.routes_reports import checked_fields
    from mir.review import field_texts
    with Session(app.state.engine) as s:
        for r in s.query(db.Report).all():
            kp = json.loads(r.key_points) if r.key_points else []
            rd = json.loads(r.readers) if r.readers else []
            assert checked_fields(r, kp, rd) == field_texts(r)


def test_report_detail_bad_json_is_reported(authed, app, reports):
    from sqlalchemy import update
    with app.state.engine.begin() as con:
        con.execute(update(db.Report).where(db.Report.id == 2).values(key_points="not json"))
    body = authed.get("/api/reports/2").json()
    assert body["key_points"] == [] and any("key_points" in w for w in body["warnings"])


def test_report_filter_options(authed, app, reports):
    """18."""
    from mir.keywords import KeywordConfig, Topic
    topic = Topic(id="MT-08", category="Market Trend", subcategory="", topic_en="CRA", topic_zh="歐盟網路韌性法案",
                  keywords_en=(), keywords_zh=(), priority="P1", product_lines=(), readers=(), note="")
    app.state.keyword_loader = lambda: KeywordConfig(topics=[topic], product_lines=[], exclusions=[])
    body = authed.get("/api/reports/filters").json()
    assert body["warning"] is None
    names = {t["id"]: t["name_zh"] for t in body["topics"]}
    assert names["MT-08"] == "歐盟網路韌性法案" and names["TE-02"] is None and "CP-02" in names
    assert {"domain": "cisco.com", "count": 1} in body["sources"]
    assert body["categories"] == ["Market Trend", "Competitors", "Technology", "Exhibition"]
    assert body["readers"] == ["業務", "研發", "PM", "主管"]
    assert body["relevance_levels"] == ["高", "中", "低", "無關"]


def test_report_filter_options_without_workbook(authed, app, reports):
    """18. Workbook missing: IDs only, with a warning (not silent)."""
    def broken():
        raise FileNotFoundError("no workbook")
    app.state.keyword_loader = broken
    body = authed.get("/api/reports/filters").json()
    assert body["warning"] and "關鍵字清單" in body["warning"]
    assert {"id": "MT-08", "name_zh": None} in body["topics"]


# ---------- A4: activity log and live stream ----------

def log(app, step: str = "filter", **kw) -> int:
    return db.log_activity(step, engine=app.state.engine, **kw)


def test_activity_list_filters_and_paging(authed, app):
    """19."""
    a = [log(app, "search", run_id="aa11", keyword_id="MT-01", result_count=3) for _ in range(3)]
    b = [log(app, "filter", run_id="bb22", error="boom") for _ in range(2)]
    body = authed.get("/api/activity?run_id=aa11").json()
    assert [x["id"] for x in body["items"]] == a[::-1] and body["total"] == 3
    assert [x["id"] for x in authed.get("/api/activity?status=error").json()["items"]] == b[::-1]
    assert [x["id"] for x in authed.get("/api/activity?step=search&keyword_id=MT-01").json()["items"]] == a[::-1]
    older = authed.get(f"/api/activity?run_id=aa11&before_id={a[2]}").json()
    assert [x["id"] for x in older["items"]] == [a[1], a[0]]
    item = authed.get("/api/activity?run_id=bb22").json()["items"][0]
    assert item["created_at"].endswith("Z") and item["status"] == "error" and item["error"] == "boom"
    assert set(item) >= {"id", "created_at", "run_id", "step", "keyword_id", "source", "result_count",
                         "kept_count", "reason", "input_tokens", "output_tokens", "cache_read_tokens",
                         "cache_write_tokens", "cost_usd", "status", "error"}
    assert authed.get("/api/activity?page_size=101").status_code == 422
    assert authed.get("/api/activity?status=bad").status_code == 422


MAX_ID = 9223372036854775807                 # the largest number SQLite can hold
TOO_LARGE = [str(MAX_ID + 1), str(10 ** 30), "9" * 5000]


def api_errors(app) -> list:
    return [r for r in db.recent_activity(100, engine=app.state.engine) if r.step == "api_error"]


@pytest.mark.parametrize("value", TOO_LARGE, ids=["max+1", "31 digits", "5000 digits"])
@pytest.mark.parametrize("url", ["/api/activity?before_id={}", "/api/activity/stream?after_id={}"])
def test_activity_ids_above_the_sqlite_maximum_are_422(authed, app, url, value):
    """The stream answers 422 too: it never starts and takes no stream slot."""
    r = authed.get(url.format(value))
    name = url.split("?")[1].split("=")[0]
    assert r.status_code == 422 and r.json()["detail"].startswith(f"參數錯誤：{name}："), r.text
    assert app.state.open_streams == 0 and api_errors(app) == []


@pytest.mark.parametrize("url", ["/api/activity?before_id=0", "/api/activity?before_id=-1",
                                 f"/api/activity?before_id=-{10 ** 30}", "/api/activity/stream?after_id=-1",
                                 f"/api/activity/stream?after_id=-{10 ** 30}"])
def test_activity_id_lower_bounds_are_unchanged(authed, url):
    """before_id starts at 1, after_id at 0."""
    assert authed.get(url).status_code == 422


def test_activity_before_id_at_the_maximum_works(authed, app):
    written = log(app, "dev_fake")
    r = authed.get(f"/api/activity?step=dev_fake&before_id={MAX_ID}")
    assert r.status_code == 200 and [x["id"] for x in r.json()["items"]] == [written]


def test_activity_masks_keys_again(authed, app):
    """20. A key-like string stored by an old version is masked on the way out."""
    from sqlalchemy.orm import Session
    fake_anthropic = "sk-" + "ant-" + "api03-" + "ABCDEFGHIJKLMNOP"   # built at runtime: no key-shaped text in git
    fake_tavily = "tvly" + "-" + "SECRETSECRET123"
    with Session(app.state.engine) as s, s.begin():
        s.add(db.ActivityLog(step="old", reason=f"key {fake_anthropic} leaked",
                             error=f"{fake_tavily} failed", status="error"))
    r = authed.get("/api/activity?step=old")
    assert fake_anthropic not in r.text and fake_tavily not in r.text
    item = r.json()["items"][0]
    assert "***" in item["reason"] and "***" in item["error"]


def test_activity_runs(authed, app):
    log(app, run_id="aa11", source="claude-haiku-5-5", cost_usd=0.5)
    log(app, run_id="aa11", source="claude-haiku-5-5", error="x", cost_usd=0.25)
    log(app, run_id="bb22")
    runs = authed.get("/api/activity/runs").json()
    assert [r["run_id"] for r in runs] == ["bb22", "aa11"]
    aa = runs[1]
    assert aa["rows"] == 2 and aa["errors"] == 1 and aa["cost_usd"] == 0.75 and aa["started_at"].endswith("Z")
    assert runs[0]["cost_usd"] is None


def test_activity_runs_count_each_ai_call_once(authed, app):
    """filter_run, pipeline_step and pipeline_run repeat the cost of the calls below them: only the calls count."""
    log(app, run_id="cc33", source="claude-haiku-5-5", cost_usd=0.4)
    log(app, "summarize", run_id="cc33", source="claude-sonnet-5-5", cost_usd=2.01)
    for step, cost in (("filter_run", 0.4), ("summarize_run", 2.01), ("pipeline_step", 0.4),
                       ("pipeline_step", 2.01), ("pipeline_run", 2.41)):
        log(app, step, run_id="cc33", cost_usd=cost)
    log(app, "pipeline_run", run_id="dd44", cost_usd=0.0)          # a run that called no AI: US$0, not unknown
    dd, cc = authed.get("/api/activity/runs").json()
    assert cc["run_id"] == "cc33" and cc["cost_usd"] == 2.41
    assert dd["run_id"] == "dd44" and dd["cost_usd"] == 0


# --- live stream: a real server on 127.0.0.1 (TestClient waits for the whole response) ---

@pytest.fixture
def live(mir_db, tmp_path, clock, sleeps):
    """Factory: start the API on a free local port; returns (base_url, app)."""
    import socket
    import threading
    import time as _time
    import uvicorn
    servers = []

    def start(**changes):
        defaults = dict(stream_poll_seconds=0.05, stream_keepalive_seconds=5.0, stream_max_seconds=4.0)
        app = build_app(make_settings(mir_db, tmp_path, **{**defaults, **changes}), clock, sleeps)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", proxy_headers=False,
                                               timeout_graceful_shutdown=1))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        deadline = _time.monotonic() + 10
        while not server.started and _time.monotonic() < deadline:
            _time.sleep(0.02)
        servers.append((server, thread))
        return f"http://127.0.0.1:{port}", app

    yield start
    for server, thread in servers:
        server.should_exit = True
        thread.join(timeout=5)


def http_login(base: str):
    import httpx
    c = httpx.Client(base_url=base, timeout=10)
    assert c.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PASSWORD}).status_code == 204
    return c


def read_events(response, *, until=None, on_connected=None, limit_seconds: float = 8.0):
    """Parse SSE lines into (kind, payload) tuples: ("comment", text) or (event, data dict, id)."""
    import json
    import time as _time
    events, current = [], {}
    start = _time.monotonic()
    for line in response.iter_lines():
        if line.startswith(":"):
            events.append(("comment", line[1:].strip(), None))
            if line.strip() == ": connected" and on_connected:
                on_connected()
        elif line.startswith("id: "):
            current["id"] = int(line[4:])
        elif line.startswith("event: "):
            current["event"] = line[7:]
        elif line.startswith("data: "):
            current["data"] = json.loads(line[6:])
        elif line == "" and current:
            events.append((current.get("event"), current.get("data"), current.get("id")))
            current = {}
        if until and until(events):
            break
        if _time.monotonic() - start > limit_seconds:
            break
    return events


def activity_events(events):
    return [(data, eid) for kind, data, eid in events if kind == "activity"]


def test_stream_pushes_new_rows_quickly(live):
    """21. A row written after the stream opens arrives within 2 seconds, with the right fields."""
    import time as _time
    base, app = live()
    c = http_login(base)
    written = {}

    def write():
        written["t"] = _time.monotonic()
        written["id"] = log(app, "summarize", run_id="cc33", keyword_id="MT-08", result_count=7, reason="ok")

    with c.stream("GET", "/api/activity/stream") as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        events = read_events(r, on_connected=write, until=lambda ev: activity_events(ev))
    arrived = _time.monotonic()
    got = activity_events(events)
    assert len(got) == 1
    data, eid = got[0]
    assert eid == written["id"] == data["id"]
    assert data["step"] == "summarize" and data["keyword_id"] == "MT-08" and data["result_count"] == 7
    assert data["created_at"].endswith("Z")
    assert arrived - written["t"] < 2.0


def test_stream_one_by_one(live):
    """Done criterion 5: rows written one at a time arrive one at a time, in order."""
    import threading
    import time as _time
    base, app = live()
    c = http_login(base)
    ids_written, arrivals = [], []

    def writer():
        for i in range(3):
            ids_written.append(log(app, "dev_fake", reason=f"{i}"))
            _time.sleep(0.4)

    with c.stream("GET", "/api/activity/stream") as r:
        def on_connected():
            threading.Thread(target=writer, daemon=True).start()

        def until(ev):
            n = len(activity_events(ev))
            if n > len(arrivals):
                arrivals.append(_time.monotonic())
            return n >= 3
        events = read_events(r, on_connected=on_connected, until=until)
    assert [eid for _d, eid in activity_events(events)] == ids_written
    assert arrivals[2] - arrivals[0] > 0.5            # spread out, not one burst at the end


def test_stream_resumes_after_last_event_id(live):
    """22."""
    base, app = live(stream_max_seconds=0.5)
    c = http_login(base)
    first, second, third = (log(app, "dev_fake") for _ in range(3))
    with c.stream("GET", "/api/activity/stream", headers={"Last-Event-ID": str(second)},
                  params={"after_id": 0}) as r:
        events = read_events(r)
    assert [eid for _d, eid in activity_events(events)] == [third]


@pytest.mark.parametrize("header", [
    b"\xb2",                     # superscript two: str.isdigit() says yes, int() fails
    b"1\xb3", str(MAX_ID + 1).encode(), b"9" * 5000, b"-1", b"abc", b"1.5", b"",
], ids=["superscript", "digit+superscript", "max+1", "5000 digits", "negative", "letters", "decimal", "empty"])
def test_stream_ignores_an_invalid_last_event_id(live, header, capsys):
    """A browser only sends back ids the server sent. Anything else counts as not sent, so the
    stream goes on from after_id (a 422 would make a browser stop reconnecting for good)."""
    base, app = live(stream_max_seconds=0.5)
    c = http_login(base)
    first, second = (log(app, "dev_fake") for _ in range(2))
    with c.stream("GET", "/api/activity/stream", headers={"Last-Event-ID": header},
                  params={"after_id": first}) as r:
        assert r.status_code == 200
        events = read_events(r)
    assert [eid for _d, eid in activity_events(events)] == [second]
    assert not any(kind == "error" for kind, *_ in events) and api_errors(app) == []
    assert "Last-Event-ID" in capsys.readouterr().err          # not silently


@pytest.mark.parametrize("header, params", [(str(MAX_ID), {"after_id": 0}), (None, {"after_id": MAX_ID})],
                         ids=["Last-Event-ID", "after_id"])
def test_stream_accepts_the_largest_id(live, header, params):
    base, app = live(stream_max_seconds=0.5)
    c = http_login(base)
    log(app, "dev_fake")
    headers = {} if header is None else {"Last-Event-ID": header}
    with c.stream("GET", "/api/activity/stream", headers=headers, params=params) as r:
        assert r.status_code == 200
        events = read_events(r)
    assert activity_events(events) == [] and not any(kind == "error" for kind, *_ in events)
    assert api_errors(app) == []


def test_stream_sends_250_rows_in_order(live):
    """23. More than one batch (200) arrives complete and in order."""
    from sqlalchemy.orm import Session
    base, app = live(stream_max_seconds=2.0)
    c = http_login(base)
    before = log(app, "marker")
    with Session(app.state.engine) as s, s.begin():
        s.add_all([db.ActivityLog(step="bulk", result_count=i) for i in range(250)])
    with c.stream("GET", "/api/activity/stream", params={"after_id": before}) as r:
        events = read_events(r, until=lambda ev: len(activity_events(ev)) >= 250)
    got = [d["result_count"] for d, _ in activity_events(events)]
    assert got == list(range(250))


def test_stream_run_filter(live):
    base, app = live(stream_max_seconds=0.5)
    c = http_login(base)
    start = log(app, "marker")
    log(app, run_id="aa11")
    keep = log(app, run_id="bb22")
    with c.stream("GET", "/api/activity/stream", params={"after_id": start, "run_id": "bb22"}) as r:
        events = read_events(r)
    assert [eid for _d, eid in activity_events(events)] == [keep]


def test_stream_needs_login_and_limits_connections(live, client):
    """24."""
    import contextlib
    assert client.get("/api/activity/stream").status_code == 401
    base, app = live(stream_max_seconds=10.0)
    c = http_login(base)
    with contextlib.ExitStack() as stack:
        readers = []                                  # keep the iterators: a dropped one closes its connection
        for _ in range(5):
            r = stack.enter_context(c.stream("GET", "/api/activity/stream"))
            assert r.status_code == 200
            readers.append(r.iter_lines())
            next(readers[-1])                         # wait until the stream is open
        assert app.state.open_streams == 5
        sixth = c.get("/api/activity/stream")
        assert sixth.status_code == 429
    import time as _time
    deadline = _time.monotonic() + 5
    while app.state.open_streams and _time.monotonic() < deadline:
        _time.sleep(0.05)
    assert app.state.open_streams == 0                # closed tabs free their slot


def test_stream_keepalive(live):
    """25."""
    base, _app = live(stream_keepalive_seconds=0.2, stream_max_seconds=1.0)
    c = http_login(base)
    with c.stream("GET", "/api/activity/stream") as r:
        events = read_events(r, until=lambda ev: ("comment", "keepalive", None) in ev)
    assert ("comment", "keepalive", None) in events


def test_stream_ends_with_logout_event(live):
    import httpx
    base, _app = live(stream_max_seconds=5.0)
    c = http_login(base)
    other = httpx.Client(base_url=base, timeout=10, cookies=c.cookies)

    def logout_elsewhere():
        assert other.post("/api/auth/logout", json={}).status_code == 204

    with c.stream("GET", "/api/activity/stream") as r:
        events = read_events(r, on_connected=logout_elsewhere, until=lambda ev: any(k == "logout" for k, *_ in ev))
    assert any(k == "logout" for k, *_ in events)


def test_fake_activity_command(mir_db):
    """Dev command writes N rows into the test copy, with no real waiting in the test."""
    lines, waits = [], []
    code = fake_activity_command({"MIR_DB_PATH": str(mir_db)}, count=3, interval=1.0, sleep=waits.append,
                                 out=lines.append)
    assert code == 0 and waits == [1.0, 1.0]
    rows = [r for r in db.recent_activity(10, engine=db.get_engine(f"sqlite:///{mir_db.as_posix()}"))
            if r.step == "dev_fake"]
    assert len(rows) == 3 and len({r.run_id for r in rows}) == 1


@pytest.mark.parametrize("target", ["production", "backup", "missing"])
def test_fake_activity_refuses(target, tmp_path):
    from mir.api.config import BACKUPS_DIR
    path = {"production": db.PROJECT_ROOT / "mir.db", "backup": BACKUPS_DIR / "x.db",
            "missing": None}[target]
    env = {"MIR_DB_PATH": str(path)} if path else {}
    lines: list[str] = []
    calls: list[float] = []
    assert fake_activity_command(env, count=2, sleep=calls.append, out=lines.append) == 2
    assert calls == [] and any("拒絕" in x or "沒有設定" in x for x in lines)


# ---------- A5: security wrap-up (plan section 4) ----------

SECRET_MARKER = "ZZ-MUST-NEVER-BE-SERVED-7731"

PATH_ATTEMPTS = [
    "/.env", "/mir.db", "/data/auth.db", "/data/backups/x.db", "/output/x.md", "/uploads/x.pdf",
    "/api/../.env", "/%2e%2e/.env", "/api/%2e%2e/.env", "/api/reports/..%2f..%2f.env",
    "/api/reports/%2e%2e%2f%2e%2e%2fmir.db", "/static/../.env", "/docs/../.env", "/api/health/../../.env",
    "/api/.env", "/api/mir.db", "/api/output/x.md", "/api/uploads/x.pdf", "/..%5c..%5c.env",
    "/api/reports/1/../../../.env", "/requirements.txt", "/src/mir/api/config.py",
]


@pytest.fixture
def planted(tmp_path, app):
    """Fake secret files with a marker next to the test database, and a report whose full text has it."""
    (tmp_path / ".env").write_text(f"ANTHROPIC_API_KEY={SECRET_MARKER}\n", encoding="utf-8")
    for rel in ("output/x.md", "uploads/x.pdf", "data/backups/x.db"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(SECRET_MARKER, encoding="utf-8")
    add_report(app.state.engine, 1, extracted_text=f"Full text. {SECRET_MARKER} more full text.",
               **summarized(n=1))
    return tmp_path


@pytest.mark.parametrize("path", PATH_ATTEMPTS)
def test_files_are_never_served(authed, planted, path):
    """28. Logged in or not, no path reaches a file on disk."""
    r = authed.get(path)
    assert r.status_code in (404, 422), f"{path} -> {r.status_code}"
    assert SECRET_MARKER not in r.text
    assert "ANTHROPIC_API_KEY" not in r.text and "TAVILY_API_KEY" not in r.text   # the real .env either


def test_full_text_never_in_any_report_response(authed, planted):
    """29. Neither the list nor the detail nor the filters carry the full text."""
    for path in ("/api/reports?include_hidden=true", "/api/reports/1", "/api/reports/filters"):
        r = authed.get(path)
        assert r.status_code == 200
        assert SECRET_MARKER not in r.text and "extracted_text" not in r.text


def test_internal_error_hides_details(app, monkeypatch):
    """30. A failing query gives 500 with a fixed message: no SQL, no path, no stack; the error is logged."""
    from sqlalchemy.exc import OperationalError
    from mir.api import routes_reports

    def broken(*_args, **_kwargs):
        raise OperationalError("SELECT reports.extracted_text FROM reports", {},
                               Exception(r"unable to open C:\secret\place\mir.db"))
    monkeypatch.setattr(routes_reports, "list_item", broken)
    add_report(app.state.engine, 1, **summarized(n=1))
    with TestClient(app, raise_server_exceptions=False) as c:
        assert login(c).status_code == 204
        r = c.get("/api/reports")
    assert r.status_code == 500
    assert r.json() == {"detail": "伺服器內部錯誤，已記錄。請稍後再試", "code": "server.internal_error"}
    for leak in ("SELECT", "extracted_text", "secret", "mir.db", "Traceback", "OperationalError"):
        assert leak not in r.text
    logged = [x for x in db.recent_activity(20, engine=app.state.engine) if x.step == "api_error"]
    assert logged and "OperationalError" in logged[0].error and logged[0].source == "GET /api/reports"


def test_security_headers_on_api_responses(authed):
    r = authed.get("/api/auth/me")
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "server" not in {k.lower() for k in r.headers} or "uvicorn" not in r.headers.get("server", "")


def test_unprotected_routes_are_exactly_known(app, client):
    """Done criterion 4: health, login and logout are the only routes that answer without login."""
    open_routes = set()
    for method, path in get_routes(app):
        r = client.request(method, concrete(path), json={} if method == "POST" else None)
        if r.status_code != 401:
            open_routes.add((method, path))
    assert open_routes == PUBLIC_ROUTES
    expected_protected = {"/api/reports", "/api/reports/filters", "/api/reports/{report_id}", "/api/activity",
                          "/api/activity/runs", "/api/activity/stream", "/api/auth/me", "/docs", "/openapi.json",
                          "/api/reports/{report_id}/decision", "/api/reports/{report_id}/curation",
                          "/api/reports/{report_id}/classification", "/api/curation/reports",
                          "/api/curation/export", "/api/reports/{report_id}/pdf",
                          "/api/reports/{report_id}/report-pdf"}
    assert expected_protected <= {p for _m, p in get_routes(app)}
