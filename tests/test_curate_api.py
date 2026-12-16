"""Tests for the s21 curation API (docs/planning/s21_backend_plan.md, section 9).

Everything runs on temporary SQLite files with a login account generated at
runtime: no real .env, mir.db or data/ is read, nothing goes to the internet,
nothing costs money.
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import io
import ipaddress
import json
import random
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import Session

from mir import curation, db, export
from mir.api import database, routes_curate
from mir.api.app import create_app
from mir.api.cli import migrate_command
from mir.api.config import ApiConfigError, ApiSettings, load_api_settings
from mir.api.database import open_report_db
from mir.api.passwords import hash_password
from mir.api.timefmt import iso_utc
from mir.summarize import reset_summary
from tests.test_api import LEFT_OUT, NOTE_PREFIX, stored_note

NEW_TABLES = {"report_curation", "curation_history"}


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


# ---------- S1: tables and migrate ----------

def make_old_db(path: Path) -> None:
    """A database as it was before s21: reports and activity_log only, with one report."""
    engine = create_engine(sqlite_url(path))
    db.Base.metadata.create_all(engine, tables=[db.Report.__table__, db.ActivityLog.__table__])
    with Session(engine) as session, session.begin():
        session.add(db.Report(id=1, url="https://example.com/old", title="Old report", status="new",
                              created_at=datetime(2026, 11, 1, 10, 0)))
    engine.dispose()


def table_names(path: Path) -> set[str]:
    engine = create_engine(sqlite_url(path))
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def report_rows(path: Path) -> list[tuple]:
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT * FROM reports ORDER BY id").fetchall()
    finally:
        con.close()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_migrate(path: Path, **kwargs) -> tuple[int, str]:
    lines: list[str] = []
    code = migrate_command({"MIR_DB_PATH": str(path)}, out=lines.append, **kwargs)
    return code, "\n".join(lines)


def backups_of(path: Path) -> list[Path]:
    return sorted(path.parent.glob(f"{path.stem}.before-migrate-*.db"))


def test_api_refuses_db_without_curation_tables(tmp_path):
    """1."""
    path = tmp_path / "old.db"
    make_old_db(path)
    with pytest.raises(ApiConfigError, match="migrate"):
        open_report_db(ApiSettings(db_path=path))
    assert not NEW_TABLES & table_names(path)


def test_migrate_creates_tables_with_backup_and_keeps_data(tmp_path):
    """2."""
    path = tmp_path / "old.db"
    make_old_db(path)
    before = report_rows(path)
    code, out = run_migrate(path)
    assert code == 0, out
    assert NEW_TABLES <= table_names(path)
    assert report_rows(path) == before
    [backup] = backups_of(path)
    assert backup.name in out
    assert not NEW_TABLES & table_names(backup)          # the backup is the old structure
    assert report_rows(backup) == before
    engine = db.get_engine(sqlite_url(path))
    [row] = [r for r in db.recent_activity(10, engine=engine) if r.step == "db_migrate"]
    assert "report_curation" in row.reason and backup.name in row.reason and row.status == "ok"
    open_report_db(ApiSettings(db_path=path))            # the API starts now


def test_migrate_twice_does_nothing(tmp_path):
    """3."""
    path = tmp_path / "old.db"
    make_old_db(path)
    assert run_migrate(path)[0] == 0
    code, out = run_migrate(path)
    assert code == 0 and "不需要升級" in out
    assert len(backups_of(path)) == 1


@pytest.mark.parametrize("case", ["missing", "backups_folder", "other_database", "not_sqlite"])
def test_migrate_refuses(case, tmp_path, monkeypatch):
    """4. Exit code 2, nothing created, nothing changed."""
    folder = tmp_path / "backups"
    folder.mkdir()
    monkeypatch.setattr(database, "BACKUPS_DIR", folder)
    path = tmp_path / "target.db"
    if case == "backups_folder":
        path = folder / "snapshot.db"
        make_old_db(path)
    elif case == "other_database":
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE something (id INTEGER)")
        con.commit()
        con.close()
    elif case == "not_sqlite":
        path.write_text("this is not a database " * 100, encoding="utf-8")
    before = digest(path) if path.exists() else None
    files = sorted(p.name for p in path.parent.iterdir())
    code, out = run_migrate(path)
    assert code == 2 and out
    assert (digest(path) if path.exists() else None) == before
    assert sorted(p.name for p in path.parent.iterdir()) == files


def test_migrate_stops_when_backup_fails(tmp_path):
    """5."""
    path = tmp_path / "old.db"
    make_old_db(path)

    def broken(_source, _target):
        raise OSError("disk full")
    code, out = run_migrate(path, backup=broken)
    assert code == 2 and "disk full" in out
    assert not NEW_TABLES & table_names(path)
    assert backups_of(path) == []


def migrate_rows(path: Path) -> list:
    engine = create_engine(sqlite_url(path))
    try:
        with Session(engine) as session:
            return [(r.status, r.error, r.reason) for r in
                    session.query(db.ActivityLog).filter_by(step="db_migrate")]
    finally:
        engine.dispose()


def test_migrate_locked_database_names_the_backup(tmp_path):
    """The backup was made but the upgrade could not get the write lock."""
    path = tmp_path / "old.db"
    make_old_db(path)
    lock = lock_database(path)
    try:
        code, out = run_migrate(path, busy_seconds=0.2)
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    [backup] = backups_of(path)
    assert code == 2 and "升級失敗" in out and "database is locked" in out
    assert str(backup) in out and "資料庫沒有被改" in out
    assert "動態紀錄也寫不進去" in out                      # the lock blocks the activity row too
    assert not NEW_TABLES & table_names(path) and migrate_rows(path) == []
    assert not NEW_TABLES & table_names(backup)
    assert run_migrate(path)[0] == 0                       # works once the lock is gone


@pytest.mark.parametrize("blocked", sorted(NEW_TABLES))
def test_migrate_failure_leaves_nothing_half_done_and_is_logged(tmp_path, blocked):
    """An index with a new table's name makes creating that table fail. Neither table, and no
    other change, may be left behind."""
    path = tmp_path / "old.db"
    make_old_db(path)
    con = sqlite3.connect(path)
    con.execute(f"CREATE INDEX {blocked} ON reports(url)")
    con.execute("ALTER TABLE reports DROP COLUMN category_note")     # an older shape: a column to add too
    con.commit()
    con.close()
    code, out = run_migrate(path)
    assert code == 2 and "升級失敗" in out
    [backup] = backups_of(path)
    assert str(backup) in out
    assert not NEW_TABLES & table_names(path)
    engine = create_engine(sqlite_url(path))
    assert "category_note" not in {c["name"] for c in inspect(engine).get_columns("reports")}
    engine.dispose()
    [(status, error, reason)] = migrate_rows(path)
    assert status == "error" and blocked in error and backup.name in reason


def test_migrate_adds_missing_columns_and_tables_together(tmp_path):
    path = tmp_path / "old.db"
    make_old_db(path)
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE reports DROP COLUMN category_note")
    con.commit()
    con.close()
    code, out = run_migrate(path)
    assert code == 0 and "reports.category_note" in out
    open_report_db(ApiSettings(db_path=path))


# ---------- shared fixtures for the API tests ----------

CSRF = {"X-MIR-Request": "1"}
HISTORY_URL = "/api/reports/{}/curation"


@pytest.fixture(scope="module")
def account() -> dict:
    """A login account made up for this test run; nothing is stored in the repository."""
    password = secrets.token_urlsafe(18)
    return {"username": "user-" + secrets.token_hex(4), "password": password,
            "password_hash": hash_password(password, n=2 ** 10), "pepper": secrets.token_urlsafe(32)}


@pytest.fixture
def mir_db(tmp_path) -> Path:
    path = tmp_path / "mir-curate.db"
    db.init_db(db.get_engine(sqlite_url(path)))
    return path


def make_settings(mir_db: Path, tmp_path: Path, account: dict, **changes) -> ApiSettings:
    base = ApiSettings(admin_username=account["username"], admin_password_hash=account["password_hash"],
                       session_pepper=account["pepper"], cookie_secure=False, db_path=mir_db,
                       auth_db_path=tmp_path / "auth.db")
    return dataclasses.replace(base, **changes)


@pytest.fixture
def make_client(mir_db, tmp_path, account):
    """make_client(**setting changes) -> a logged-in TestClient on the temporary database."""
    opened = []

    def build(*, log_in: bool = True, peer: tuple = ("testclient", 50000), **changes) -> TestClient:
        app = create_app(make_settings(mir_db, tmp_path, account, **changes))
        client = TestClient(app, raise_server_exceptions=False, client=peer)
        client.__enter__()
        opened.append(client)
        if log_in:
            r = client.post("/api/auth/login",
                            json={"username": account["username"], "password": account["password"]})
            assert r.status_code == 204
        return client

    yield build
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()


def add_report(client: TestClient, rid: int, **fields) -> None:
    base = dict(id=rid, url=f"https://example.com/r{rid}", title=f"Report {rid}", status="summarized",
                summary=f"Summary {rid}", summary_basis="full_text", library="Public source",
                category="Market Trend", relevance_level="高", keyword_id="MT-08",
                source_domain="example.com", created_at=datetime(2026, 11, rid, 10, 0))
    base.update(fields)
    with Session(client.app.state.engine) as session, session.begin():
        session.add(db.Report(**base))


def snapshot(path: Path) -> dict:
    """Every row of the three tables a curation write could touch."""
    con = sqlite3.connect(path)
    try:
        return {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                for t in ("reports", "report_curation", "curation_history")}
    finally:
        con.close()


def activity(client: TestClient, *steps: str) -> list:
    """Activity rows of these steps, oldest first."""
    rows = db.recent_activity(100, engine=client.app.state.engine)
    return [r for r in reversed(rows) if r.step in steps]


def history(client: TestClient, rid: int = 1) -> list[dict]:
    r = client.get(HISTORY_URL.format(rid))
    assert r.status_code == 200, r.text
    return r.json()["history"]


# every write route and a body that changes something
WRITE_CASES = [
    pytest.param("/api/reports/1/decision", {"decision": "adopted"}, id="decision"),
    pytest.param("/api/reports/1/classification", {"category": "Competitors"}, id="classification"),
]


# ---------- S2: login and CSRF on every write route ----------

@pytest.mark.parametrize("url, body", WRITE_CASES)
def test_write_needs_login(make_client, mir_db, url, body):
    """6."""
    client = make_client(log_in=False)
    add_report(client, 1)
    before = snapshot(mir_db)
    r = client.put(url, json=body, headers=CSRF)
    assert r.status_code == 401 and r.json() == {"detail": "請先登入", "code": "auth.not_logged_in"}
    assert snapshot(mir_db) == before


@pytest.mark.parametrize("url, body", WRITE_CASES)
@pytest.mark.parametrize("headers", [
    {},                                                      # no CSRF header
    {"Origin": "https://evil.example"},
    {**CSRF, "Origin": "https://evil.example"},
    {**CSRF, "Referer": "https://evil.example/page"},
])
def test_write_login_is_checked_before_cross_site_checks(make_client, mir_db, url, body, headers):
    """6. Someone not logged in learns nothing but "log in": 401, never 403."""
    client = make_client(log_in=False)
    add_report(client, 1)
    before = snapshot(mir_db)
    r = client.put(url, json=body, headers=headers)
    assert r.status_code == 401 and r.json() == {"detail": "請先登入", "code": "auth.not_logged_in"}
    assert snapshot(mir_db) == before


@pytest.mark.parametrize("url, body", WRITE_CASES)
@pytest.mark.parametrize("headers", [{}, {"X-MIR-Request": "0"}, {"X-MIR-Request": "true"}])
def test_write_without_custom_header_rejected(client, mir_db, url, body, headers, capsys):
    """7."""
    add_report(client, 1)
    before = snapshot(mir_db)
    r = client.put(url, json=body, headers=headers)
    assert r.status_code == 403 and r.json() == {"detail": "缺少安全標頭，請從儀表板操作", "code": "request.missing_csrf"}
    assert snapshot(mir_db) == before
    assert url in capsys.readouterr().err                 # never silent


@pytest.mark.parametrize("url, body", WRITE_CASES)
@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Origin": "http://other.testserver"},                   # a sibling subdomain
    {"Origin": "http://testserver:9999"},
    {"Origin": "http://testserver@evil.example"},
    {"Origin": "null"},
    {"Origin": ""},
    {"Origin": "http://[broken"},
    {"Referer": "https://evil.example/page"},
])
def test_write_wrong_origin_rejected(client, mir_db, url, body, headers):
    """8."""
    add_report(client, 1)
    before = snapshot(mir_db)
    r = client.put(url, json=body, headers={**CSRF, **headers})
    assert r.status_code == 403 and r.json() == {"detail": "請求來源不符，已拒絕", "code": "request.bad_origin"}
    assert snapshot(mir_db) == before


@pytest.mark.parametrize("url, body", WRITE_CASES)
@pytest.mark.parametrize("headers", [
    {"Origin": "http://testserver"},
    {"Origin": "https://testserver"},                        # a proxy may terminate https
    {"Origin": "http://testserver:80"},
    {"Origin": "https://mir.example.com"},                   # listed in MIR_ALLOWED_ORIGINS
    {"Referer": "http://testserver/curate"},
    {},
])
def test_write_allowed_origins(make_client, url, body, headers):
    """9."""
    client = make_client(allowed_origins=("https://mir.example.com",))
    add_report(client, 1)
    r = client.put(url, json=body, headers={**CSRF, **headers})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("url, body", WRITE_CASES)
@pytest.mark.parametrize("peer, headers, status", [
    ("10.0.0.5", {"Origin": "https://mir.example.com"}, 403),      # X-Forwarded-Host is never read,
    ("10.0.0.5", {"Referer": "https://mir.example.com/curate"}, 403),   # not even from a trusted proxy
    ("10.0.0.5", {"Origin": "http://testserver"}, 200),            # Host decides
    ("10.0.0.5", {"Origin": "https://evil.example"}, 403),
    ("198.51.100.9", {"Origin": "https://mir.example.com"}, 403),
    ("198.51.100.9", {"Origin": "http://testserver"}, 200),
])
def test_write_ignores_forwarded_host(make_client, url, body, peer, headers, status):
    client = make_client(peer=(peer, 5000), trusted_proxies=(ipaddress.ip_network("10.0.0.0/8"),))
    add_report(client, 1)
    r = client.put(url, json=body, headers={**CSRF, "X-Forwarded-Host": "mir.example.com", **headers})
    assert r.status_code == status, r.text


def settings_env(account: dict, **extra) -> dict:
    return {"MIR_ADMIN_USERNAME": account["username"], "MIR_ADMIN_PASSWORD_HASH": account["password_hash"],
            "MIR_SESSION_PEPPER": account["pepper"], **extra}


def test_allowed_origins_setting(account):
    env = settings_env(account, MIR_ALLOWED_ORIGINS=" https://MIR.example.com:443/ , http://127.0.0.1:5173")
    assert load_api_settings(env).allowed_origins == ("https://mir.example.com", "http://127.0.0.1:5173")
    assert load_api_settings(settings_env(account)).allowed_origins == ()
    old_name = settings_env(account, ALLOWED_ORIGINS="https://mir.example.com")   # renamed, no alias
    assert load_api_settings(old_name).allowed_origins == ()


@pytest.mark.parametrize("value", ["*", "https://*.example.com", "mir.example.com", "ftp://mir.example.com",
                                   "https://mir.example.com/app", "https://user@mir.example.com",
                                   "https://mir.example.com?x=1", "https://", "null"])
def test_allowed_origins_setting_rejects_bad_values(account, value):
    """10."""
    with pytest.raises(ApiConfigError, match="MIR_ALLOWED_ORIGINS"):
        load_api_settings(settings_env(account, MIR_ALLOWED_ORIGINS=value))


@pytest.mark.parametrize("url, body", WRITE_CASES)
@pytest.mark.parametrize("content_type", ["application/x-www-form-urlencoded", "text/plain"])
def test_write_needs_json(client, mir_db, url, body, content_type):
    """11."""
    add_report(client, 1)
    before = snapshot(mir_db)
    r = client.put(url, content=json.dumps(body), headers={**CSRF, "Content-Type": content_type})
    assert r.status_code == 415
    assert snapshot(mir_db) == before


# ---------- S2: decision ----------

def decide(client: TestClient, value: str, rid: int = 1):
    return client.put(f"/api/reports/{rid}/decision", json={"decision": value}, headers=CSRF)


def test_decision_adopt_reject_undecided(client, mir_db, account):
    """12. All three; reports (including status) is never touched."""
    add_report(client, 1, subcategory="IT/OT Convergence")
    reports_before = report_rows(mir_db)
    for value in ("adopted", "rejected", "undecided"):
        r = decide(client, value)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["changed"] is True and body["warnings"] == []
        state = body["curation"]
        assert state["decided_at"].endswith("Z") and state["updated_at"].endswith("Z")
        assert {k: v for k, v in state.items() if k not in ("decided_at", "updated_at")} == {
            "report_id": 1, "decision": value, "decided_by": account["username"],
            "library": {"value": "Public source", "auto": "Public source", "user": None},
            "category": {"value": "Market Trend", "auto": "Market Trend", "user": None},
            "content_type": {"value": None, "auto": None, "user": None},
            "report_access": {"value": None, "auto": None, "user": None}, "skip_download": False,
            "subcategory_auto": "IT/OT Convergence", "internal_only": False}
        assert client.get(HISTORY_URL.format(1)).json()["curation"] == state
    assert report_rows(mir_db) == reports_before


def test_state_before_any_decision(client):
    add_report(client, 1, library=None, category=None, summary=None, status="new")
    r = client.get(HISTORY_URL.format(1))
    assert r.status_code == 200
    assert r.json() == {"history": [], "curation": {
        "report_id": 1, "decision": "undecided", "decided_by": None, "decided_at": None,
        "library": {"value": None, "auto": None, "user": None},
        "category": {"value": None, "auto": None, "user": None},
        "content_type": {"value": None, "auto": None, "user": None},
        "report_access": {"value": None, "auto": None, "user": None}, "skip_download": False,
        "subcategory_auto": None, "internal_only": False, "updated_at": None}}


@pytest.mark.parametrize("raw", ['{"decision": "maybe"}', '{"decision": null}', '{"decision": 1}', "{}",
                                 '{"decision": "adopted", "note": "x"}', "[]", ""])
def test_decision_invalid_values(client, mir_db, raw):
    """13."""
    add_report(client, 1)
    before = snapshot(mir_db)
    r = client.put("/api/reports/1/decision", content=raw.encode("utf-8"),
                   headers={**CSRF, "Content-Type": "application/json"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"].startswith("參數錯誤")
    assert snapshot(mir_db) == before


@pytest.mark.parametrize("rid", ["0", "-1", "abc", str(2 ** 63), "9" * 40])
def test_bad_report_ids_are_422(client, rid):
    """13."""
    assert client.put(f"/api/reports/{rid}/decision", json={"decision": "adopted"},
                      headers=CSRF).status_code == 422
    assert classify(client, {"category": "Competitors"}, rid).status_code == 422
    assert client.get(HISTORY_URL.format(rid)).status_code == 422


MAX_ID = 9223372036854775807                 # the largest number SQLite can hold
ID_ROUTES = [("GET", "/api/reports/{report_id}"),
             ("PUT", "/api/reports/{report_id}/decision"),
             ("PUT", "/api/reports/{report_id}/classification"),
             ("GET", "/api/reports/{report_id}/curation"),
             ("PUT", "/api/reports/{report_id}/english"),
             ("PUT", "/api/reports/{report_id}/newsletter-use"),
             ("GET", "/api/reports/{report_id}/pdf")]
NOT_FOUND_BELOW_ONE = {"/api/reports/{report_id}", "/api/reports/{report_id}/pdf"}   # the read routes say 404
ID_BODIES = {"decision": {"decision": "adopted"}, "classification": {"category": "Competitors"}, "english": {},
             "newsletter-use": {"returned": True}}
# a route with an id whose answers differ from the ones above (a multipart body): its bound tests are in
# test_full_report_c_upload.py (the PDF upload to a report)
ID_ROUTES_TESTED_ELSEWHERE = [("POST", "/api/reports/{report_id}/report-pdf")]


def call_with_id(client, method: str, path: str, rid):
    url = path.replace("{report_id}", str(rid))
    if method == "GET":
        return client.get(url)
    return client.put(url, json=ID_BODIES[url.rsplit("/", 1)[-1]], headers=CSRF)


def test_every_api_route_with_an_id_in_its_path_is_listed(client):
    """A new route with an id has to be added to ID_ROUTES, so the bound tests cover it (or, when its answers
    are of another kind, to ID_ROUTES_TESTED_ELSEWHERE with bound tests of its own).
    The newsletter routes take a reader key (sales, rd, pm, ceo), not a number; they are tested in
    test_newsletter_api.py (unknown key -> 404)."""
    found = {(method, route.path) for route in client.app.routes
             if getattr(route, "path", "").startswith("/api/") and "{" in route.path
             and "{reader_key}" not in route.path
             for method in route.methods if method != "HEAD"}
    assert found == set(ID_ROUTES) | set(ID_ROUTES_TESTED_ELSEWHERE)


# every other input named like an id; the number ones have their bound tests in test_api.py
OTHER_NUMBER_IDS = {("/api/activity", "query", "before_id"),                  # 1..MAX_ID
                    ("/api/activity/stream", "query", "after_id"),            # 0..MAX_ID
                    ("/api/activity/stream", "header", "last_event_id")}      # 0..MAX_ID, else ignored
TEXT_IDS = {("/api/activity", "query", "run_id"), ("/api/activity", "query", "keyword_id"),
            ("/api/activity/stream", "query", "run_id")}                      # never converted to numbers


def test_every_input_named_like_an_id_is_listed(client):
    """Path, query and header inputs of every API route. A new one has to be added here (and a
    number needs the shared bound in mir.api.ids and a test)."""
    def inputs(dependant):
        for where in ("path", "query", "header", "cookie"):
            yield from ((where, p.name) for p in getattr(dependant, where + "_params"))
        for sub in dependant.dependencies:
            yield from inputs(sub)

    found = {(route.path, where, name)
             for route in client.app.routes
             if getattr(route, "path", "").startswith("/api/") and hasattr(route, "dependant")
             for where, name in inputs(route.dependant) if name == "id" or name.endswith("_id")}
    path_ids = {(path, "path", "report_id") for _method, path in ID_ROUTES + ID_ROUTES_TESTED_ELSEWHERE}
    assert found == path_ids | OTHER_NUMBER_IDS | TEXT_IDS


@pytest.mark.parametrize("method, path", ID_ROUTES)
@pytest.mark.parametrize("rid", [MAX_ID + 1, 10 ** 30, "9" * 5000], ids=["max+1", "31 digits", "5000 digits"])
def test_id_above_the_sqlite_maximum_is_422(client, mir_db, method, path, rid):
    add_report(client, 1)
    before = snapshot(mir_db)
    r = call_with_id(client, method, path, rid)
    assert r.status_code == 422, r.text
    assert r.json()["detail"].startswith("參數錯誤：report_id：")
    assert snapshot(mir_db) == before and activity(client, "api_error") == []


@pytest.mark.parametrize("method, path", ID_ROUTES)
@pytest.mark.parametrize("rid", [999, MAX_ID])
def test_id_in_range_but_missing_is_404(client, method, path, rid):
    r = call_with_id(client, method, path, rid)
    assert r.status_code == 404 and r.json() == {"detail": "找不到這篇報告", "code": "report.not_found"}


@pytest.mark.parametrize("method, path", ID_ROUTES)
def test_valid_id_still_works(client, method, path):
    add_report(client, 1)
    r = call_with_id(client, method, path, 1)
    if path.endswith("/english"):     # found; the test report has no readers, so no AI call is made
        assert r.status_code == 409 and "不完整" in r.json()["detail"], r.text
    elif path.endswith("/pdf"):       # found; the test report has no saved PDF
        assert r.status_code == 404 and r.json()["code"] == "report.pdf_not_found", r.text
    else:
        assert r.status_code == 200


@pytest.mark.parametrize("method, path", ID_ROUTES)
@pytest.mark.parametrize("rid", [0, -1, -MAX_ID - 2, -10 ** 30], ids=["0", "-1", "below sqlite", "-31 digits"])
def test_id_below_one_keeps_each_routes_answer(client, method, path, rid):
    """Unchanged: the report detail (and the saved PDF) says 404 (not found), the curation routes say 422."""
    r = call_with_id(client, method, path, rid)
    assert r.status_code == (404 if path in NOT_FOUND_BELOW_ONE else 422), r.text
    assert activity(client, "api_error") == []


@pytest.mark.parametrize("method, path", ID_ROUTES)
def test_id_bound_is_checked_after_login(make_client, method, path):
    r = call_with_id(make_client(log_in=False), method, path, MAX_ID + 1)
    assert r.status_code == 401


def test_unknown_report_404(client, mir_db):
    """14."""
    before = snapshot(mir_db)
    for r in (decide(client, "adopted", 999), decide(client, "undecided", 999),
              classify(client, {"category": "Competitors"}, 999), classify(client, {"library": None}, 999),
              client.get(HISTORY_URL.format(999))):
        assert r.status_code == 404 and r.json() == {"detail": "找不到這篇報告", "code": "report.not_found"}
    assert snapshot(mir_db) == before


def test_adopt_excluded_report_409(client, mir_db):
    """15."""
    add_report(client, 1, status="excluded", summary=None)
    before = snapshot(mir_db)
    r = decide(client, "adopted")
    assert r.status_code == 409 and r.json() == {"detail": "這篇已被系統排除，不能採用", "code": "curate.excluded_cannot_adopt"}
    assert snapshot(mir_db) == before
    assert decide(client, "rejected").status_code == 200
    assert decide(client, "undecided").status_code == 200


@pytest.mark.parametrize("fields", [
    {"duplicate_of": 2}, {"content_insufficient": True}, {"summary": None, "status": "new"},
    {"summary_check": "needs_review"},
])
def test_flagged_reports_can_be_adopted(client, fields):
    add_report(client, 1, **fields)
    assert decide(client, "adopted").status_code == 200


# ---------- S3: classification ----------

def classify(client: TestClient, body: dict, rid: int | str = 1):
    return client.put(f"/api/reports/{rid}/classification", json=body, headers=CSRF)


def pair(value, auto, user) -> dict:
    return {"value": value, "auto": auto, "user": user}


def test_classification_override_and_effective_value(client, mir_db):
    """16. reports keeps the automatic values; the effective value is the client's."""
    add_report(client, 1, subcategory="IT/OT Convergence")
    reports_before = report_rows(mir_db)
    r = classify(client, {"category": "Competitors"})
    assert r.status_code == 200, r.text
    state = r.json()["curation"]
    assert r.json()["changed"] is True and r.json()["warnings"] == []
    assert state["category"] == pair("Competitors", "Market Trend", "Competitors")
    assert state["library"] == pair("Public source", "Public source", None)
    assert state["subcategory_auto"] == "IT/OT Convergence"
    assert state["updated_at"].endswith("Z")
    # classifying is not deciding
    assert (state["decision"], state["decided_by"], state["decided_at"]) == ("undecided", None, None)
    state = classify(client, {"library": "Internal Insight"}).json()["curation"]
    assert state["library"] == pair("Internal Insight", "Public source", "Internal Insight")
    assert state["category"] == pair("Competitors", "Market Trend", "Competitors")
    assert report_rows(mir_db) == reports_before


def test_classification_same_as_automatic_is_kept(client):
    """A value equal to the automatic one is stored: the client confirmed it."""
    add_report(client, 1)
    r = classify(client, {"category": "Market Trend"})
    assert r.json()["changed"] is True
    assert r.json()["curation"]["category"] == pair("Market Trend", "Market Trend", "Market Trend")


def test_classification_of_unclassified_report(client):
    add_report(client, 1, library=None, category=None, summary=None, status="new")
    state = classify(client, {"category": "Technology"}).json()["curation"]
    assert state["category"] == pair("Technology", None, "Technology")
    assert state["library"] == pair(None, None, None)


def test_classification_revert_to_auto(client):
    """17. null reverts; a field that is left out stays."""
    add_report(client, 1)
    classify(client, {"library": "Internal Insight", "category": "Exhibition"})
    state = classify(client, {"category": None}).json()["curation"]
    assert state["category"] == pair("Market Trend", "Market Trend", None)
    assert state["library"] == pair("Internal Insight", "Public source", "Internal Insight")
    state = classify(client, {"library": None, "category": None}).json()["curation"]
    assert state["library"] == pair("Public source", "Public source", None)
    assert [(x["field"], x["old_value"], x["new_value"]) for x in history(client)] == [
        ("library", "Internal Insight", None), ("category", "Exhibition", None),
        ("category", None, "Exhibition"), ("library", None, "Internal Insight")]


@pytest.mark.parametrize("raw", [
    '{"category": "Sales"}', '{"category": "market trend"}', '{"category": ""}', '{"category": "../.."}',
    '{"library": "Private"}', '{"library": 1}', '{"category": ["Competitors"]}',
    '{"subcategory": "IT/OT Convergence"}', '{"category": "Competitors", "subcategory": "x"}',
    '{"decision": "adopted"}', "{}", "[]", "",
])
def test_classification_invalid_values(client, mir_db, raw):
    """18."""
    add_report(client, 1)
    before = snapshot(mir_db)
    r = client.put("/api/reports/1/classification", content=raw.encode("utf-8"),
                   headers={**CSRF, "Content-Type": "application/json"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"].startswith("參數錯誤")
    assert snapshot(mir_db) == before


def test_override_survives_pipeline_changes(client):
    """19. The pipeline rewrites only reports, so the client's choices stay."""
    add_report(client, 1)
    decide(client, "adopted")
    classify(client, {"category": "Competitors"})
    engine = client.app.state.engine
    with Session(engine) as session, session.begin():
        session.get(db.Report, 1).category = "Technology"        # as a re-classification would
    state = client.get(HISTORY_URL.format(1)).json()["curation"]
    assert state["category"] == pair("Competitors", "Technology", "Competitors")
    assert reset_summary([1], engine=engine) == 1                 # the real step: clears the auto values
    state = client.get(HISTORY_URL.format(1)).json()["curation"]
    assert state["decision"] == "adopted"
    assert state["category"] == pair("Competitors", None, "Competitors")
    assert state["library"] == pair(None, None, None)


def test_internal_only_cannot_move_to_public(client, mir_db):
    """20."""
    add_report(client, 1, internal_only=True, library="Internal Insight")
    before = snapshot(mir_db)
    r = classify(client, {"library": "Public source", "category": "Technology"})
    assert r.status_code == 409 and r.json() == {"detail": "這是僅限內部使用的文件，不能移到 Public source", "code": "curate.internal_only"}
    assert snapshot(mir_db) == before                             # nothing half saved
    r = classify(client, {"category": "Technology"})
    assert r.status_code == 200 and r.json()["curation"]["internal_only"] is True
    assert classify(client, {"library": "Internal Insight"}).status_code == 200


@pytest.mark.parametrize("auto", ["Public source", None, "Internal Insight"])
def test_internal_only_is_never_in_public_source(client, mir_db, auto):
    """An internal-only report is in Internal Insight whatever the automatic value says. The
    stored automatic value is not changed, and reverting the client's choice stays safe."""
    add_report(client, 1, title="internal", internal_only=True, library=auto)
    state = client.get("/api/reports/1/curation").json()["curation"]
    assert state["library"] == pair("Internal Insight", auto, None)
    assert classify(client, {"library": "Internal Insight"}).status_code == 200
    r = classify(client, {"library": None})
    assert r.status_code == 200 and r.json()["curation"]["library"] == pair("Internal Insight", auto, None)
    assert "library: Internal Insight -> auto (effective: Internal Insight)" in activity(client, "curate_classify")[-1].reason
    adopt(client, 1)
    assert ids(curation_list(client, library="Internal Insight")) == [1]
    assert ids(curation_list(client, library="Public source")) == []
    assert curation_list(client)["items"][0]["curation"]["library"]["value"] == "Internal Insight"
    archive = export_zip(client)
    assert sorted(archive.namelist()) == ["Internal Insight/Market Trend/0001_internal.md", "metadata.csv"]
    texts = zip_texts(archive)
    assert "- 文件庫：Internal Insight" in md_of(texts, 1)
    assert (csv_rows(texts)[1]["文件庫"], csv_rows(texts)[1]["分類方式"]) == ("Internal Insight", "自動")
    with Session(client.app.state.engine) as session:
        assert session.get(db.Report, 1).library == auto


FORCED_METHOD = "強制（僅限內部）"


@pytest.mark.parametrize("internal, chosen, method", [
    # the client's library was overridden: the export must not call it their choice
    (True, {"library": "Public source"}, FORCED_METHOD),
    (True, {"library": "Public source", "category": "Technology"}, FORCED_METHOD + "；子資料夾人工"),
    # nothing of the client's library was overridden
    (True, {"library": "Internal Insight"}, "人工"),
    (True, {"category": "Technology"}, "人工"),
    (True, {}, "自動"),
    (False, {"library": "Public source"}, "人工"),
])
def test_export_says_when_the_library_is_forced(client, internal, chosen, method):
    add_report(client, 1, title="m")
    adopt(client, 1)
    if chosen:
        assert classify(client, chosen).status_code == 200     # chosen before it became internal-only
    set_report(client, 1, internal_only=internal)
    texts = zip_texts(export_zip(client))
    row = csv_rows(texts)[1]
    assert row["分類方式"] == method
    library = "Internal Insight" if internal else "Public source"
    assert row["文件庫"] == library and f"- 文件庫：{library}" in md_of(texts, 1)
    assert "人工" not in md_of(texts, 1)                        # the .md does not state how it was filed


def test_internal_only_overrides_an_older_public_choice(client):
    """A report marked internal-only after the client chose Public source still stays internal."""
    add_report(client, 1, title="later")
    adopt(client, 1)
    assert classify(client, {"library": "Public source"}).status_code == 200
    set_report(client, 1, internal_only=True)
    state = client.get("/api/reports/1/curation").json()["curation"]
    assert state["library"] == pair("Internal Insight", "Public source", "Public source")
    assert ids(curation_list(client, library="Public source")) == []
    assert ids(curation_list(client, library="Internal Insight")) == [1]
    assert "Internal Insight/Market Trend/0001_later.md" in export_zip(client).namelist()


# ---------- S4: curation list, old read API ----------

LIST_URL = "/api/curation/reports"


def curation_list(client: TestClient, **params) -> dict:
    r = client.get(LIST_URL, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def ids(body: dict) -> list[int]:
    return [item["id"] for item in body["items"]]


READERS_JSON = json.dumps([{"reader": "PM", "score": 3, "reason": "規格比較"},
                           {"reader": "業務", "score": 1, "reason": "僅供參考"}], ensure_ascii=False)


def test_curation_list_needs_login_and_has_readers_and_state(make_client):
    """28."""
    client = make_client(log_in=False)
    add_report(client, 1)
    assert client.get(LIST_URL).status_code == 401
    client = make_client()
    add_report(client, 2, readers=READERS_JSON, primary_reader="PM", extracted_text="FULL-TEXT-MARKER")
    add_report(client, 3, readers="{broken")
    decide(client, "adopted", 2)
    classify(client, {"category": "Technology"}, 2)
    body = curation_list(client)
    assert ids(body) == [3, 2, 1]                                  # newest found first
    assert (body["page"], body["page_size"], body["total"], body["adopted_total"]) == (1, 20, 3, 1)
    broken, adopted, untouched = body["items"]
    old = {item["id"]: item for item in client.get("/api/reports").json()["items"]}
    assert {k: adopted[k] for k in old[2]} == old[2]               # same fields as the old list
    assert set(adopted) == set(old[2]) | {"readers", "curation", "warnings", "warning_codes", "newsletter_used"}
    assert adopted["category"] == "Market Trend"                   # still the automatic value
    assert adopted["curation"] == client.get(HISTORY_URL.format(2)).json()["curation"]
    assert adopted["readers"] == json.loads(READERS_JSON) and adopted["warnings"] == []
    assert untouched["curation"]["decision"] == "undecided" and untouched["readers"] == []
    assert broken["readers"] == [] and any("readers" in w for w in broken["warnings"])
    assert "FULL-TEXT-MARKER" not in client.get(LIST_URL).text


@pytest.mark.parametrize("raw", ['{"reader": "PM"}', '["PM"]', '[null]'])
def test_curation_list_bad_readers_shape(client, raw):
    add_report(client, 1, readers=raw)
    item = curation_list(client)["items"][0]
    assert item["readers"] == [] and any("readers" in w for w in item["warnings"])


def test_curation_list_filters_use_effective_values(client):
    """29."""
    add_report(client, 1)                                          # Public source / Market Trend
    add_report(client, 2)
    add_report(client, 3, library="Internal Insight", category="Competitors")
    classify(client, {"category": "Competitors", "library": "Internal Insight"}, 2)
    decide(client, "adopted", 1)
    decide(client, "rejected", 3)
    assert ids(curation_list(client, category="Competitors")) == [3, 2]
    assert ids(curation_list(client, category="Market Trend")) == [1]
    assert ids(curation_list(client, library="Internal Insight")) == [3, 2]
    assert ids(curation_list(client, library="Public source")) == [1]
    assert ids(curation_list(client, decision="adopted")) == [1]
    assert ids(curation_list(client, decision="rejected")) == [3]
    assert ids(curation_list(client, decision="undecided")) == [2]  # classified but not decided
    both = curation_list(client, category="Competitors", decision="undecided")
    assert ids(both) == [2] and both["total"] == 1 and both["adopted_total"] == 1


def test_curation_list_takes_the_old_filters(client):
    """The shared filters behave the same on both lists."""
    add_report(client, 1, keyword_id="MT-01", topic_ids="MT-01, TE-02", source_domain="www.a.example",
               relevance_level="高", primary_reader="PM", published_at=date(2026, 10, 1))
    add_report(client, 2, keyword_id="CP-02", source_domain="b.example", relevance_level="低",
               primary_reader="業務", published_at=date(2026, 11, 1), summary=None, status="new")
    for params in ({"topic": "TE-02"}, {"source": "a.example"}, {"relevance": ["高", "中"]},
                   {"primary_reader": "業務"}, {"date_from": "2026-10-15"}, {"date_to": "2026-10-15"},
                   {"date_field": "found", "date_from": "2026-11-02", "date_to": "2026-11-02"},
                   {"summarized": "true"}, {"summarized": "false"}):
        old = client.get("/api/reports", params=params).json()
        new = curation_list(client, **params)
        assert ids(new) == ids(old) and new["total"] == old["total"] == 1, params


def test_curation_list_hides_flagged_but_keeps_adopted(client):
    """30. Everything that would be exported must be visible."""
    add_report(client, 1)
    add_report(client, 2, duplicate_of=1)
    add_report(client, 3, content_insufficient=True)
    add_report(client, 4)
    add_report(client, 5, status="excluded")
    decide(client, "adopted", 2)
    decide(client, "adopted", 4)
    engine = client.app.state.engine
    with Session(engine) as session, session.begin():
        session.get(db.Report, 4).status = "excluded"              # excluded after it was adopted
    decide(client, "rejected", 3)
    body = curation_list(client)
    assert ids(body) == [4, 2, 1] and body["total"] == 3 and body["adopted_total"] == 2
    assert ids(curation_list(client, include_hidden="true")) == [5, 4, 3, 2, 1]
    filtered = curation_list(client, decision="rejected")
    assert ids(filtered) == [] and filtered["adopted_total"] == 2   # filters never change the total


@pytest.mark.parametrize("params", [
    {"library": "Private"}, {"decision": "maybe"}, {"category": "Sales"}, {"relevance": "x"},
    {"topic": "../.."}, {"date_from": "2026-13-01"}, {"date_from": "2026-11-02", "date_to": "2026-11-01"},
    {"page": "0"}, {"page_size": "101"},
])
def test_curation_list_bad_params_and_paging(client, params):
    """31."""
    r = client.get(LIST_URL, params=params)
    assert r.status_code == 422 and r.json()["detail"].startswith("參數錯誤")


def test_curation_list_paging(client):
    """31."""
    for rid in range(1, 6):
        add_report(client, rid)
    body = curation_list(client, page=2, page_size=2)
    assert ids(body) == [3, 2] and (body["page"], body["page_size"], body["total"]) == (2, 2, 5)
    assert ids(curation_list(client, page=9)) == []


def test_existing_read_api_unchanged_by_curation(client):
    """46."""
    add_report(client, 1, readers=READERS_JSON, primary_reader="PM")
    add_report(client, 2, duplicate_of=1)
    urls = ["/api/reports", "/api/reports?include_hidden=true", "/api/reports?category=Market+Trend",
            "/api/reports/filters", "/api/reports/1", "/api/reports/2"]
    before = [client.get(url).json() for url in urls]
    for rid in (1, 2):
        decide(client, "adopted", rid)
        classify(client, {"library": "Internal Insight", "category": "Exhibition"}, rid)
    after = [client.get(url).json() for url in urls]
    for url, a, b in zip(urls, before, after, strict=True):
        a.pop("warning", None), b.pop("warning", None)
        assert a == b, url


# ---------- S5: export building blocks ----------

FORBIDDEN_IN_NAMES = set('<>:"/\\|?*')


@pytest.mark.parametrize("title, expected", [
    ("../../etc/passwd", "etc passwd"),
    ("..\\..\\windows\\system32", "windows system32"),
    ("/etc/passwd", "etc passwd"),
    ("C:\\x", "C x"),
    ("a\x00b", "ab"),
    ("a\x07\x1bb\x7f", "ab"),
    ("a\nb\tc\r\nd", "a b c d"),
    ("abc\u202egpj.exe", "abcgpj.exe"),                 # right-to-left override
    ("zero\u200bwidth\ufeff", "zerowidth"),
    ("lone\ud800surrogate", "lonesurrogate"),
    ("CON", "_CON"),
    ("con.txt", "_con.txt"),
    ("aux", "_aux"),
    ("Nul .log", "_Nul .log"),
    ("COM1", "_COM1"),
    ("COM\u00b9", "_COM\u00b9"),
    ("LPT9.report", "_LPT9.report"),
    ("CONSOLE", "CONSOLE"),
    (".hidden", "hidden"),
    ("name. . .", "name"),
    ('a<b>c:d"e|f?g*h', "a b c d e f g h"),
    ("a" * 300, "a" * 80),
    ("長" * 300, "長" * 40),                              # 3 bytes each: the 120-byte limit
    ("\U0001F600" * 100, "\U0001F600" * 30),             # 4 bytes each
    ("a" * 79 + ". tail", "a" * 79),                     # no trailing dot or space after the cut
    ("e\u0301cole", "\u00e9cole"),                       # NFC
    ("", "report"),
    ("... ", "report"),
    (None, "report"),
    ("工業乙太網路交換器市場報告 2026（日本語・全角：版）", "工業乙太網路交換器市場報告 2026（日本語・全角：版）"),
])
def test_safe_filename(title, expected):
    """39."""
    name = export.safe_title(title)
    assert name == expected
    assert not FORBIDDEN_IN_NAMES & set(name)
    assert all(unicodedata.category(ch)[0] != "C" for ch in name)
    assert name == name.strip(". ") and len(name) <= 80 and len(name.encode("utf-8")) <= 120
    assert export.safe_filename(7, title) == f"0007_{expected}.md"


def test_safe_filename_keeps_long_reserved_name_within_limits():
    name = export.safe_title("CON." + "x" * 200)
    assert name.startswith("_CON.") and len(name) == 80
    assert export.safe_filename(123456, "a") == "123456_a.md"


@pytest.mark.parametrize("segment", ["", ".", "..", "a/b", "a\\b", "a\x00b"])
def test_unsafe_zip_segment_is_refused(segment):
    with pytest.raises(export.ExportError):
        export.check_segment(segment)


@pytest.mark.parametrize("url", [
    None, "", "javascript:alert(1)", "JavaScript:alert(1)", "data:text/html,x", "file:///etc/passwd",
    "ftp://example.com/a", "//example.com/a", "example.com/a", "http://", "https://exa mple.com/",
    "https://example.com/a\nb", "https://example.com/\u202ea", "http://[broken",
])
def test_unsafe_url_is_dropped(url):
    assert export.safe_url(url) is None


def test_safe_url_keeps_web_links():
    assert export.safe_url(" https://Example.com/a?b=1&c=2#d ") == "https://Example.com/a?b=1&c=2#d"
    assert export.safe_url('http://example.com/<x>"y`') == "http://example.com/%3Cx%3E%22y%60"


@pytest.mark.parametrize("value, expected", [
    ("=1+1", "'=1+1"), ("+1", "'+1"), ("-1", "'-1"), ("@x", "'@x"), ("\tx", "'\tx"), ("\nx", "'\nx"),
    ("\rx", "'\rx"), ("  =1", "'  =1"), ("\u3000=1", "'\u3000=1"), (" \t text", "' \t text"),
    ("normal = text", "normal = text"), ("", ""), ("  spaced", "  spaced"), (7, "7"), (None, ""),
])
def test_csv_cell(value, expected):
    assert export.csv_cell(value) == expected


def test_markdown_escaping():
    assert export.escape_line("a <script>x</script> [y](z) &lt;\nnext") == (
        "a &lt;script&gt;x&lt;/script&gt; &#91;y&#93;(z) &amp;lt; next")
    assert export.escape_block("# heading\n  - item\n===\n```\n~~~\ntext # not a heading\n\n> quote") == (
        "\\# heading\n\\- item\n\\===\n\\```\n\\~~~\ntext # not a heading\n\n&gt; quote")


def test_clip_quote_keeps_the_number_in_view():
    short = "Revenue was US$1.2 billion."
    assert export.clip_quote(short, "US$1.2 billion") == short
    long = "x" * 900 + " reached US$5 million in 2025 " + "y" * 900
    clipped = export.clip_quote(long, "US$5 million")
    assert "US$5 million" in clipped and len(clipped) == 602 and clipped[0] == clipped[-1] == "…"
    reworded = export.clip_quote("z" * 900 + " 營收 1,250 億元 " + "w" * 900, "NT$ 1,250 億元")
    assert "1,250" in reworded                          # value not written the same way: find its digits


@pytest.mark.parametrize("written, value", [
    ("１２億元", "12億元"),                              # full-width digits, half-width stored value
    ("１，２５０億元", "1,250億元"),                     # full-width comma
    ("１２％", "12%"),
    ("**12**億元", "12億元"),                            # Markdown bold in the quote
    ("US$　５　million", "US$ 5 million"),               # ideographic spaces
    ("62443–4–1", "62443-4-1"),                          # en dash
    ("營收 １２ 億", "NT$12億"),                          # reworded: only the digits match
])
def test_clip_quote_finds_a_number_written_differently(written, value):
    # "…" and "㎞" become longer after NFKC, so positions must be mapped back to the original
    quote = "…㎞" * 450 + " " + written + " " + "尾" * 900
    clipped = export.clip_quote(quote, value)
    assert written in clipped and len(clipped) == 602 and clipped.strip("…㎞") != ""
    assert clipped[1:-1] in quote                        # the original characters, not the normalized ones


def test_clip_quote_digits_do_not_match_inside_another_number():
    quote = "In 2025, 1.5 and 15 were seen. " + "x" * 900 + " share rose by 5 percent " + "y" * 900
    assert "rose by 5 percent" in export.clip_quote(quote, "5%")


@pytest.mark.parametrize("value, quote", [
    # the first "5" is not the number the value is about
    ("US$5 billion", "Phase 5 of the plan. " + "x" * 900 + " worth 5 billion dollars " + "y" * 900),
    # the year is early; the percentage that matters is far away
    ("2025年 12%", "Since 2025, " + "x" * 900 + " the share reached 12 percent " + "y" * 900),
    # both numbers are unmistakable but cannot both fit
    ("12% to 15%", "x" * 900 + " from 12 percent " + "y" * 700 + " up to 15 percent " + "z" * 900),
    # one of the two numbers is not there at all
    ("12% to 15%", "x" * 900 + " from 12 percent " + "y" * 900),
    # a bare number that appears twice
    ("5", "Phase 5. " + "x" * 900 + " about 5 of them " + "y" * 900),
])
def test_clip_quote_keeps_the_whole_quote_when_the_place_is_ambiguous(value, quote):
    assert export.clip_quote(quote, value) == quote


@pytest.mark.parametrize("gap", [0, 300, 520])
def test_clip_quote_keeps_every_number_of_the_value_in_view(gap):
    quote = "z" * 900 + " 由 12 個百分點" + "，" * gap + "升至 15 個百分點 " + "w" * 900
    clipped = export.clip_quote(quote, "12% to 15%")
    assert "12 個" in clipped and "15 個" in clipped and len(clipped) == 602


def test_clip_quote_uses_the_full_value_even_when_it_appears_twice():
    quote = "x" * 900 + " 成長 12% " + "y" * 900 + " 另一項 12% " + "z" * 900
    clipped = export.clip_quote(quote, "12%")
    assert "成長 12%" in clipped and len(clipped) == 602


@pytest.mark.parametrize("value", ["12億元", "", "約十二億"])
def test_clip_quote_keeps_the_whole_quote_when_the_number_cannot_be_found(value):
    quote = "甲" * 900 + "營收達十二億元" + "乙" * 900
    assert export.clip_quote(quote, value) == quote


CUT_TOKENS = ["1,500億美元", "3.5%", "v2-4", "12.5億美元", "１，５００億美元", "３．５％", "US$ 1.2 billion",
              "NT$1,500", "-3.5%", "1兆2,000億美元", "3.5個百分點", "10%~20%", "百分之3.5", "2030年", "3成",
              "5 million美元", "10GbE", "3.5 percentage points", "25 basis points",
              # review of d763aa3: each of these was shown in part
              "USD 5.2 Billion", "USD 15.6 Billion", "3 Million", "2 BILLION", "12 Percent", "4 Trillion", "6 Bn",
              "1.5 B", "3 billions", "1,500多億美元", "1,500餘億元", "1,500余亿元", "20幾億元", "20几亿元",
              "$.5 million", ".5%", "USD 500 crore", "Rs. 500 crore", "1 500 000", "1'500'000", "(3.5)%",
              "USD (500) million", "百分之3.5", "成長百分之12", "新台幣1,500億元", "台幣 5億", "人民幣5億",
              "美金5億", "美元 5億", "歐元5億", "日圓5億", "10%至20%", "10% - 20%", "10到20%", "5 to 10 million",
              "US$ 5 billion to US$ 10 billion", "NT$ 1,500", "2025年3月15日", "約5百億元"]


@pytest.mark.parametrize("token", CUT_TOKENS)
def test_clip_quote_never_shows_part_of_a_number(token):
    """The cut lands on every position in and around the number, at the start and at the end of
    the 600 characters kept around 77777. The number is then there in full or not at all, and
    it is there when the cut is well clear of it."""
    def check(quote: str, shown: bool | None, where: str) -> None:
        clipped = export.clip_quote(quote, "77777")
        body = clipped.strip("…")
        assert clipped == f"…{body}…" and body in quote and len(body) <= 600, where
        assert "77777" in body, where
        if token not in body:
            assert shown is not True, where
            assert set(body) <= set("前中後7"), f"{where}: part of {token} is shown: {body.strip('前中後')}"
        else:
            assert shown is not False, where

    for k in [-30, *range(-8, len(token) + 9), len(token) + 30]:
        # the window starts k characters after the first character of the token
        check("前" * 400 + token + "中" * (297 + k - len(token)) + "77777" + "後" * 600,
              True if k == -30 else False if k > 0 else None, f"start+{k}")
        # the window ends k characters after the first character of the token
        check("前" * 900 + "77777" + "中" * (298 - k) + token + "後" * 600,
              True if k == len(token) + 30 else False if k < len(token) else None, f"end+{k}")


@pytest.mark.parametrize("before, token", [
    ("the market reached ", "USD 5.2 Billion"), ("worth ", "1.5 bazillion"), ("about Fr ", "500"),
    ("approx. ", "500 crore"), ("營收為", "500盧比"), ("約合", "1,500泰銖"),
])
def test_clip_quote_takes_the_neighbouring_word_along(before, token):
    """A safety net for units and currencies the rule does not know: a cut right next to a
    number, or inside the word next to it, does not leave the number with half its meaning."""
    phrase = before + token
    digits = re.search(r"\d(?:[\d,. ]*\d)?", token).group()
    for k in range(len(phrase) + 1):
        for quote, side in (("前" * 400 + "，" + phrase + "。" + "中" * (297 + k - len(phrase) - 1) + "77777"
                             + "後" * 600, "start"),
                            ("前" * 900 + "77777" + "中" * (298 - k - 1) + "。" + phrase + "，" + "後" * 600, "end")):
            body = export.clip_quote(quote, "77777").strip("…")
            assert digits not in body or token in body, f"{side}+{k}: {body.strip('前中後')}"


NUMBER_PARTS = {
    "en_before": ["", "$", "US$", "US$ ", "USD ", "usd ", "NT$ ", "€", "£", "₹ ", "Rs. ", "INR ", "-", "+",
                  "USD (", "~"],
    "number": ["5", "15.6", "1,500", "3.5", ".5", "1 500 000", "1'500'000", "12,500.75", "2030"],
    "en_after": ["", "%", "%", " percent", " Percent", " PERCENT", " billion", " Billion", " BILLION",
                 " billions", " Million", " Trillion", " Bn", " B", " M", "M", " crore", " Crore", " lakh",
                 " USD", " dollars", " Percentage Points", " basis points", "GbE", "x"],
    "zh_before": ["", "新台幣", "台幣 ", "人民幣", "美金", "美元 ", "歐元", "日圓", "約", "近", "百分之",
                  "超過新台幣", "新臺幣約 "],
    "zh_after": ["", "億", "多億美元", "餘億元", "余亿元", "幾億元", "几亿", "萬元", "%", "個百分點", "億多元",
                 "兆2,000億元", "成", "年", "百萬美元", "百億", "億美金", " 億元", "倍"],
    "joiner": ["至", "到", " 至 ", "~", " ~ ", "-", " - ", " to ", "–", "～"],
}


def random_number_phrase(rng) -> str:
    pick = lambda key: rng.choice(NUMBER_PARTS[key])  # noqa: E731

    def one(language: str) -> str:
        before, number, after = pick(language + "_before"), pick("number"), pick(language + "_after")
        if before == "百分之":
            after = ""
        if "(" in before:
            after = ")" + after
        elif rng.random() < 0.08:
            return before + "(" + number + ")" + after
        return before + number + after

    language = rng.choice(["en", "zh"])
    phrase = one(language)
    return phrase + pick("joiner") + one(language) if rng.random() < 0.25 else phrase


def test_clip_quote_property_no_part_of_a_number_at_either_edge():
    """Random sentences made of numeric phrases and Chinese or English text; the edges of the
    window land at random places. No phrase is ever cut in two."""
    rng = random.Random(20261128)
    fillers = ["市場", "營收", "預計", "出貨量", "達到", "成長", "the market ", "revenue of ", " reached ",
               " units", "，", "。", "、", "；", "（", "）", ", ", ". ", " ", "\n"]
    failures = []
    for run in range(3000):
        dense = rng.random() < 0.5
        sides = []
        for _ in range(2):
            pieces, size = [], 0
            while size < 520:
                text = "".join(rng.choice(fillers) for _ in range(rng.randint(1, 3 if dense else 12)))
                phrase = random_number_phrase(rng)
                gap = rng.choice(["", " ", "，", " of ", "為"])
                last = (text + gap)[-1]
                if last.isascii() and last.isalpha() and phrase[0].isascii() and phrase[0].isalpha():
                    gap += " "                              # real text has no "unitsUSD"
                pieces +=[(text + gap, False), (phrase, True), (rng.choice([" ", "，", "。", "的", " in "]), False)]
                size += len(text) + len(gap) + len(phrase) + 2
            sides.append(pieces)
        quote, spans = "", []
        for text, is_phrase in [*sides[0], ("。營收 ", False), ("77777", False), (" 元。", False), *sides[1]]:
            if is_phrase:
                spans.append((len(quote), len(quote) + len(text)))
            quote += text
        clipped = export.clip_quote(quote, "77777", always_cut=bool(run % 2))
        body = clipped.removeprefix("…").removesuffix("…")
        assert len(body) <= 600 and "77777" in body and body in quote, (run, clipped)
        assert len(body) >= 300, (run, len(body))          # the safety net does not eat the window
        start = quote.index("77777") - body.index("77777")
        end = start + len(body)
        for a, b in spans:
            if a < start < b or a < end < b:
                failures.append((run, quote[a:b], quote[max(a, start):min(b, end)]))
    assert not failures, f"{len(failures)} cut phrases, first ones: {failures[:8]}"


@pytest.mark.parametrize("quote", [
    "100 200 300 400 500 600 700 800 900 " * 60 + "營收 77777 元 " + "2024 2025 2026 " * 100,
    "5% 6% 7% 8% 9% " * 100 + "營收 77777 元 " + "1,000 2,000 " * 100,
])
def test_clip_quote_still_shows_text_around_the_number_in_a_table(quote):
    """Numbers next to each other must not make the safety net drop the whole window."""
    body = export.clip_quote(quote, "77777").strip("…")
    assert 350 <= len(body) <= 600 and "營收 77777 元" in body


@pytest.mark.parametrize("gap, cut", [(589, True), (591, False)])
def test_clip_quote_keeps_the_units_of_the_numbers_it_is_about(gap, cut):
    """The two numbers alone fit in 600 characters; with their units they just fit, or not."""
    quote = "甲" * 900 + "12億美元" + "，" * gap + "15億美元" + "乙" * 900
    clipped = export.clip_quote(quote, "12億美元至15億美元")
    assert "12億美元" in clipped and "15億美元" in clipped
    assert (len(clipped) <= 602) if cut else (clipped == quote)


@pytest.mark.parametrize("library, category, expected", [
    ("Public source", "Competitors", ("Public source", "Competitors")),
    ("Internal Insight", None, ("Internal Insight", "未分類")),
    (None, "Technology", ("未分類", "Technology")),
    ("../..", "..\\..", ("未分類", "未分類")),
    ("public source", "Sales", ("未分類", "未分類")),
])
def test_export_folders_come_only_from_fixed_lists(library, category, expected):
    assert export.folder_names(library, category) == expected


# ---------- S6: export route ----------

EXPORT_URL = "/api/curation/export"
PLAN_CSV_COLUMNS = [c.strip() for c in
                    ("編號, 檔案路徑, 標題, 原文連結, 來源網域, 發布者, 發布日期, 系統找到時間(UTC), 文件庫, 子資料夾, 分類方式, "
                     "系統子題, 主題ID, 相關度, 主要讀者, 讀者分數, 摘要依據, 數字檢查, 僅限內部使用, 注意事項, 採用者, "
                     "採用時間(UTC), 來源類型, 授權範圍, 類型, 取得方式").split(",")]   # s20 D14 added two, full report A the last two


def adopt(client: TestClient, *rids: int) -> None:
    for rid in rids:
        assert decide(client, "adopted", rid).status_code == 200


def export_zip(client: TestClient) -> zipfile.ZipFile:
    r = client.get(EXPORT_URL)
    assert r.status_code == 200, r.text
    return zipfile.ZipFile(io.BytesIO(r.content))


def zip_texts(archive: zipfile.ZipFile) -> dict[str, str]:
    return {name: archive.read(name).decode("utf-8-sig") for name in archive.namelist()}


def md_of(texts: dict[str, str], rid: int) -> str:
    found = [text for name, text in texts.items() if name.rsplit("/", 1)[-1].startswith(f"{rid:04d}_")]
    assert len(found) == 1, texts.keys()
    return found[0]


def csv_rows(texts: dict[str, str]) -> dict[int, dict[str, str]]:
    rows = list(csv.DictReader(io.StringIO(texts["metadata.csv"], newline="")))
    return {int(row["編號"]): row for row in rows}


def set_report(client: TestClient, rid: int, **fields) -> None:
    """Change a report behind the API's back, as a later pipeline step would."""
    with Session(client.app.state.engine) as session, session.begin():
        for name, value in fields.items():
            setattr(session.get(db.Report, rid), name, value)


def test_export_needs_login(make_client):
    """32."""
    client = make_client(log_in=False)
    r = client.get(EXPORT_URL)
    assert r.status_code == 401 and r.json() == {"detail": "請先登入", "code": "auth.not_logged_in"}


def test_export_nothing_adopted_409(client):
    """32. The refusal is shown and logged."""
    add_report(client, 1)
    decide(client, "rejected")
    r = client.get(EXPORT_URL)
    assert r.status_code == 409 and r.json() == {"detail": "還沒有採用任何報告，沒有東西可以匯出", "code": "export.nothing"}
    assert [row.status for row in activity(client, "export")] == ["error"]


def test_export_structure_only_adopted(make_client):
    """33."""
    now = datetime(2026, 11, 28, 3, 4, 5, tzinfo=UTC).timestamp()
    client = make_client()
    add_report(client, 1, title="全球工業乙太網路交換器市場報告")
    add_report(client, 2, title="競爭者新品", category="Competitors")
    add_report(client, 3, title="内部メモ：5G", library="Internal Insight", category="Technology")
    add_report(client, 4)
    add_report(client, 5)
    adopt(client, 1, 2, 3)
    decide(client, "rejected", 4)
    client.app.state.clock = lambda: now
    r = client.get(EXPORT_URL)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"] == 'attachment; filename="mir-export-20261128-030405Z.zip"'
    assert r.headers["x-mir-export-count"] == "3" and "x-mir-warning" not in r.headers
    assert r.headers["cache-control"] == "no-store"
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    assert archive.testzip() is None
    assert sorted(archive.namelist()) == sorted([
        "metadata.csv",
        "Public source/Market Trend/0001_全球工業乙太網路交換器市場報告.md",
        "Public source/Competitors/0002_競爭者新品.md",
        "Internal Insight/Technology/0003_内部メモ：5G.md",
    ])
    assert all(info.flag_bits & 0x800 for info in archive.infolist() if not info.filename.isascii())


def test_export_uses_effective_classification(client):
    """34."""
    add_report(client, 1, title="one")
    add_report(client, 2, title="two", library=None, category=None)
    add_report(client, 3, title="three", library="../..", category="..\\..")
    add_report(client, 4, title="four", category=None)
    adopt(client, 1, 2, 3, 4)
    classify(client, {"library": "Internal Insight", "category": "Exhibition"}, 1)
    assert sorted(export_zip(client).namelist()) == sorted([
        "metadata.csv", "Internal Insight/Exhibition/0001_one.md", "未分類/未分類/0002_two.md",
        "未分類/未分類/0003_three.md", "Public source/未分類/0004_four.md"])
    classify(client, {"category": "Technology"}, 3)
    assert "未分類/Technology/0003_three.md" in export_zip(client).namelist()


def test_export_content_and_no_full_text(client):
    """35. Every key number has its source sentence right next to it; nothing restricted goes in."""
    long_quote = "背景 " * 300 + "shipments rose 12% in 2025 " + "後續 " * 300
    numbers = [
        {"type": "市場規模", "value": "US$1.2 billion", "quote": "The market will reach US$1.2 billion by 2030."},
        {"type": "成長率", "value": "8.5%", "quote": "年複合成長率為 8.5%。"},
        {"type": "成長率", "value": "12%", "quote": long_quote},
    ]
    add_report(client, 1, summary="第一段摘要。\n第二段摘要。",
               key_points=json.dumps(["重點甲", "重點乙"], ensure_ascii=False),
               key_numbers=json.dumps(numbers, ensure_ascii=False),
               cited_numbers=json.dumps([{"number": "777", "quote": "CITED-ONLY-MARKER 777"}]),
               readers=json.dumps([{"reader": "PM", "score": 3, "reason": "REASON-MARKER"},
                                   {"reader": "主管", "score": 1, "reason": "REASON-MARKER"}], ensure_ascii=False),
               extracted_text="FULLTEXT-MARKER " * 50, snippet="SNIPPET-MARKER", primary_reader="PM",
               publisher="Example Research", published_at=date(2026, 10, 2), topic_ids="MT-08, TE-01",
               relevance_reason="RELEVANCE-REASON-MARKER", summary_check="ok")
    adopt(client, 1)
    statements: list[str] = []
    listener = lambda conn, cursor, statement, *rest: statements.append(statement)
    event.listen(client.app.state.engine, "before_cursor_execute", listener)
    try:
        texts = zip_texts(export_zip(client))
    finally:
        event.remove(client.app.state.engine, "before_cursor_execute", listener)
    selects = [s for s in statements if "FROM reports" in s]
    assert selects and not any("extracted_text" in s or "snippet" in s for s in selects)
    md = md_of(texts, 1)
    for part in ("# Report 1", "第一段摘要。\n第二段摘要。", "- 重點甲\n- 重點乙", "- 發布者：Example Research",
                 "- 發布日期：2026-10-02", "- 來源網域：example.com", "- 主題 ID：MT-08, TE-01", "- 相關度：高",
                 "- 主要讀者：PM", "- 讀者分數：PM:3；主管:1", "- 文件庫：Public source", "- 子資料夾：Market Trend",
                 "## 原文連結\n\n<https://example.com/r1>"):
        assert part in md, part
    assert "注意事項" not in md
    for n in numbers[:2]:                                # the sentence is on the very next line
        assert f"- {n['type']}｜{n['value']}\n  - 原文句子：「{n['quote']}」\n" in md
    lines = md.split("\n")
    quote_line = lines[lines.index("- 成長率｜12%") + 1]
    assert quote_line.startswith("  - 原文句子：「…") and quote_line.endswith("…」")
    assert "shipments rose 12% in 2025" in quote_line
    assert len(quote_line) == len("  - 原文句子：「」") + 600 + 2
    assert md.count("原文句子：") == len(numbers)
    everything = "".join(texts.values()) + "".join(texts)
    for marker in ("FULLTEXT-MARKER", "SNIPPET-MARKER", "REASON-MARKER", "CITED-ONLY-MARKER"):
        assert marker not in everything, marker


UNVERIFIED_LABEL = "AI 引用句（未通過原文核對，使用前請對照原文）"


@pytest.mark.parametrize("check", ["needs_review", None, "something_else"])
def test_export_unverified_quote_is_not_called_source_sentence(client, check):
    """Hard rule 2: only a report that passed the check may call a quote the source's sentence."""
    numbers = [{"type": "市場規模", "value": "US$9 billion", "quote": "The market will reach US$9 billion."},
               {"type": "成長率", "value": "5%"}]                  # no quote stored at all
    add_report(client, 1, summary_check=check, extracted_text="Nothing about the market here.",
               summary_check_note="引用句不在原文中：「The market will reach US$9 billion.」" if check else None,
               key_numbers=json.dumps(numbers))
    adopt(client, 1)
    texts = zip_texts(export_zip(client))
    md = md_of(texts, 1)
    assert (f"- 市場規模｜US$9 billion\n  - {UNVERIFIED_LABEL}：「The market will reach US$9 billion.」\n") in md
    assert f"- 成長率｜5%\n  - {UNVERIFIED_LABEL}：（沒有紀錄）" in md
    assert "原文句子" not in "".join(texts.values())


def test_export_verified_quote_keeps_source_sentence_label(client):
    numbers = [{"type": "成長率", "value": "5%", "quote": "Growth was 5%."}]
    add_report(client, 1, summary_check="ok", key_numbers=json.dumps(numbers))
    adopt(client, 1)
    md = md_of(zip_texts(export_zip(client)), 1)
    assert "- 成長率｜5%\n  - 原文句子：「Growth was 5%.」\n" in md and UNVERIFIED_LABEL not in md


# The export shows summary_check_note by the same rule as the report detail (tests/test_api.py).

def exported_notes(client: TestClient, rid: int) -> tuple[str, str]:
    """The warnings of one report: in its .md and in metadata.csv."""
    texts = zip_texts(export_zip(client))
    return md_of(texts, rid), csv_rows(texts)[rid]["注意事項"]


@pytest.mark.parametrize("phrase", ["1,500億美元", "USD 1,500.25 million", "新台幣 3 500 萬元", "12.5%至20%",
                                    "3\n500 萬元"])
def test_export_note_never_ends_inside_a_number_at_the_80_character_edge(client, phrase):
    cases = {}
    for rid, inside in enumerate(range(-1, len(phrase) + 2), 1):
        lead = 80 - inside                                     # the 80th character falls at `inside`
        quote = "營收如下，" + "前" * (lead - 5) + phrase + "，其後的說明文字。" + "後" * 40
        add_report(client, rid, summary_check="needs_review", summary_check_note=stored_note([quote]),
                   cited_numbers=json.dumps([{"number": "1", "quote": quote}]))
        adopt(client, rid)
        cases[rid] = (inside, quote)
    texts = zip_texts(export_zip(client))
    rows = csv_rows(texts)
    for rid, (inside, quote) in cases.items():
        for warnings in (md_of(texts, rid), rows[rid]["注意事項"]):
            [shown] = re.findall(NOTE_PREFIX + "(.*?)」", warnings)
            body = shown.removesuffix("…")
            assert " ".join(quote.split()).startswith(body) and len(shown) <= 81, (inside, shown)
            assert " ".join(phrase.split()) in body or not any(ch.isdigit() for ch in body), (inside, shown)
            assert shown.endswith("…")


@pytest.mark.parametrize("fragment", ["某段對不上的原文 1,5", "對不上的原文」；後半段營收 1,5"],
                         ids=["plain", "holds the closing marks"])
def test_export_note_fragment_without_its_stored_quote_is_left_out(client, fragment):
    note = f"{NOTE_PREFIX}{fragment}」；摘要有 400 字，超過 300 字"
    add_report(client, 1, summary_check="needs_review", summary_check_note=note,
               cited_numbers=json.dumps([{"number": "1", "quote": "另一句引用。"}]))
    adopt(client, 1)
    for warnings in exported_notes(client, 1):
        assert f"需人工確認（{NOTE_PREFIX}{LEFT_OUT}」；摘要有 400 字，超過 300 字）" in warnings
        assert "1,5" not in warnings


def test_export_has_no_total_limit_on_the_note(client):
    quotes = [f"項目{i}的營收為{3000 + i}億元" + "述" * 100 + "。" for i in range(60)]
    add_report(client, 1, summary_check="needs_review", summary_check_note=stored_note(quotes),
               cited_numbers=json.dumps([{"number": "1", "quote": q} for q in quotes]))
    adopt(client, 1)
    for warnings in exported_notes(client, 1):
        assert warnings.count(NOTE_PREFIX) == 60 and LEFT_OUT not in warnings


@pytest.mark.parametrize("length, kept", [(50, True), (51, False), (1500, False)])
def test_export_drops_a_long_number_value(client, length, kept):
    number = "9" + "洩" * (length - 1)
    quote = "公司營收達1,250億元。"
    cited = [{"number": "1,250", "quote": quote}, {"number": number, "quote": quote}]
    add_report(client, 1, summary_check="needs_review",
               summary_check_note=f"數字「{number}」不在它的引用句裡",
               cited_numbers=json.dumps(cited),
               key_numbers=json.dumps([{"type": "金額", "value": c["number"], "quote": quote} for c in cited]))
    adopt(client, 1)
    texts = zip_texts(export_zip(client))
    md, warnings = md_of(texts, 1), csv_rows(texts)[1]["注意事項"]
    assert "- 金額｜1,250\n" in md                                        # the good item stays
    assert (f"- 金額｜{number}\n" in md) is kept
    assert (export.BAD_DATA in md, export.BAD_DATA in warnings) == (not kept, not kept)
    shown = number if kept else LEFT_OUT
    for text in (md, warnings):
        assert f"數字「{shown}」不在它的引用句裡" in text
    if not kept:
        assert number[:51] not in "".join(texts.values())


def test_export_flags(client):
    """36. Every case in plan 6.1 is marked; an adopted report is never silently left out."""
    add_report(client, 1)
    cases = {
        2: ({"duplicate_of": 1}, "近似重複（保留的是 #1）"),
        3: ({"content_insufficient": True}, "內容不足"),
        4: ({}, "已被系統排除"),
        5: ({"summary": None, "status": "new"}, "尚未摘要"),
        6: ({"summary_check": "needs_review", "summary_check_note": "數字 99 在原文找不到"},
            "需人工確認（數字 99 在原文找不到）"),
        7: ({"summary_basis": "snippet_only"}, "僅依搜尋摘要"),
        8: ({"internal_only": True, "library": "Internal Insight"}, "僅限內部使用"),
        9: ({"url": "javascript:alert(1)"}, "沒有可用的原文連結"),
        10: ({"key_numbers": "{broken"}, "資料格式錯誤，部分內容無法讀取"),
        11: ({"key_numbers": json.dumps([{"type": "金額", "value": "5"}])}, "資料格式錯誤，部分內容無法讀取"),
        12: ({"key_points": json.dumps({"a": 1})}, "資料格式錯誤，部分內容無法讀取"),
    }
    for rid, (fields, _flag) in cases.items():
        add_report(client, rid, **fields)
    adopt(client, 1, *cases)
    set_report(client, 4, status="excluded")                      # excluded after it was adopted
    r = client.get(EXPORT_URL)
    assert r.headers["x-mir-export-count"] == "12"
    texts = zip_texts(zipfile.ZipFile(io.BytesIO(r.content)))
    rows = csv_rows(texts)
    assert sorted(rows) == [1, *cases]
    assert rows[1]["注意事項"] == "" and "注意事項" not in md_of(texts, 1)
    for rid, (_fields, flag) in cases.items():
        assert rows[rid]["注意事項"] == flag, rid
        assert md_of(texts, rid).startswith(f"> **注意事項**\n> - {flag}\n"), rid
    assert f"  - {UNVERIFIED_LABEL}：（沒有紀錄）" in md_of(texts, 11)
    assert "flagged=11" in activity(client, "export")[-1].reason


def test_export_metadata_csv(client, account):
    """37."""
    add_report(client, 1, title="甲, \"引號\"\n換行", publisher="研究公司", published_at=date(2026, 10, 2),
               subcategory="IT/OT Convergence", topic_ids="MT-08,TE-01", primary_reader="業務",
               readers=json.dumps([{"reader": r, "score": s, "reason": "x"} for r, s in
                                   [("業務", 1), ("研發", 2), ("PM", 2), ("主管", 3)]], ensure_ascii=False),
               summary_basis="full_text", summary_check="ok")
    add_report(client, 2, topic_ids=None)
    adopt(client, 2, 1)
    classify(client, {"category": "Technology"}, 1)
    archive = export_zip(client)
    assert archive.read("metadata.csv").startswith(b"\xef\xbb\xbf")
    texts = zip_texts(archive)
    table = list(csv.reader(io.StringIO(texts["metadata.csv"], newline="")))
    assert table[0] == PLAN_CSV_COLUMNS
    assert [row[0] for row in table[1:]] == ["1", "2"]            # sorted by id
    rows = csv_rows(texts)
    assert sorted(row["檔案路徑"] for row in rows.values()) == sorted(set(archive.namelist()) - {"metadata.csv"})
    first = rows[1]
    adopted_at = first.pop("採用時間(UTC)")
    assert adopted_at.endswith("Z") and adopted_at.startswith("20")
    assert first == {
        "編號": "1", "檔案路徑": "Public source/Technology/0001_甲, 引號 換行.md", "標題": "甲, \"引號\" 換行",
        "原文連結": "https://example.com/r1", "來源網域": "example.com", "發布者": "研究公司", "發布日期": "2026-10-02",
        "系統找到時間(UTC)": "2026-11-01T10:00:00Z", "文件庫": "Public source", "子資料夾": "Technology",
        "分類方式": "人工", "系統子題": "IT/OT Convergence", "主題ID": "MT-08, TE-01", "相關度": "高", "主要讀者": "業務",
        "讀者分數": "業務:1；研發:2；PM:2；主管:3", "摘要依據": "全文", "數字檢查": "通過", "僅限內部使用": "否",
        "注意事項": "", "採用者": account["username"], "來源類型": "", "授權範圍": "", "類型": "", "取得方式": ""}
    assert (rows[2]["分類方式"], rows[2]["主題ID"], rows[2]["讀者分數"]) == ("自動", "MT-08", "")


def test_export_csv_formula_injection(client):
    """38."""
    add_report(client, 1, title='=HYPERLINK("http://evil.example","x")', publisher="+cmd|calc",
               source_domain="-2+3", subcategory="@SUM(A1)", relevance_level="  =1", topic_ids="\t=2")
    adopt(client, 1)
    row = csv_rows(zip_texts(export_zip(client)))[1]
    assert row["標題"] == "'=HYPERLINK(\"http://evil.example\",\"x\")"
    assert row["發布者"] == "'+cmd|calc" and row["來源網域"] == "'-2+3" and row["系統子題"] == "'@SUM(A1)"
    assert not any(cell.lstrip().startswith(("=", "+", "-", "@")) for cell in row.values())


HOSTILE_TITLES = ["../../../../evil", "..\\..\\evil", "/abs/path", "C:\\Windows\\evil", "..", ".", "CON",
                  "a\x00b", "x" * 500, "\u202egpj.exe", "nested/../../out", "~/.ssh/config", ""]


def test_export_hostile_titles_stay_inside_zip(client, tmp_path):
    """40."""
    for rid, title in enumerate(HOSTILE_TITLES, 1):
        add_report(client, rid, title=title, created_at=datetime(2026, 11, 1, 10, rid))
    adopt(client, *range(1, len(HOSTILE_TITLES) + 1))
    archive = export_zip(client)
    names = archive.namelist()
    assert len(names) == len(HOSTILE_TITLES) + 1
    for name in names:
        assert "\\" not in name and not name.startswith("/") and ":" not in name and "\x00" not in name
        assert all(part not in ("", ".", "..") for part in name.split("/"))
        assert name == "metadata.csv" or name.split("/")[:2] == ["Public source", "Market Trend"]
    target = tmp_path / "unzipped"
    archive.extractall(target)
    files = [p for p in target.rglob("*") if p.is_file()]
    assert len(files) == len(names) and all(p.resolve().is_relative_to(target.resolve()) for p in files)


def test_export_same_titles_do_not_collide(client):
    """41. Same or case-only different titles (one file on Windows and macOS)."""
    for rid, title in enumerate(["Same title", "Same title", "SAME TITLE", "same/title", "same title."], 1):
        add_report(client, rid, title=title)
    adopt(client, 1, 2, 3, 4, 5)
    names = export_zip(client).namelist()
    assert len({n.casefold() for n in names}) == len(names) == 6


def test_export_unsafe_url_and_markup_are_neutralised(client):
    """42."""
    add_report(client, 1, url="javascript:alert(1)", title="<script>alert(1)</script> [x](javascript:y)",
               summary="# 假標題\n<img src=x onerror=alert(1)>\n![圖](http://evil.example/a.png)",
               key_points=json.dumps(["# 假標題", "[點我](javascript:alert(1))"], ensure_ascii=False),
               key_numbers=json.dumps([{"type": "<b>", "value": "[1]", "quote": "</p><iframe>1</iframe>"}]),
               publisher="<a href=x>p</a>")
    adopt(client, 1)
    texts = zip_texts(export_zip(client))
    md = md_of(texts, 1)
    assert "<" not in md and "[" not in md                     # no HTML, links or images can form
    assert "&lt;script&gt;" in md and "\\# 假標題" in md
    assert [line for line in md.split("\n") if line.startswith("# ")] == [
        "# &lt;script&gt;alert(1)&lt;/script&gt; &#91;x&#93;(javascript:y)"]
    assert md.rstrip().endswith("## 原文連結\n\n無可用的原文連結")
    assert csv_rows(texts)[1]["原文連結"] == "無可用的原文連結"


@pytest.mark.parametrize("limit, expected", [
    ({"export_max_reports": 1}, "目前採用 2 篇，一次最多 1 篇"),
    ({"export_max_bytes": 200}, "壓縮前內容超過"),
])
def test_export_limits_413(make_client, limit, expected):
    """43."""
    client = make_client(**limit)
    add_report(client, 1)
    add_report(client, 2)
    adopt(client, 1, 2)
    r = client.get(EXPORT_URL)
    assert r.status_code == 413 and expected in r.json()["detail"]
    assert r.headers["content-type"].startswith("application/json")        # no partial file
    row = activity(client, "export")[-1]
    assert row.status == "error" and expected in row.error


def test_export_default_limits(account, mir_db, tmp_path):
    settings = make_settings(mir_db, tmp_path, account)
    assert (settings.export_max_reports, settings.export_max_bytes) == (1000, 50 * 1024 * 1024)


def test_export_failure_is_logged(client, monkeypatch):
    """An unsafe path stops the whole export, and the failure is on record."""
    add_report(client, 1)
    adopt(client, 1)
    monkeypatch.setattr(export, "safe_filename", lambda *_: "..")
    r = client.get(EXPORT_URL)
    assert r.status_code == 500 and r.json() == {"detail": "伺服器內部錯誤，已記錄。請稍後再試", "code": "server.internal_error"}
    row = activity(client, "export")[-1]
    assert row.status == "error" and "不安全" in row.error


def test_export_logs_activity_and_changes_no_state(client, mir_db, account):
    """44."""
    add_report(client, 1)
    add_report(client, 2, duplicate_of=1)
    add_report(client, 3)
    adopt(client, 1, 2)
    classify(client, {"category": "Technology"}, 1)
    before = snapshot(mir_db)
    rows_before = len(db.recent_activity(1000, engine=client.app.state.engine))
    r = client.get(EXPORT_URL)
    assert r.status_code == 200
    assert snapshot(mir_db) == before
    rows = db.recent_activity(1000, engine=client.app.state.engine)
    assert len(rows) == rows_before + 1
    row = activity(client, "export")[-1]
    assert (row.status, row.result_count, row.error) == ("ok", 2, None)
    assert row.reason == f"flagged=1 | zip={len(r.content)} bytes | by {account['username']}"


def test_export_works_while_database_locked(client, mir_db, capsys):
    """45."""
    add_report(client, 1)
    adopt(client, 1)
    lock = lock_database(mir_db)
    try:
        r = client.get(EXPORT_URL)
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    assert r.status_code == 200 and r.headers["x-mir-warning"] == "activity-log-failed"
    assert len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 2
    assert activity(client, "export") == []
    assert "動態紀錄" in capsys.readouterr().err


# ---------- S2: audit, activity log, busy database ----------

def test_audit_rows(client, account):
    """21. One history row per changed field: who, when, old, new; newest first."""
    add_report(client, 1)
    add_report(client, 2)
    decide(client, "adopted")
    decide(client, "rejected")
    decide(client, "undecided")
    decide(client, "adopted", 2)
    classify(client, {"library": "Internal Insight", "category": "Technology"})   # two fields, two rows
    rows = history(client)
    assert [(x["field"], x["old_value"], x["new_value"]) for x in rows] == [
        ("category", None, "Technology"), ("library", None, "Internal Insight"),
        ("decision", "rejected", None), ("decision", "adopted", "rejected"), ("decision", None, "adopted")]
    assert all(x["changed_by"] == account["username"] and x["changed_at"].endswith("Z") for x in rows)
    assert len(history(client, 2)) == 1


def test_each_write_logs_activity(client, account):
    """22."""
    add_report(client, 1)
    decide(client, "adopted")
    decide(client, "undecided")
    rows = activity(client, "curate_decision")
    assert [r.reason for r in rows] == [
        f"report_id=1 | decision: undecided -> adopted | by {account['username']}",
        f"report_id=1 | decision: adopted -> undecided | by {account['username']}"]
    classify(client, {"category": "Competitors", "library": "Internal Insight"})
    classify(client, {"category": None})
    classified = activity(client, "curate_classify")
    assert [r.reason for r in classified] == [
        "report_id=1 | library: auto -> Internal Insight (effective: Internal Insight); "
        f"category: auto -> Competitors (effective: Competitors) | by {account['username']}",
        f"report_id=1 | category: Competitors -> auto (effective: Market Trend) | by {account['username']}"]
    assert all((r.keyword_id, r.source, r.result_count, r.status) == ("MT-08", "example.com", 1, "ok")
               for r in rows + classified)


def test_same_value_writes_nothing(client, mir_db):
    """23."""
    add_report(client, 1)
    r = decide(client, "undecided")                       # already undecided: no row is created
    assert r.json()["changed"] is False
    assert snapshot(mir_db)["report_curation"] == [] and activity(client, "curate_decision") == []
    decide(client, "adopted")
    before = snapshot(mir_db)
    r = decide(client, "adopted")
    assert r.status_code == 200 and r.json()["changed"] is False
    assert snapshot(mir_db) == before and len(activity(client, "curate_decision")) == 1
    r = classify(client, {"library": None, "category": None})      # already automatic
    assert r.json()["changed"] is False
    classify(client, {"category": "Competitors"})
    before = snapshot(mir_db)
    r = classify(client, {"category": "Competitors"})
    assert r.status_code == 200 and r.json()["changed"] is False
    assert snapshot(mir_db) == before and len(activity(client, "curate_classify")) == 1


def test_log_failure_after_save_is_reported(client, mir_db, monkeypatch, capsys):
    """24. The change is saved, so it is 200 with a warning, and the server log says why."""
    add_report(client, 1)

    def broken(*_a, **_k):
        raise RuntimeError("log table broke")
    monkeypatch.setattr(routes_curate, "log_activity", broken)
    r = decide(client, "adopted")
    assert r.status_code == 200 and r.json()["warnings"] == ["已儲存，但動態紀錄寫入失敗"]
    assert len(snapshot(mir_db)["report_curation"]) == 1
    assert "log table broke" in capsys.readouterr().err


def lock_database(path: Path) -> sqlite3.Connection:
    """Hold the write lock the way a long quality check does."""
    con = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    con.execute("BEGIN IMMEDIATE")
    return con


@pytest.mark.parametrize("url, body", WRITE_CASES)
def test_busy_database_gives_503(make_client, mir_db, url, body, capsys):
    """25."""
    client = make_client(write_busy_seconds=0.2)
    add_report(client, 1)
    before = snapshot(mir_db)
    lock = lock_database(mir_db)
    try:
        r = client.put(url, json=body, headers=CSRF)
        assert client.get("/api/reports").status_code == 200      # reading still works
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    assert r.status_code == 503 and r.headers["retry-after"] == "60"
    assert r.json() == {"detail": "系統忙碌（資料正在更新，可能正在跑品質檢查），這次沒有儲存，請稍後再試", "code": "server.busy_not_saved"}
    assert snapshot(mir_db) == before
    assert "ReportDbBusy" in capsys.readouterr().err
    assert client.put(url, json=body, headers=CSRF).status_code == 200


def test_write_waits_for_short_lock(make_client, mir_db):
    """26."""
    client = make_client(write_busy_seconds=10)
    add_report(client, 1)
    lock = lock_database(mir_db)
    timer = threading.Timer(0.5, lambda: lock.execute("ROLLBACK"))
    started = time.monotonic()
    timer.start()
    try:
        r = decide(client, "adopted")
    finally:
        timer.join()
        lock.close()
    assert r.status_code == 200 and time.monotonic() - started >= 0.4


def write_lock_is_held(path: Path) -> bool:
    """True when another connection cannot take the write lock right now."""
    probe = sqlite3.connect(path, timeout=0, isolation_level=None)
    try:
        probe.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        return True
    probe.execute("ROLLBACK")
    return False


@pytest.mark.parametrize("url, body", WRITE_CASES)
def test_clock_is_read_only_after_the_write_lock(make_client, mir_db, url, body):
    """The time stored in updated_at and the history is read while the write lock is held."""
    client = make_client()
    add_report(client, 1)
    held = []
    now = datetime(2026, 12, 1, 3, 4, 5, tzinfo=UTC).timestamp()

    def clock():
        held.append(write_lock_is_held(mir_db))
        return now
    client.app.state.clock = clock
    assert client.put(url, json=body, headers=CSRF).status_code == 200
    assert held == [True]


def test_stored_time_is_read_after_waiting_for_the_lock(make_client, mir_db):
    """A write that waits for the lock gets the time after the wait, not the time it arrived."""
    client = make_client(write_busy_seconds=10)
    add_report(client, 1)
    t = [datetime(2026, 12, 1, 3, 4, 5, tzinfo=UTC).timestamp()]
    client.app.state.clock = lambda: t[0]
    released = datetime(2026, 12, 1, 3, 4, 8, 250000, tzinfo=UTC)

    def release():
        t[0] = released.timestamp()          # time moves on while the request is waiting
        lock.execute("ROLLBACK")
    lock = lock_database(mir_db)
    timer = threading.Timer(0.5, release)
    timer.start()
    try:
        r = decide(client, "adopted")
    finally:
        timer.join()
        lock.close()
    assert r.status_code == 200
    assert r.json()["curation"]["updated_at"] == "2026-12-01T03:04:08.250Z"
    assert r.json()["curation"]["decided_at"] == "2026-12-01T03:04:08Z"
    assert history(client)[0]["changed_at"] == "2026-12-01T03:04:08Z"


def test_history_and_change_are_atomic(client, mir_db):
    """27. If the audit row cannot be written, the decision is not saved either."""
    add_report(client, 1)
    con = sqlite3.connect(mir_db)
    con.execute("CREATE TRIGGER fail_history BEFORE INSERT ON curation_history "
                "BEGIN SELECT RAISE(ABORT, 'no audit'); END")
    con.commit()
    con.close()
    before = snapshot(mir_db)
    r = decide(client, "adopted")
    assert r.status_code == 500 and r.json() == {"detail": "伺服器內部錯誤，已記錄。請稍後再試", "code": "server.internal_error"}
    assert snapshot(mir_db) == before
    assert activity(client, "api_error")


def test_adopted_report_ids(client):
    for rid in (1, 2, 3):
        add_report(client, rid)
    decide(client, "adopted", 3)
    decide(client, "adopted", 1)
    decide(client, "rejected", 2)
    with Session(client.app.state.engine) as session:
        assert curation.adopted_report_ids(session) == [1, 3]


# ---------- updated_at keeps milliseconds ----------

def test_iso_utc_default_stays_in_seconds():
    moment = datetime(2026, 12, 1, 3, 4, 5, 123456, tzinfo=UTC)
    assert iso_utc(moment) == "2026-12-01T03:04:05Z"
    assert iso_utc(datetime(2026, 12, 1, 3, 4, 5, 123456)) == "2026-12-01T03:04:05Z"      # naive = UTC
    assert iso_utc(moment, timespec="milliseconds") == "2026-12-01T03:04:05.123Z"
    assert iso_utc(datetime(2026, 12, 1, 3, 4, 5), timespec="milliseconds") == "2026-12-01T03:04:05.000Z"
    assert iso_utc(None, timespec="milliseconds") is None


def test_updated_at_tells_two_saves_in_the_same_second_apart(client):
    add_report(client, 1)
    stamps = {"first": datetime(2026, 12, 1, 3, 4, 5, 123000, tzinfo=UTC),
              "second": datetime(2026, 12, 1, 3, 4, 5, 456000, tzinfo=UTC)}
    client.app.state.clock = lambda: stamps["first"].timestamp()
    first = decide(client, "adopted").json()["curation"]["updated_at"]
    client.app.state.clock = lambda: stamps["second"].timestamp()
    second = classify(client, {"category": "Competitors"}).json()["curation"]["updated_at"]
    assert first == "2026-12-01T03:04:05.123Z" and second == "2026-12-01T03:04:05.456Z"
    assert first < second
    r = client.get(HISTORY_URL.format(1))                       # single-report state
    assert r.json()["curation"]["updated_at"] == second
    listed = client.get("/api/curation/reports").json()
    item = next(i for i in listed["items"] if i["id"] == 1)
    assert item["curation"]["updated_at"] == second
