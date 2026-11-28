"""Tests for the s21 curation API (docs/planning/s21_backend_plan.md, section 9).

Everything runs on temporary SQLite files with a login account generated at
runtime: no real .env, mir.db or data/ is read, nothing goes to the internet,
nothing costs money.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from mir import db
from mir.api import database
from mir.api.cli import migrate_command
from mir.api.config import ApiConfigError, ApiSettings
from mir.api.database import open_report_db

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
