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
from mir.api.cli import hash_password_command
from mir.api.config import BACKUPS_DIR, ApiConfigError, ApiSettings, load_api_settings
from mir.api.database import open_report_db
from mir.api.passwords import hash_password, verify_password
from mir.api.security import COOKIE_NAME, rate_limit_key

ALLOWED_NON_API = {"/docs", "/openapi.json"}
PUBLIC_ROUTES = {("GET", "/api/health"), ("POST", "/api/auth/login"), ("POST", "/api/auth/logout")}
WRITE_ROUTES = {("POST", "/api/auth/login"), ("POST", "/api/auth/logout")}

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
        assert r.json() == {"detail": "請先登入"}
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
    assert r.json() == {"detail": "帳號或密碼錯誤"}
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


def test_forged_forwarded_for_ignored_without_trusted_proxy(client):
    """Addition C: no TRUSTED_PROXIES, so a new fake X-Forwarded-For on every try changes nothing."""
    for i in range(5):
        r = login(client, password="wrong-password-123", headers={"X-Forwarded-For": f"203.0.113.{i}"})
        assert r.status_code == 401
    r = login(client, headers={"X-Forwarded-For": "198.51.100.77"})
    assert r.status_code == 429


def test_forwarded_for_used_only_from_trusted_proxy(mir_db, tmp_path, clock, sleeps):
    settings = make_settings(mir_db, tmp_path, trusted_proxies=(ipaddress.ip_network("10.0.0.0/8"),))
    app = build_app(settings, clock, sleeps)
    with TestClient(app, client=("10.0.0.5", 5000)) as via_proxy:
        for _ in range(5):
            login(via_proxy, password="wrong-password-123", headers={"X-Forwarded-For": "203.0.113.7"})
        assert login(via_proxy, headers={"X-Forwarded-For": "203.0.113.7"}).status_code == 429
        # another real client behind the same proxy is not locked
        assert login(via_proxy, headers={"X-Forwarded-For": "203.0.113.8"}).status_code == 204
    # a connection that is not from the proxy: its header is ignored, its own IP counts
    with TestClient(app, client=("198.51.100.9", 5000)) as direct:
        for i in range(5):
            login(direct, password="wrong-password-123", headers={"X-Forwarded-For": f"203.0.113.{100 + i}"})
        assert login(direct, headers={"X-Forwarded-For": "203.0.113.200"}).status_code == 429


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
            login(c, password="wrong-password-123", headers={"X-Forwarded-For": f"2001:db8::{i + 1:x}"})
        assert login(c, headers={"X-Forwarded-For": "2001:db8::abcd"}).status_code == 429
        assert login(c, headers={"X-Forwarded-For": "2001:db8:1::1"}).status_code == 204   # another /64


def test_global_failures_only_slow_down(mir_db, tmp_path, clock, sleeps):
    """4. (decision 2) 50 failures from all IPs in an hour: every login waits 2 s more, nobody is locked."""
    settings = make_settings(mir_db, tmp_path, trusted_proxies=(ipaddress.ip_network("10.0.0.0/8"),))
    app = build_app(settings, clock, sleeps)
    with TestClient(app, client=("10.0.0.5", 5000)) as c:
        for i in range(50):
            login(c, password="wrong-password-123", headers={"X-Forwarded-For": f"203.0.{i // 4}.{i % 4 + 1}"})
        assert sleeps == []
        assert login(c, headers={"X-Forwarded-For": "198.51.100.1"}).status_code == 204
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
    ({"TRUSTED_PROXIES": "not-an-ip"}, "TRUSTED_PROXIES")])
def test_refuses_bad_settings(env_change, word):
    """8."""
    with pytest.raises(ApiConfigError, match=word):
        load_api_settings({**LOGIN_ENV, **env_change})


def test_settings_defaults_are_safe():
    s = load_api_settings(dict(LOGIN_ENV))
    assert s.cookie_secure is True and s.docs_enabled is True and s.trusted_proxies == ()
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


def test_only_login_and_logout_write(app):
    """27."""
    writes = {(m, p) for m, p in get_routes(app) if m not in ("GET", "HEAD")}
    assert writes == WRITE_ROUTES


def test_auth_db_busy_gives_503(app, client, monkeypatch):
    assert login(client).status_code == 204

    def busy(*_a, **_k):
        raise AuthStoreBusy("auth.db 忙碌：database is locked")
    monkeypatch.setattr(app.state.auth, "get_session", busy)
    r = client.get("/api/auth/me")
    assert r.status_code == 503
    assert r.json() == {"detail": "系統忙碌，請稍後再試"}
    assert any(row.step == "api_error" for row in db.recent_activity(20, engine=app.state.engine))
