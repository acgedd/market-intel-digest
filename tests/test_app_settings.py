"""s23 Task S1: schedule config, app_settings table, run settings, topic switches, migrate.

Temporary SQLite only: no network, no cost.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from mir import db
from mir.api import database
from mir.api.cli import migrate_command
from mir.api.config import ApiConfigError, ApiSettings
from mir.api.database import open_report_db
from mir.app_settings import (RunSettings, defaults_as_settings, effective_topics, load_run_settings, save_run_settings,
                              topic_is_enabled, validate_run_settings)
from mir.keywords import KeywordConfig, Topic
from mir.settings import SettingsError, load_schedule_settings
from tests.test_curate_api import make_old_db, sqlite_url, table_names

DEFAULTS = load_schedule_settings()
T1 = datetime(2026, 12, 3, 10, 0, 0, 123456, tzinfo=UTC)
T2 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)
T3 = datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC)


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'settings.db').as_posix()}"))


def load(engine) -> RunSettings:
    with Session(engine) as session:
        return load_run_settings(session, DEFAULTS)


def save(engine, new: RunSettings, now: datetime, by: str = "client") -> RunSettings:
    with Session(engine) as session, session.begin():
        return save_run_settings(session, new, by=by, now=now, defaults=DEFAULTS)


def topic(topic_id: str, priority: str) -> Topic:
    return Topic(id=topic_id, category="Market Trend", subcategory="", topic_en=topic_id, topic_zh=topic_id,
                 keywords_en=("x",), keywords_zh=(), priority=priority, product_lines=(), readers=(), note="")


# ---------- config/schedule.toml ----------

def test_schedule_config_loads():
    s = load_schedule_settings()
    assert (s.timezone, s.enabled, s.weekday, s.hour, s.minute) == ("Asia/Taipei", False, 0, 3, 0)
    assert (s.monthly_ai_budget_usd, s.max_searches_per_run, s.max_cost_usd_per_run) == (10.0, 150, 3.0)
    assert s.default_enabled_priorities == ("P1",)
    assert (s.max_extract_retries, s.check_interval_seconds) == (3, 60)


VALID = """timezone = "Asia/Taipei"
enabled = false
weekday = 0
hour = 3
minute = 0
monthly_ai_budget_usd = 10.0
max_searches_per_run = 150
max_cost_usd_per_run = 3.0
default_enabled_priorities = ["P1"]
max_extract_retries = 3
check_interval_seconds = 60
"""


def write(tmp_path, text):
    path = tmp_path / "schedule.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_custom_file(tmp_path):
    s = load_schedule_settings(write(tmp_path, VALID.replace("weekday = 0", "weekday = 6")))
    assert s.weekday == 6


@pytest.mark.parametrize("old, new, key", [
    ("weekday = 0", "weekday = 7", "weekday"),
    ("hour = 3", "hour = 24", "hour"),
    ("minute = 0", "minute = -1", "minute"),
    ("enabled = false", 'enabled = "no"', "enabled"),
    ('timezone = "Asia/Taipei"', 'timezone = "Mars/Base"', "timezone"),
    ("monthly_ai_budget_usd = 10.0", "monthly_ai_budget_usd = -1", "monthly_ai_budget_usd"),
    ("max_searches_per_run = 150", "max_searches_per_run = 0", "max_searches_per_run"),
    ("max_cost_usd_per_run = 3.0", "max_cost_usd_per_run = 0", "max_cost_usd_per_run"),
    ('default_enabled_priorities = ["P1"]', 'default_enabled_priorities = ["P9"]', "default_enabled_priorities"),
    ("max_extract_retries = 3", "max_extract_retries = -1", "max_extract_retries"),
    ("check_interval_seconds = 60", "check_interval_seconds = 0", "check_interval_seconds"),
])
def test_bad_schedule_config_names_key(tmp_path, old, new, key):
    with pytest.raises(SettingsError) as err:
        load_schedule_settings(write(tmp_path, VALID.replace(old, new)))
    assert "schedule.toml" in str(err.value) and key in str(err.value)


def test_missing_key_names_it(tmp_path):
    with pytest.raises(SettingsError, match="hour"):
        load_schedule_settings(write(tmp_path, VALID.replace("hour = 3\n", "")))


# ---------- run settings ----------

def test_no_row_means_defaults(engine):
    s = load(engine)
    assert (s.enabled, s.weekday, s.hour, s.minute) == (False, 0, 3, 0)
    assert (s.monthly_ai_budget_usd, s.max_searches_per_run, s.max_cost_usd_per_run) == (10.0, 150, 3.0)
    assert s.topic_enabled == {} and s.schedule_since is None and s.updated_at is None


def test_save_and_load_round_trip(engine):
    new = replace(load(engine), enabled=True, hour=5, monthly_ai_budget_usd=7.5, max_searches_per_run=20,
                  max_cost_usd_per_run=1.25, topic_enabled={"MT-01": False})
    saved = save(engine, new, T1, by="client@example.com")
    assert saved.updated_at == datetime(2026, 12, 3, 10, 0, 0, 123000)        # UTC, whole milliseconds
    assert load(engine) == saved
    with Session(engine) as session:
        row = session.get(db.AppSetting, "run")
        assert row.updated_by == "client@example.com" and row.updated_at == saved.updated_at


def test_save_sets_schedule_since_only_on_enable_or_time_change(engine):
    base = replace(load(engine), enabled=True)
    first = save(engine, base, T1)
    assert first.schedule_since == first.updated_at                           # switched on
    only_limits = save(engine, replace(first, monthly_ai_budget_usd=4.0, max_searches_per_run=9), T2)
    assert only_limits.schedule_since == first.schedule_since and only_limits.updated_at != first.updated_at
    only_topics = save(engine, replace(only_limits, topic_enabled={"MT-01": True}), T2)
    assert only_topics.schedule_since == first.schedule_since
    retimed = save(engine, replace(only_topics, hour=4), T3)
    assert retimed.schedule_since == retimed.updated_at == datetime(2026, 12, 5, 10, 0, 0)
    off = save(engine, replace(retimed, enabled=False), T3)
    assert off.schedule_since == retimed.schedule_since                       # switching off does not move it
    on_again = save(engine, replace(off, enabled=True), datetime(2026, 12, 6, tzinfo=UTC))
    assert on_again.schedule_since == datetime(2026, 12, 6)


def test_schedule_since_from_the_caller_is_ignored(engine):
    forged = replace(load(engine), enabled=False, schedule_since=datetime(2030, 1, 1))
    assert save(engine, forged, T1).schedule_since is None


def test_save_updates_the_one_row(engine):
    first = save(engine, replace(load(engine), hour=4), T1)
    save(engine, replace(first, hour=5), T2)
    with Session(engine) as session:
        assert session.query(db.AppSetting).count() == 1


def test_bad_stored_value_is_reported(engine):
    with Session(engine) as session, session.begin():
        session.add(db.AppSetting(key="run", value={"hour": "late"}, updated_at=datetime(2026, 12, 1)))
    with pytest.raises(ValueError, match="hour"):
        load(engine)


@pytest.mark.parametrize("field, value", [
    ("weekday", 7), ("weekday", -1), ("hour", 24), ("minute", 60), ("minute", -1),
    ("monthly_ai_budget_usd", -0.01), ("monthly_ai_budget_usd", 1000.01),
    ("max_searches_per_run", 0), ("max_searches_per_run", 1001),
    ("max_cost_usd_per_run", 0.09), ("max_cost_usd_per_run", 50.5),
    ("hour", True), ("hour", 3.5), ("monthly_ai_budget_usd", "10"), ("max_searches_per_run", 10.0),
    ("enabled", 1),
])
def test_save_rejects_out_of_range_values(engine, field, value):
    with pytest.raises(ValueError, match=field):
        save(engine, replace(load(engine), **{field: value}), T1)
    with Session(engine) as session:
        assert session.get(db.AppSetting, "run") is None            # nothing was written


@pytest.mark.parametrize("field, value", [
    ("weekday", 6), ("hour", 23), ("minute", 59), ("monthly_ai_budget_usd", 0), ("monthly_ai_budget_usd", 1000),
    ("max_searches_per_run", 1), ("max_searches_per_run", 1000), ("max_cost_usd_per_run", 0.1),
    ("max_cost_usd_per_run", 50),
])
def test_save_accepts_the_range_edges(engine, field, value):
    assert getattr(save(engine, replace(load(engine), **{field: value}), T1), field) == value


def test_save_rejects_a_bad_topic_map(engine):
    with pytest.raises(ValueError, match="topic_enabled"):
        save(engine, replace(load(engine), topic_enabled={"MT-01": "yes"}), T1)


# ---------- topics ----------

def test_effective_topics_defaults_and_overrides():
    config = KeywordConfig(topics=[topic("P1-x", "P1"), topic("P1-y", "P1"), topic("P2-x", "P2"),
                                   topic("P3-x", "P3")], product_lines=[], exclusions=[])
    plain = RunSettings(False, 0, 3, 0, 10.0, 150, 3.0, {}, None, None)
    assert [t.id for t in effective_topics(config, plain, DEFAULTS)] == ["P1-x", "P1-y"]
    changed = replace(plain, topic_enabled={"P2-x": True, "P1-y": False})
    assert [t.id for t in effective_topics(config, changed, DEFAULTS)] == ["P1-x", "P2-x"]
    assert topic_is_enabled(config.topics[3], changed, DEFAULTS) is False
    more = replace(DEFAULTS, default_enabled_priorities=("P1", "P3"))
    assert [t.id for t in effective_topics(config, plain, more)] == ["P1-x", "P1-y", "P3-x"]


# ---------- tables and migrate ----------

def test_tables_and_columns():
    assert db.AppSetting.__table__ in database.REQUIRED_TABLES and db.ScheduledRun.__table__ in database.REQUIRED_TABLES
    assert {c.name for c in db.AppSetting.__table__.columns} == {"key", "value", "updated_at", "updated_by"}
    assert [c.name for c in db.AppSetting.__table__.primary_key.columns] == ["key"]
    assert {c.name for c in db.ScheduledRun.__table__.columns} == {
        "id", "trigger", "slot", "status", "run_id", "pid", "started_at", "finished_at", "message",
        "requested_by"}


def test_scheduled_run_row_round_trip(engine):
    with Session(engine) as session, session.begin():
        session.add(db.ScheduledRun(trigger="schedule", slot=datetime(2026, 12, 6, 19, 0), status="running",
                                    pid=123, started_at=datetime(2026, 12, 6, 19, 0, 5)))
    with Session(engine) as session:
        row = session.query(db.ScheduledRun).one()
        assert (row.trigger, row.status, row.pid, row.finished_at, row.run_id) == ("schedule", "running", 123,
                                                                                    None, None)


def test_migrate_adds_s23_tables(tmp_path):
    path = tmp_path / "old.db"
    make_old_db(path)
    from sqlalchemy import create_engine
    engine = create_engine(sqlite_url(path))
    # a database as it was after s22: every table except the two new ones
    db.Base.metadata.create_all(engine, tables=[db.ReportCuration.__table__, db.CurationHistory.__table__,
                                                db.NewsletterDraft.__table__])
    engine.dispose()
    assert not {"app_settings", "scheduled_runs"} & table_names(path)
    with pytest.raises(ApiConfigError, match="app_settings"):
        open_report_db(ApiSettings(db_path=path))
    lines: list[str] = []
    assert migrate_command({"MIR_DB_PATH": str(path)}, out=lines.append) == 0, lines
    assert {"app_settings", "scheduled_runs"} <= table_names(path)
    open_report_db(ApiSettings(db_path=path))                # the API accepts it now


# ---------- A1 review fixes ----------

@pytest.mark.parametrize("field", ["monthly_ai_budget_usd", "max_cost_usd_per_run", "max_searches_per_run"])
def test_a_huge_integer_is_a_value_error_not_an_overflow(field):
    bad = replace(defaults_as_settings(DEFAULTS), **{field: 10 ** 400})
    with pytest.raises(ValueError, match=field):
        validate_run_settings(bad)


def test_every_save_gets_a_later_stamp(engine):
    base = defaults_as_settings(DEFAULTS)
    first = save(engine, base, T1)
    second = save(engine, replace(base, hour=5), T1)                 # the same clock reading
    third = save(engine, replace(base, hour=6), T1 - timedelta(hours=1))      # a clock that went back
    assert first.updated_at < second.updated_at < third.updated_at
    assert second.updated_at - first.updated_at == timedelta(milliseconds=1)
    assert load(engine).updated_at == third.updated_at


def test_a_damaged_row_is_replaced_only_when_the_caller_says_so(engine):
    with Session(engine) as session, session.begin():
        session.add(db.AppSetting(key="run", value={"hour": "late"}, updated_at=T1.replace(tzinfo=None), updated_by="x"))
    with pytest.raises(ValueError):
        load(engine)
    with pytest.raises(ValueError):
        save(engine, defaults_as_settings(DEFAULTS), T2)
    with Session(engine) as session, session.begin():
        saved = save_run_settings(session, replace(defaults_as_settings(DEFAULTS), hour=4), by="client", now=T2,
                                  defaults=DEFAULTS, damaged_ok=True)
    assert saved.hour == 4 and load(engine).hour == 4
