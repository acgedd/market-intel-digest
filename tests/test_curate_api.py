"""Tests for the s21 curation API (docs/planning/s21_backend_plan.md, section 9).

Everything runs on temporary SQLite files with a login account generated at
runtime: no real .env, mir.db or data/ is read, nothing goes to the internet,
nothing costs money.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import secrets
import sqlite3
import threading
import time
import unicodedata
from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from mir import curation, db, export
from mir.api import database, routes_curate
from mir.api.app import create_app
from mir.api.cli import migrate_command
from mir.api.config import ApiConfigError, ApiSettings, load_api_settings
from mir.api.database import open_report_db
from mir.api.passwords import hash_password
from mir.summarize import reset_summary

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

    def build(*, log_in: bool = True, **changes) -> TestClient:
        app = create_app(make_settings(mir_db, tmp_path, account, **changes))
        client = TestClient(app, raise_server_exceptions=False)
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
    assert r.status_code == 401 and r.json() == {"detail": "請先登入"}
    assert snapshot(mir_db) == before


@pytest.mark.parametrize("url, body", WRITE_CASES)
@pytest.mark.parametrize("headers", [{}, {"X-MIR-Request": "0"}, {"X-MIR-Request": "true"}])
def test_write_without_custom_header_rejected(client, mir_db, url, body, headers, capsys):
    """7."""
    add_report(client, 1)
    before = snapshot(mir_db)
    r = client.put(url, json=body, headers=headers)
    assert r.status_code == 403 and r.json() == {"detail": "缺少安全標頭，請從儀表板操作"}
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
    assert r.status_code == 403 and r.json() == {"detail": "請求來源不符，已拒絕"}
    assert snapshot(mir_db) == before


@pytest.mark.parametrize("url, body", WRITE_CASES)
@pytest.mark.parametrize("headers", [
    {"Origin": "http://testserver"},
    {"Origin": "https://testserver"},                        # a proxy may terminate https
    {"Origin": "http://testserver:80"},
    {"Origin": "https://mir.example.com"},                   # listed in ALLOWED_ORIGINS
    {"Referer": "http://testserver/curate"},
    {},
])
def test_write_allowed_origins(make_client, url, body, headers):
    """9."""
    client = make_client(allowed_origins=("https://mir.example.com",))
    add_report(client, 1)
    r = client.put(url, json=body, headers={**CSRF, **headers})
    assert r.status_code == 200, r.text


def settings_env(account: dict, **extra) -> dict:
    return {"MIR_ADMIN_USERNAME": account["username"], "MIR_ADMIN_PASSWORD_HASH": account["password_hash"],
            "MIR_SESSION_PEPPER": account["pepper"], **extra}


def test_allowed_origins_setting(account):
    env = settings_env(account, ALLOWED_ORIGINS=" https://MIR.example.com:443/ , http://127.0.0.1:5173")
    assert load_api_settings(env).allowed_origins == ("https://mir.example.com", "http://127.0.0.1:5173")
    assert load_api_settings(settings_env(account)).allowed_origins == ()


@pytest.mark.parametrize("value", ["*", "https://*.example.com", "mir.example.com", "ftp://mir.example.com",
                                   "https://mir.example.com/app", "https://user@mir.example.com",
                                   "https://mir.example.com?x=1", "https://", "null"])
def test_allowed_origins_setting_rejects_bad_values(account, value):
    """10."""
    with pytest.raises(ApiConfigError, match="ALLOWED_ORIGINS"):
        load_api_settings(settings_env(account, ALLOWED_ORIGINS=value))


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


def test_unknown_report_404(client, mir_db):
    """14."""
    before = snapshot(mir_db)
    for r in (decide(client, "adopted", 999), decide(client, "undecided", 999),
              classify(client, {"category": "Competitors"}, 999), classify(client, {"library": None}, 999),
              client.get(HISTORY_URL.format(999))):
        assert r.status_code == 404 and r.json() == {"detail": "找不到這篇報告"}
    assert snapshot(mir_db) == before


def test_adopt_excluded_report_409(client, mir_db):
    """15."""
    add_report(client, 1, status="excluded", summary=None)
    before = snapshot(mir_db)
    r = decide(client, "adopted")
    assert r.status_code == 409 and r.json() == {"detail": "這篇已被系統排除，不能採用"}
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
    assert r.status_code == 409 and r.json() == {"detail": "這是僅限內部使用的文件，不能移到 Public source"}
    assert snapshot(mir_db) == before                             # nothing half saved
    r = classify(client, {"category": "Technology"})
    assert r.status_code == 200 and r.json()["curation"]["internal_only"] is True
    assert classify(client, {"library": "Internal Insight"}).status_code == 200


def test_internal_only_cannot_revert_into_public(client, mir_db):
    """20. Going back to an automatic value of Public source would publish it too."""
    add_report(client, 1, internal_only=True, library="Public source")
    assert classify(client, {"library": None}).status_code == 200         # nothing to revert: no change
    classify(client, {"library": "Internal Insight"})
    before = snapshot(mir_db)
    assert classify(client, {"library": None}).status_code == 409
    assert snapshot(mir_db) == before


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
    assert set(adopted) == set(old[2]) | {"readers", "curation", "warnings"}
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


@pytest.mark.parametrize("library, category, expected", [
    ("Public source", "Competitors", ("Public source", "Competitors")),
    ("Internal Insight", None, ("Internal Insight", "未分類")),
    (None, "Technology", ("未分類", "Technology")),
    ("../..", "..\\..", ("未分類", "未分類")),
    ("public source", "Sales", ("未分類", "未分類")),
])
def test_export_folders_come_only_from_fixed_lists(library, category, expected):
    assert export.folder_names(library, category) == expected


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
    assert r.json() == {"detail": "系統忙碌（資料正在更新，可能正在跑品質檢查），這次沒有儲存，請稍後再試"}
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
    assert r.status_code == 500 and r.json() == {"detail": "伺服器內部錯誤，已記錄。請稍後再試"}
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
