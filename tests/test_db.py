"""Tests for mir.db using a temporary SQLite file."""

from datetime import date

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from mir import db
from mir.db import ActivityLog, Report, init_db, log_activity, recent_activity


@pytest.fixture
def engine(tmp_path):
    return init_db(db.get_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}"))


def test_tables_created(engine):
    tables = set(inspect(engine).get_table_names())
    assert {"reports", "activity_log"} <= tables


def test_db_file_created_at_given_path(tmp_path):
    # Guards against Windows "C:" being URL-encoded into a wrong path.
    path = tmp_path / "where.db"
    init_db(db.get_engine(f"sqlite:///{path.as_posix()}"))
    assert path.exists()


def test_activity_log_has_required_columns(engine):
    # CLAUDE.md: 時間、步驟、關鍵字 ID、來源、結果數量、原因、tokens、錯誤
    cols = {c["name"] for c in inspect(engine).get_columns("activity_log")}
    required = {"created_at", "step", "keyword_id", "source", "result_count",
                "reason", "input_tokens", "output_tokens", "error"}
    assert required <= cols


def test_init_db_adds_new_columns_to_old_table(tmp_path):
    from sqlalchemy import text
    eng = db.get_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with eng.begin() as conn:  # simulate a reports table created before `snippet` existed
        conn.execute(text("CREATE TABLE reports (id INTEGER PRIMARY KEY, url VARCHAR(2048) UNIQUE, "
                          "status VARCHAR(32), internal_only BOOLEAN, created_at DATETIME, updated_at DATETIME)"))
    init_db(eng)
    cols = {c["name"] for c in inspect(eng).get_columns("reports")}
    assert {"snippet", "summary", "keyword_id"} <= cols


def test_init_db_is_idempotent(engine):
    init_db(engine)
    init_db(engine)
    assert "activity_log" in inspect(engine).get_table_names()


def test_log_activity_writes_all_fields(engine):
    run_id = db.new_run_id()
    row_id = log_activity(
        "search", run_id=run_id, keyword_id="MT-01", source="tavily",
        result_count=12, kept_count=5, reason="7 off-topic",
        input_tokens=100, output_tokens=20, cost_usd=0.001, engine=engine,
    )
    [row] = recent_activity(run_id=run_id, engine=engine)
    assert row.id == row_id
    assert (row.step, row.keyword_id, row.source) == ("search", "MT-01", "tavily")
    assert (row.result_count, row.kept_count) == (12, 5)
    assert (row.input_tokens, row.output_tokens, row.cost_usd) == (100, 20, 0.001)
    assert row.status == db.STATUS_OK
    assert row.error is None
    assert row.created_at is not None


def test_error_message_sets_error_status(engine):
    log_activity("extract", error="timeout after 30s", engine=engine)
    [row] = recent_activity(engine=engine)
    assert row.status == db.STATUS_ERROR
    assert row.error == "timeout after 30s"


def test_exception_object_is_formatted(engine):
    log_activity("search", error=ConnectionError("network down"), engine=engine)
    [row] = recent_activity(engine=engine)
    assert row.error == "ConnectionError: network down"
    assert row.status == db.STATUS_ERROR


def test_api_keys_are_masked(engine):
    log_activity(
        "search",
        reason="called with api_key=abc123secret",
        error="401 for key sk-ant-api03-ABCdef_123 and tvly-XYZ789abc",
        engine=engine,
    )
    [row] = recent_activity(engine=engine)
    assert "sk-ant-api03" not in row.error
    assert "tvly-XYZ789abc" not in row.error
    assert "abc123secret" not in row.reason
    assert "***" in row.error and "***" in row.reason


@pytest.mark.parametrize("kwargs", [
    {"step": ""},
    {"step": "   "},
    {"step": "search", "result_count": -1},
    {"step": "search", "kept_count": 1.5},
    {"step": "search", "input_tokens": -3},
    {"step": "search", "cost_usd": -0.1},
])
def test_invalid_arguments_raise(engine, kwargs):
    with pytest.raises(ValueError):
        log_activity(engine=engine, **kwargs)
    assert recent_activity(engine=engine) == []


def test_recent_activity_newest_first_and_filtered(engine):
    run_a, run_b = db.new_run_id(), db.new_run_id()
    log_activity("search", run_id=run_a, engine=engine)
    log_activity("filter", run_id=run_a, engine=engine)
    log_activity("search", run_id=run_b, engine=engine)
    assert [r.step for r in recent_activity(run_id=run_a, engine=engine)] == ["filter", "search"]
    assert len(recent_activity(engine=engine)) == 3
    assert len(recent_activity(limit=1, engine=engine)) == 1


def test_write_failure_is_not_silent(tmp_path, capsys):
    # Engine without tables: the insert fails, must raise and print to stderr.
    bare = db.get_engine(f"sqlite:///{(tmp_path / 'empty.db').as_posix()}")
    with pytest.raises(OperationalError):
        log_activity("search", engine=bare)
    assert "寫入失敗" in capsys.readouterr().err


def test_report_url_is_unique(engine):
    with Session(engine) as s, s.begin():
        s.add(Report(url="https://example.com/a", title="A", published_at=date(2026, 1, 2)))
    with pytest.raises(IntegrityError):
        with Session(engine) as s, s.begin():
            s.add(Report(url="https://example.com/a", title="A again"))


def test_report_defaults(engine):
    with Session(engine) as s, s.begin():
        s.add(Report(url="https://example.com/b"))
    with Session(engine) as s:
        r = s.query(Report).one()
        assert r.status == "new"
        assert r.internal_only is False
        assert r.created_at is not None


def test_relative_sqlite_path_resolves_to_project_root():
    resolved = db._resolve_url("sqlite:///mir.db")
    assert resolved.endswith((db.PROJECT_ROOT / "mir.db").as_posix())


def test_memory_url_untouched():
    assert db._resolve_url("sqlite:///:memory:") == "sqlite:///:memory:"


def test_redact_none():
    assert db.redact(None) is None
