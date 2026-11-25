"""Tests for the stage 2 backend API (docs/planning/stage2_backend_plan.md, section 7).

Everything runs on temporary SQLite files and test-only settings: no real .env,
mir.db or data/ is read, nothing goes to the internet, nothing costs money.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.routing import Mount

from mir import db
from mir.api.app import create_app
from mir.api.config import BACKUPS_DIR, ApiConfigError, ApiSettings
from mir.api.database import open_report_db

ALLOWED_NON_API = {"/docs", "/openapi.json"}


# ---------- fixtures ----------

@pytest.fixture
def mir_db(tmp_path) -> Path:
    path = tmp_path / "mir-test.db"
    db.init_db(db.get_engine(f"sqlite:///{path.as_posix()}"))
    return path


@pytest.fixture
def settings(mir_db) -> ApiSettings:
    return ApiSettings(db_path=mir_db)


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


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
