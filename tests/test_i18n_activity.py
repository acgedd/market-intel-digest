"""i18n, backend side, part 3: the activity_log columns, migrate, and the pipeline's reason codes
(docs/features/i18n.feature L-07, L-12; docs/planning/i18n_plan.md 3.2 and 3.4).

- activity_log gets two nullable columns: reason_code (text) and reason_params (JSON text).
- db.log_activity(..., reason_code=None, reason_params=None) stores them; the old `reason` text is still written.
- python -m mir.api migrate adds the columns to a database from before this change (with a backup, nothing else
  touched); the API refuses such a database until it is migrated, like every earlier schema change.
- The steps of the pipeline that write a reason also write a code.
No network, no cost, temporary SQLite only.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import pytest
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from mir import db
from mir.api.cli import migrate_command
from mir.api.config import ApiConfigError, ApiSettings
from mir.api.database import open_report_db
from tests.i18n_codes import CODE_PATTERN
from tests.test_pipeline import ARTICLE, SUMMARY, FakeLLM, FakeTavily, fake_fetcher, run, verdict

NEW_COLUMNS = ("reason_code", "reason_params")


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'i.db').as_posix()}"))


def row_of(engine, row_id: int) -> db.ActivityLog:
    with Session(engine) as session:
        return session.get(db.ActivityLog, row_id)


# ---------- the columns and log_activity ----------

def test_l12_activity_log_has_two_nullable_columns(engine):
    columns = {c["name"]: c for c in inspect(engine).get_columns("activity_log")}
    for name in NEW_COLUMNS:
        assert name in columns, name
        assert columns[name]["nullable"] is True, name


def test_l07_log_activity_stores_code_and_params_as_json(engine):
    rid = db.log_activity("search_run", reason="搜尋完成", reason_code="activity.search_done",
                          reason_params={"found": 12, "kept": 5}, engine=engine)
    row = row_of(engine, rid)
    assert row.reason == "搜尋完成" and row.reason_code == "activity.search_done"
    assert isinstance(row.reason_params, str) and json.loads(row.reason_params) == {"found": 12, "kept": 5}


def test_l07_without_a_code_both_are_null(engine):
    row = row_of(engine, db.log_activity("dev_fake", reason="plain", engine=engine))
    assert row.reason_code is None and row.reason_params is None


def test_l07_a_code_without_params_is_fine(engine):
    row = row_of(engine, db.log_activity("dev_fake", reason="x", reason_code="activity.sample", engine=engine))
    assert row.reason_code == "activity.sample" and row.reason_params is None


def test_l07_non_ascii_params_survive(engine):
    rid = db.log_activity("dev_fake", reason="x", reason_code="activity.sample", reason_params={"topic": "工業交換器"}, engine=engine)
    assert json.loads(row_of(engine, rid).reason_params) == {"topic": "工業交換器"}


def test_l07_a_key_in_params_is_masked_like_a_key_in_reason(engine):
    fake = "sk-" + "ant-" + "api03-" + "ABCDEFGHIJKLMNOP"      # built at runtime: no key-shaped text in git
    rid = db.log_activity("dev_fake", reason="x", reason_code="activity.sample", reason_params={"note": fake}, engine=engine)
    assert fake not in (row_of(engine, rid).reason_params or "")


def test_l07_an_error_row_can_have_a_code_too(engine):
    rid = db.log_activity("extract", error="HTTP 404", reason="x", reason_code="activity.extract_failed",
                          reason_params={"status": 404}, engine=engine)
    row = row_of(engine, rid)
    assert row.status == "error" and row.reason_code == "activity.extract_failed"


# ---------- migrate ----------

def make_pre_i18n_db(path: Path) -> None:
    """A database as it was before this change: complete, but activity_log has no reason_code / reason_params."""
    engine = db.init_db(db.get_engine(f"sqlite:///{path.as_posix()}"))
    db.log_activity("search_run", reason="舊的原因", engine=engine)
    engine.dispose()
    con = sqlite3.connect(path)
    try:
        existing = {r[1] for r in con.execute("PRAGMA table_info(activity_log)")}
        for name in NEW_COLUMNS:
            if name in existing:
                con.execute(f"ALTER TABLE activity_log DROP COLUMN {name}")
        con.commit()
    finally:
        con.close()


def columns_of(path: Path) -> set[str]:
    con = sqlite3.connect(path)
    try:
        return {r[1] for r in con.execute("PRAGMA table_info(activity_log)")}
    finally:
        con.close()


def run_migrate(path: Path) -> tuple[int, str]:
    lines: list[str] = []
    return migrate_command({"MIR_DB_PATH": str(path)}, out=lines.append), "\n".join(lines)


def test_l12_the_api_refuses_a_database_without_the_new_columns(tmp_path):
    path = tmp_path / "old.db"
    make_pre_i18n_db(path)
    assert not set(NEW_COLUMNS) & columns_of(path)
    with pytest.raises(ApiConfigError, match="migrate"):
        open_report_db(ApiSettings(db_path=path))


def test_l12_migrate_adds_both_columns_with_a_backup_and_keeps_the_old_rows(tmp_path):
    path = tmp_path / "old.db"
    make_pre_i18n_db(path)
    code, out = run_migrate(path)
    assert code == 0, out
    assert set(NEW_COLUMNS) <= columns_of(path)
    assert "activity_log.reason_code" in out and "activity_log.reason_params" in out
    [backup] = sorted(path.parent.glob("old.before-migrate-*.db"))
    assert not set(NEW_COLUMNS) & columns_of(backup)                       # the backup is the old structure
    con = sqlite3.connect(path)
    try:
        rows = con.execute("SELECT step, reason, reason_code, reason_params FROM activity_log WHERE step = 'search_run'").fetchall()
    finally:
        con.close()
    assert rows == [("search_run", "舊的原因", None, None)]                 # the old row is as it was
    open_report_db(ApiSettings(db_path=path))                              # and the API starts now


def test_l12_migrate_twice_does_nothing_the_second_time(tmp_path):
    path = tmp_path / "old.db"
    make_pre_i18n_db(path)
    assert run_migrate(path)[0] == 0
    code, out = run_migrate(path)
    assert code == 0 and "不需要升級" in out
    assert len(list(path.parent.glob("old.before-migrate-*.db"))) == 1


def test_l07_an_old_row_is_listed_with_null_code_after_migrate(tmp_path):
    from fastapi.testclient import TestClient
    from tests.test_api import TEST_PASSWORD, TEST_USER, build_app, clock, make_settings, sleeps  # noqa: F401
    from tests.test_api import FakeClock
    path = tmp_path / "old.db"
    make_pre_i18n_db(path)
    assert run_migrate(path)[0] == 0
    app = build_app(make_settings(path, tmp_path), FakeClock(), [])
    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PASSWORD}).status_code == 204
        items = client.get("/api/activity?step=search_run").json()["items"]
    assert [(i["reason"], i["reason_code"], i["reason_params"]) for i in items] == [("舊的原因", None, None)]


# ---------- the pipeline writes codes ----------

REASON_STEPS = {"search_run", "filter_result", "filter_run", "summarize_result", "summarize_run", "quality_run",
                "pipeline_step", "pipeline_run"}


def run_the_pipeline(engine):
    tavily = FakeTavily([{"results": [
        {"url": "https://news.example/a", "title": "TSN Report", "content": "snippet a", "published_date": "2026-03-04"},
        {"url": "https://dataintelo.com/b", "title": "Paid", "content": "paid snippet", "published_date": "2026-06-01"}]}])
    fetcher = fake_fetcher({"https://news.example/a": httpx.Response(200, text=ARTICLE, headers={"content-type": "text/html"})})
    return run(engine, tavily, FakeLLM([verdict("高"), verdict("低")], [SUMMARY]), fetcher)


def test_l07_pipeline_rows_that_have_a_reason_also_have_a_code(engine):
    run_the_pipeline(engine)
    with Session(engine) as session:
        rows = list(session.scalars(select(db.ActivityLog).where(db.ActivityLog.step.in_(REASON_STEPS)).order_by(db.ActivityLog.id)))
    with_reason = [r for r in rows if r.reason]
    assert len({r.step for r in with_reason}) >= 6, [r.step for r in with_reason]       # not an empty check
    missing = [f"{r.id} {r.step}" for r in with_reason if not r.reason_code]
    assert missing == [], f"pipeline rows with a reason but no reason_code: {missing}"
    for r in with_reason:
        assert CODE_PATTERN.match(r.reason_code), (r.step, r.reason_code)
        assert r.reason_params is None or isinstance(json.loads(r.reason_params), dict), (r.step, r.reason_params)


def test_l07_pipeline_codes_differ_by_step(engine):
    """Not one code for everything: the search, the filter and the summary say different things."""
    run_the_pipeline(engine)
    with Session(engine) as session:
        by_step = {r.step: r.reason_code for r in session.scalars(select(db.ActivityLog)) if r.reason_code}
    assert len({by_step[s] for s in ("search_run", "filter_run", "summarize_run", "quality_run") if s in by_step}) >= 3


def test_l07_pipeline_reason_text_is_still_written(engine):
    """The old reason stays next to the code (an old front end, and the log file, keep reading it)."""
    run_the_pipeline(engine)
    with Session(engine) as session:
        [row] = list(session.scalars(select(db.ActivityLog).where(db.ActivityLog.step == "search_run")))
    assert row.reason and "topics=MT-01" in row.reason


def test_l07_pipeline_params_hold_numbers_not_paths_or_urls(engine):
    run_the_pipeline(engine)
    with Session(engine) as session:
        texts = [r.reason_params for r in session.scalars(select(db.ActivityLog)) if r.reason_params]
    assert texts, "no step wrote params"
    for text in texts:
        low = text.lower()
        assert "http" not in low and "\\\\" not in text and ".db" not in low and "select " not in low, text


def test_l07_a_failing_step_keeps_its_error_text_and_its_rows_have_codes(engine):
    """The error text stays as it is (data); a row that has a reason still gets a code, also when a step failed."""
    class Broken:
        def search(self, **_):
            raise type("InvalidAPIKeyError", (Exception,), {})("bad key")
    s = run(engine, Broken(), FakeLLM([], []), fake_fetcher({}))
    assert s.failed >= 1
    rows = db.recent_activity(run_id=s.run_id, engine=engine)
    errors = [r for r in rows if r.status == "error"]
    assert errors and all(r.error for r in errors)
    assert [f"{r.id} {r.step}" for r in rows if r.step in REASON_STEPS and r.reason and not r.reason_code] == []
