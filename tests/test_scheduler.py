"""s23 Task P1: weekly scheduler, stale-run reaping, spawn, and the scheduled-run command.

Fake spawn, fake `alive`, monkeypatched run_pipeline / run_extract. No real collection, no network, no cost.
The only real child process runs a harmless one-line Python command.
"""

from __future__ import annotations

import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir import db, scheduled_run, scheduler
from mir.api.app import create_app
from mir.api.config import ApiConfigError, load_api_settings
from mir.api.database import make_write_engine
from mir.app_settings import RunSettings, defaults_as_settings, load_run_settings, save_run_settings
from mir.db import ActivityLog, ScheduledRun
from mir.keywords import KeywordConfig, Topic
from mir.llm import MonthlyBudgetExceeded
from mir.scheduler import RunBusy, SchedulerLoop, due_slot, latest_slot, reap_stale, start_run
from mir.settings import load_schedule_settings
from tests.test_api import LOGIN_ENV, make_settings

DEFAULTS = load_schedule_settings()
TAIPEI = "Asia/Taipei"


def utc(*args) -> datetime:
    return datetime(*args)          # UTC without a time zone, like the database


def monday_settings(**changes) -> RunSettings:
    base = replace(defaults_as_settings(DEFAULTS), enabled=True, weekday=0, hour=3, minute=0)
    return replace(base, **changes)


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'sched.db').as_posix()}"))


@pytest.fixture
def writer(engine):
    return make_write_engine(engine, 5.0)


def runs(engine) -> list[ScheduledRun]:
    with Session(engine) as session:
        return list(session.scalars(select(ScheduledRun).order_by(ScheduledRun.id)))


def activity(engine, step: str) -> list[ActivityLog]:
    with Session(engine) as session:
        return list(session.scalars(select(ActivityLog).where(ActivityLog.step == step).order_by(ActivityLog.id)))


class FakeSpawn:
    def __init__(self, pid: int = 4242):
        self.pid, self.calls = pid, []

    def __call__(self, row_id: int) -> int:
        self.calls.append(row_id)
        return self.pid


# ---------- time slots ----------

def test_latest_slot_weekly_taiwan():
    # Tuesday 03:30 in Taipei: the latest slot is Monday 03:00 Taipei = Sunday 19:00 UTC
    now = utc(2026, 12, 7, 19, 30)
    assert latest_slot(monday_settings(), now) == utc(2026, 12, 6, 19, 0)
    # exactly at the slot counts as due
    assert latest_slot(monday_settings(), utc(2026, 12, 6, 19, 0)) == utc(2026, 12, 6, 19, 0)
    # one minute before it: the week before
    assert latest_slot(monday_settings(), utc(2026, 12, 6, 18, 59)) == utc(2026, 11, 29, 19, 0)


def test_latest_slot_off_returns_none():
    assert latest_slot(monday_settings(enabled=False), utc(2026, 12, 7, 19, 30)) is None


def test_next_slot_is_the_following_week_and_none_when_off():
    settings = monday_settings()
    assert scheduler.next_slot(settings, utc(2026, 12, 7, 19, 30)) == utc(2026, 12, 13, 19, 0)     # Tue 03:30 Taipei
    assert scheduler.next_slot(settings, utc(2026, 12, 6, 18, 59)) == utc(2026, 12, 6, 19, 0)      # Mon 02:59: today's
    assert scheduler.next_slot(settings, utc(2026, 12, 6, 19, 0)) == utc(2026, 12, 13, 19, 0)      # exactly on it
    assert scheduler.next_slot(monday_settings(enabled=False), utc(2026, 12, 7, 19, 30)) is None


def test_due_only_once_per_slot(engine):
    settings = monday_settings(schedule_since=utc(2026, 11, 1))
    now = utc(2026, 12, 7, 19, 30)
    with Session(engine) as session:
        slot = due_slot(session, settings, now)
        assert slot == utc(2026, 12, 6, 19, 0)
        session.add(ScheduledRun(trigger="schedule", slot=slot, status="ok", started_at=now))
        session.commit()
        assert due_slot(session, settings, now) is None


def test_slot_before_schedule_change_is_not_due(engine):
    """C8: switching the schedule on after this week's time has passed does not run it at once."""
    now = utc(2026, 12, 7, 19, 30)                      # Tuesday 03:30 Taipei; Monday's slot was 30 hours ago
    settings = monday_settings(schedule_since=utc(2026, 12, 7, 10, 0))      # switched on Monday afternoon
    with Session(engine) as session:
        assert due_slot(session, settings, now) is None
        # next week's slot arrives: now it is due
        assert due_slot(session, settings, utc(2026, 12, 13, 19, 0)) == utc(2026, 12, 13, 19, 0)
        # a slot exactly at schedule_since counts (>=)
        at = monday_settings(schedule_since=utc(2026, 12, 6, 19, 0))
        assert due_slot(session, at, now) == utc(2026, 12, 6, 19, 0)


def test_catch_up_only_latest_slot(engine):
    """Asleep for three weeks: only the most recent slot is returned, once."""
    settings = monday_settings(schedule_since=utc(2026, 11, 1))
    now = utc(2026, 12, 27, 5, 0)                       # three Mondays after 2026-12-06
    with Session(engine) as session:
        assert due_slot(session, settings, now) == utc(2026, 12, 20, 19, 0)


def test_floor_limits_a_schedule_that_was_never_saved(engine):
    """No schedule_since (enabled only by config): nothing before the server started is due."""
    settings = monday_settings(schedule_since=None)
    now = utc(2026, 12, 7, 19, 30)
    with Session(engine) as session:
        assert due_slot(session, settings, now, floor=utc(2026, 12, 7, 0, 0)) is None
        assert due_slot(session, settings, now) == utc(2026, 12, 6, 19, 0)


# ---------- start_run / reap ----------

def test_start_run_refuses_when_running(engine, writer):
    spawn = FakeSpawn()
    row = start_run(writer, trigger="manual", slot=None, by="client", now=utc(2026, 12, 7, 1, 0), spawn=spawn)
    assert row.status == "running" and row.pid == 4242 and spawn.calls == [row.id]
    with pytest.raises(RunBusy):
        start_run(writer, trigger="schedule", slot=utc(2026, 12, 6, 19, 0), by=None,
                  now=utc(2026, 12, 7, 1, 1), spawn=spawn)
    assert spawn.calls == [row.id] and len(runs(engine)) == 1
    start = activity(engine, "scheduled_run_start")
    assert len(start) == 1 and "manual" in (start[0].reason or "")


def test_start_run_commits_the_row_before_the_child_starts(engine, writer):
    """The child reads its row at once: it must already be committed when spawn is called."""
    seen = {}

    def spawn(row_id):
        with Session(engine) as session:
            row = session.get(ScheduledRun, row_id)
            seen["status"], seen["pid"] = row.status, row.pid
        return 77
    row = start_run(writer, trigger="manual", slot=None, by="client", now=utc(2026, 12, 7, 1, 0), spawn=spawn)
    assert seen == {"status": "running", "pid": None} and row.pid == 77


def test_start_run_spawn_failure_is_recorded_not_hidden(engine, writer):
    def spawn(_row_id):
        raise OSError("cannot start")
    with pytest.raises(OSError):
        start_run(writer, trigger="manual", slot=None, by="client", now=utc(2026, 12, 7, 1, 0), spawn=spawn)
    row = runs(engine)[0]
    assert row.status == "error" and "OSError" in row.message and row.finished_at is not None
    errors = activity(engine, "scheduled_run_end")
    assert errors and errors[0].status == "error"
    # the lock is free again: another run can start
    start_run(writer, trigger="manual", slot=None, by="client", now=utc(2026, 12, 7, 2, 0), spawn=FakeSpawn())


def test_reap_marks_dead_pid_interrupted(engine, writer):
    now = utc(2026, 12, 7, 5, 0)
    with Session(engine) as session, session.begin():
        session.add_all([
            ScheduledRun(trigger="schedule", slot=utc(2026, 12, 6, 19, 0), status="running", pid=111,
                         started_at=now - timedelta(hours=1)),
            ScheduledRun(trigger="manual", status="running", pid=222, started_at=now - timedelta(hours=1)),
            ScheduledRun(trigger="manual", status="ok", pid=333, started_at=now - timedelta(hours=3),
                         finished_at=now - timedelta(hours=2))])
    changed = reap_stale(writer, alive=lambda pid: pid == 222, now=now)
    assert changed == 1
    rows = runs(engine)
    assert rows[0].status == "interrupted" and rows[0].finished_at == now and rows[0].message
    assert rows[1].status == "running" and rows[1].finished_at is None        # still alive: untouched
    assert rows[2].status == "ok"
    end = activity(engine, "scheduled_run_end")
    assert len(end) == 1 and end[0].status == "error" and "interrupted" in (end[0].error or "")


def test_reap_frees_the_lock_so_the_next_run_can_start(engine, writer):
    now = utc(2026, 12, 7, 5, 0)
    with Session(engine) as session, session.begin():
        session.add(ScheduledRun(trigger="manual", status="running", pid=111, started_at=now - timedelta(hours=1)))
    with pytest.raises(RunBusy):
        start_run(writer, trigger="manual", slot=None, by=None, now=now, spawn=FakeSpawn())
    assert reap_stale(writer, alive=lambda _pid: False, now=now) == 1
    assert start_run(writer, trigger="manual", slot=None, by=None, now=now, spawn=FakeSpawn()).status == "running"


def test_reap_handles_a_row_that_never_got_a_pid_and_a_run_that_is_far_too_old(engine, writer):
    now = utc(2026, 12, 7, 5, 0)
    with Session(engine) as session, session.begin():
        session.add_all([
            ScheduledRun(trigger="manual", status="running", pid=None, started_at=now - timedelta(seconds=5)),
            ScheduledRun(trigger="manual", status="running", pid=None, started_at=now - timedelta(minutes=10)),
            ScheduledRun(trigger="manual", status="running", pid=555, started_at=now - timedelta(hours=30))])
    assert reap_stale(writer, alive=lambda _pid: True, now=now) == 2          # pid reuse can never hold the lock
    assert [r.status for r in runs(engine)] == ["running", "interrupted", "interrupted"]
    errors = " ".join(a.error for a in activity(engine, "scheduled_run_end"))
    assert "12 小時" in errors and "程序還在" in errors            # says the pid was still alive


def test_start_run_refuses_a_slot_that_already_has_a_row(engine, writer):
    """Re-checked inside the write transaction, not only by due_slot."""
    slot = utc(2026, 12, 6, 19, 0)
    first = start_run(writer, trigger="schedule", slot=slot, by=None, now=slot, spawn=FakeSpawn())
    with Session(engine) as session, session.begin():
        session.get(ScheduledRun, first.id).status = "ok"
    spawn = FakeSpawn()
    with pytest.raises(scheduler.SlotTaken):
        start_run(writer, trigger="schedule", slot=slot, by=None, now=slot, spawn=spawn)
    assert spawn.calls == [] and len(runs(engine)) == 1


def test_start_run_reports_a_taken_slot_before_a_busy_run(engine, writer):
    """A slot that already has a row is SlotTaken even when a run is going (the slot is not waiting for the lock)."""
    slot = utc(2026, 12, 6, 19, 0)
    with Session(engine) as session, session.begin():
        session.add(ScheduledRun(trigger="schedule", slot=slot, status="skipped", started_at=slot, finished_at=slot))
        session.add(ScheduledRun(trigger="manual", status="running", pid=9, started_at=slot))
    spawn = FakeSpawn()
    with pytest.raises(scheduler.SlotTaken):
        start_run(writer, trigger="schedule", slot=slot, by=None, now=slot, spawn=spawn)
    assert spawn.calls == []


def test_skip_does_not_add_a_second_row_for_the_same_slot(engine, writer):
    slot = utc(2026, 12, 6, 19, 0)
    loop = make_loop(engine, writer)
    loop._skip(slot, "已經有一次蒐集在執行（執行中）", slot)
    loop._skip(slot, "已經有一次蒐集在執行（執行中）", slot)
    assert [r.status for r in runs(engine)] == ["skipped"]
    assert len(activity(engine, "scheduler_skip")) == 1
    with Session(engine) as session, session.begin():          # a slot a run already used is not overwritten either
        other = utc(2026, 12, 13, 19, 0)
        session.add(ScheduledRun(trigger="schedule", slot=other, status="ok", started_at=other))
    loop._skip(other, "x", other)
    assert sorted(r.status for r in runs(engine)) == ["ok", "skipped"]


# ---------- the loop ----------

def make_loop(engine, writer, spawn=None, **kwargs):
    kwargs.setdefault("has_key", lambda _name: True)
    return SchedulerLoop(engine, writer, DEFAULTS, spawn or FakeSpawn(), alive=lambda _pid: True, **kwargs)


def save_settings(engine, settings: RunSettings, now: datetime) -> RunSettings:
    with Session(engine) as session, session.begin():
        return save_run_settings(session, settings, by="client", now=now, defaults=DEFAULTS)


def test_tick_starts_run_when_due(engine, writer):
    save_settings(engine, monday_settings(), utc(2026, 12, 1, 0, 0))       # switched on Dec 1 (after Nov 29's slot)
    spawn = FakeSpawn()
    loop = make_loop(engine, writer, spawn)
    assert loop.tick(utc(2026, 12, 6, 18, 0)) is None                 # Sunday 02:00 Taipei: Monday's slot not yet
    assert runs(engine) == []
    started = loop.tick(utc(2026, 12, 6, 19, 1))
    assert started is not None and started.trigger == "schedule" and started.slot == utc(2026, 12, 6, 19, 0)
    assert len(spawn.calls) == 1
    assert loop.tick(utc(2026, 12, 6, 19, 2)) is None                 # same slot: not again
    assert len(spawn.calls) == 1
    # a finished run does not bring the slot back
    with Session(engine) as session, session.begin():
        session.get(ScheduledRun, started.id).status = "ok"
    assert loop.tick(utc(2026, 12, 6, 20, 0)) is None and len(spawn.calls) == 1


def test_tick_does_nothing_when_the_schedule_is_off(engine, writer):
    spawn = FakeSpawn()
    assert make_loop(engine, writer, spawn).tick(utc(2026, 12, 7, 19, 30)) is None
    assert spawn.calls == []


def test_tick_logs_a_skip_once_when_a_run_is_busy(engine, writer):
    save_settings(engine, monday_settings(), utc(2026, 11, 20, 0, 0))
    with Session(engine) as session, session.begin():
        session.add(ScheduledRun(trigger="manual", status="running", pid=9, started_at=utc(2026, 12, 6, 18, 0)))
    spawn = FakeSpawn()
    loop = make_loop(engine, writer, spawn)
    assert loop.tick(utc(2026, 12, 6, 19, 1)) is None
    assert loop.tick(utc(2026, 12, 6, 19, 2)) is None
    skips = activity(engine, "scheduler_skip")
    assert len(skips) == 1 and skips[0].reason and "執行中" in skips[0].reason
    assert spawn.calls == []
    skipped = [r for r in runs(engine) if r.status == "skipped"]
    assert len(skipped) == 1 and skipped[0].trigger == "schedule" and skipped[0].slot == utc(2026, 12, 6, 19, 0)
    assert skipped[0].finished_at is not None and "執行中" in skipped[0].message


def test_a_skipped_slot_stays_skipped_after_a_restart(engine, writer):
    """A slot skipped days ago must not run late, with a new server and an empty memory."""
    save_settings(engine, monday_settings(monthly_ai_budget_usd=1.0), utc(2026, 11, 20, 0, 0))
    with Session(engine) as session, session.begin():
        session.add(ActivityLog(step="filter_item", source="claude-haiku-5-5", cost_usd=1.5,
                                created_at=utc(2026, 12, 2, 0, 0), status="ok"))
    spawn = FakeSpawn()
    assert make_loop(engine, writer, spawn).tick(utc(2026, 12, 6, 19, 1)) is None
    save_settings(engine, monday_settings(monthly_ai_budget_usd=100.0), utc(2026, 11, 20, 0, 0))   # budget raised
    newer = make_loop(engine, writer, spawn)
    assert newer.tick(utc(2026, 12, 8, 10, 0)) is None and spawn.calls == []
    with Session(engine) as session:
        assert due_slot(session, load_run_settings(session, DEFAULTS), utc(2026, 12, 8, 10, 0)) is None


def test_skip_falls_back_to_memory_when_the_row_cannot_be_written(engine, writer, monkeypatch):
    save_settings(engine, monday_settings(), utc(2026, 11, 20, 0, 0))
    loop = make_loop(engine, writer)

    def busy(*_a, **_k):
        raise RunBusy("已經有一次蒐集在執行")

    real, calls = scheduler.write_session, []

    def broken(engine_):
        calls.append(1)
        if len(calls) == 2:                  # 1st call: reap_stale; 2nd: the skipped row
            raise RuntimeError("write failed")
        return real(engine_)
    monkeypatch.setattr(scheduler, "start_run", busy)
    monkeypatch.setattr(scheduler, "write_session", broken)
    assert loop.tick(utc(2026, 12, 6, 19, 1)) is None
    monkeypatch.setattr(scheduler, "write_session", real)
    assert loop.tick(utc(2026, 12, 6, 19, 2)) is None                   # remembered in memory: not logged again
    assert runs(engine) == [] and len(activity(engine, "scheduler_skip")) == 1
    errors = activity(engine, "scheduler_error")
    assert errors and "write failed" in errors[0].error


def test_tick_skips_when_the_monthly_budget_is_used_up(engine, writer):
    save_settings(engine, monday_settings(monthly_ai_budget_usd=1.0), utc(2026, 11, 20, 0, 0))
    with Session(engine) as session, session.begin():       # a real AI call row from earlier this month
        session.add(ActivityLog(step="filter_item", source="claude-haiku-5-5", cost_usd=1.5,
                                created_at=utc(2026, 12, 2, 0, 0), status="ok"))
    spawn = FakeSpawn()
    loop = make_loop(engine, writer, spawn)
    assert loop.tick(utc(2026, 12, 6, 19, 1)) is None
    assert loop.tick(utc(2026, 12, 6, 19, 2)) is None
    assert spawn.calls == [] and [r.status for r in runs(engine)] == ["skipped"]
    skips = activity(engine, "scheduler_skip")
    assert len(skips) == 1 and "本月 AI 花費" in (skips[0].reason or "")


@pytest.mark.parametrize("missing, text", [("ANTHROPIC_API_KEY", "沒有 AI key"), ("TAVILY_API_KEY", "沒有 Tavily key")])
def test_tick_skips_a_due_slot_when_a_key_is_missing(engine, writer, missing, text):
    save_settings(engine, monday_settings(), utc(2026, 11, 20, 0, 0))
    spawn = FakeSpawn()
    loop = make_loop(engine, writer, spawn, has_key=lambda name: name != missing)
    assert loop.tick(utc(2026, 12, 6, 19, 1)) is None
    assert loop.tick(utc(2026, 12, 6, 19, 2)) is None
    assert spawn.calls == []
    [row] = runs(engine)
    assert row.status == "skipped" and row.slot == utc(2026, 12, 6, 19, 0) and text in row.message
    skips = activity(engine, "scheduler_skip")
    assert len(skips) == 1 and text in skips[0].reason


def test_tick_runs_when_both_keys_are_there(engine, writer):
    save_settings(engine, monday_settings(), utc(2026, 11, 20, 0, 0))
    spawn = FakeSpawn()
    assert make_loop(engine, writer, spawn).tick(utc(2026, 12, 6, 19, 1)) is not None
    assert len(spawn.calls) == 1


def test_a_manual_start_writes_its_activity_row_with_the_run_row(engine, writer):
    row = start_run(writer, trigger="manual", slot=None, by="client", now=utc(2026, 12, 7, 1, 0), spawn=FakeSpawn())
    [logged] = activity(engine, "run_now")
    assert logged.status == "ok" and f"run {row.id}" in logged.reason and "client" in logged.reason
    assert "client" in activity(engine, "scheduled_run_start")[0].reason
    with Session(engine) as session, session.begin():
        session.get(ScheduledRun, row.id).status = "ok"

    def broken(_row_id):
        raise OSError("cannot start")
    with pytest.raises(OSError):
        start_run(writer, trigger="manual", slot=None, by="client", now=utc(2026, 12, 7, 2, 0), spawn=broken)
    assert len(activity(engine, "run_now")) == 2              # the press is on record even when the start failed
    assert [r.status for r in runs(engine)] == ["ok", "error"]


def test_next_slot_with_a_session_returns_a_slot_that_is_still_due(engine):
    settings = monday_settings()
    now = utc(2026, 12, 7, 19, 30)                   # Tue 03:30 Taipei; Monday's slot is Dec 6 19:00Z
    with Session(engine) as session:
        assert scheduler.next_slot(settings, now, session=session, floor=utc(2026, 12, 1)) == utc(2026, 12, 6, 19, 0)
        assert scheduler.next_slot(settings, now, session=session, floor=utc(2026, 12, 7)) == utc(2026, 12, 13, 19, 0)
    with Session(engine) as session, session.begin():
        session.add(ScheduledRun(trigger="schedule", slot=utc(2026, 12, 6, 19, 0), status="ok",
                                 started_at=utc(2026, 12, 6, 19, 0)))
    with Session(engine) as session:                  # the slot has its row: the next one is the following week
        assert scheduler.next_slot(settings, now, session=session, floor=utc(2026, 12, 1)) == utc(2026, 12, 13, 19, 0)
        assert scheduler.next_slot(monday_settings(enabled=False), now, session=session) is None


def test_tick_error_is_logged_and_the_loop_continues(engine, writer, monkeypatch):
    save_settings(engine, monday_settings(), utc(2026, 11, 20, 0, 0))

    def boom(*_a, **_k):
        raise RuntimeError("settings unreadable")
    monkeypatch.setattr(scheduler, "load_run_settings", boom)
    loop = make_loop(engine, writer)
    assert loop.tick(utc(2026, 12, 6, 19, 1)) is None                  # does not raise
    errors = activity(engine, "scheduler_error")
    assert len(errors) == 1 and errors[0].status == "error" and "RuntimeError" in errors[0].error
    loop.tick(utc(2026, 12, 6, 19, 2))                                  # the same error again: not logged again
    assert len(activity(engine, "scheduler_error")) == 1


def test_loop_thread_start_and_stop(engine, writer):
    ticks = []
    loop = make_loop(engine, writer, interval=0.05)
    loop.tick = lambda now=None: ticks.append(1)
    loop.start()
    deadline = time.monotonic() + 3
    while len(ticks) < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(ticks) >= 2 and loop.is_running()
    loop.stop()
    assert not loop.is_running()
    count = len(ticks)
    time.sleep(0.15)
    assert len(ticks) == count


# ---------- spawn and pid_alive ----------

def test_pid_alive_for_this_process_and_a_finished_one():
    import os
    assert scheduler.pid_alive(os.getpid()) is True
    proc = __import__("subprocess").Popen([sys.executable, "-c", "pass"])
    proc.wait()
    deadline = time.monotonic() + 5
    while scheduler.pid_alive(proc.pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert scheduler.pid_alive(proc.pid) is False


def test_spawn_runs_a_child_with_explicit_environment_and_a_log(tmp_path, monkeypatch):
    code = ("import os; print('DB=' + os.environ['DATABASE_URL']); print('KW=' + os.environ.get('MIR_KEYWORDS', '')); "
            "print('PP=' + os.environ['PYTHONPATH']); print('ENC=' + os.environ['PYTHONIOENCODING'])")
    monkeypatch.setattr(scheduler, "child_command", lambda row_id: [sys.executable, "-c", code, str(row_id)])
    db_path = tmp_path / "data" / "mir.db"
    db_path.parent.mkdir()
    keywords = tmp_path / "data" / "keywords.json"
    pid = scheduler.spawn_scheduled_run(7, db_path, keywords)
    deadline = time.monotonic() + 15
    while scheduler.pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    text = (db_path.parent / "scheduled_runs.log").read_text(encoding="utf-8")
    assert f"DB=sqlite:///{db_path.resolve().as_posix()}" in text
    assert f"KW={keywords.resolve()}" in text
    assert f"PP={scheduler.PROJECT_ROOT / 'src'}" in text and "ENC=utf-8" in text
    # without a keywords path, MIR_KEYWORDS is not set by us
    monkeypatch.delenv("MIR_KEYWORDS", raising=False)
    pid = scheduler.spawn_scheduled_run(8, db_path, None)
    while scheduler.pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "KW=\n" in (db_path.parent / "scheduled_runs.log").read_text(encoding="utf-8")


def test_tick_drops_finished_children(engine, writer):
    import subprocess
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    scheduler._children[proc.pid] = proc
    make_loop(engine, writer).tick(utc(2026, 12, 7, 19, 30))
    assert proc.pid not in scheduler._children


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_api_calls_declare_their_types():
    assert scheduler._windows_pid_alive(__import__("os").getpid()) is True
    k = scheduler._kernel32()
    for fn in (k.OpenProcess, k.GetExitCodeProcess, k.CloseHandle):
        assert fn.argtypes is not None and fn.restype is not None


def test_child_command_is_the_scheduled_run_module():
    cmd = scheduler.child_command(12)
    assert cmd == [sys.executable, "-m", "mir", "scheduled-run", "--row", "12"]


# ---------- scheduled-run command ----------

def topic(topic_id: str, priority: str) -> Topic:
    return Topic(id=topic_id, category="Market Trend", subcategory="", topic_en=topic_id, topic_zh=topic_id,
                 keywords_en=("x",), keywords_zh=(), priority=priority, product_lines=(), readers=(), note="")


KEYWORDS = KeywordConfig(topics=[topic("MT-01", "P1"), topic("MT-02", "P2"), topic("MT-03", "P1")],
                         product_lines=[], exclusions=[])


@dataclass
class FakePipelineResult:
    run_id: str = ""
    new_report_ids: list = field(default_factory=lambda: [1, 2, 3])
    searches: int = 6
    summarized_ids: list = field(default_factory=lambda: [1, 2])
    steps: list = field(default_factory=list)
    cost_usd: float = 1.25
    failed: int = 0


@dataclass
class FakeStep:
    name: str
    error: str | None = None
    count: int = 0
    failed: int = 0
    cost_usd: float = 0.0
    detail: str = ""
    skipped: bool = False


@dataclass
class FakeExtractResult:
    run_id: str = ""
    counts: Counter = field(default_factory=lambda: Counter({"ok": 2, "failed": 1}))
    report_ids: list = field(default_factory=lambda: [5, 6, 7])

    @property
    def total(self):
        return sum(self.counts.values())


@pytest.fixture
def child(engine, monkeypatch):
    """A running scheduled_runs row plus fakes for everything the command calls."""
    calls = {}

    def fake_pipeline(topic_ids=None, **kwargs):
        calls["pipeline"] = {"topics": topic_ids, **kwargs}
        return calls.get("pipeline_result") or FakePipelineResult(run_id=kwargs["run_id"])

    def fake_extract(**kwargs):
        calls["extract"] = kwargs
        return FakeExtractResult(run_id=kwargs["run_id"])

    monkeypatch.setattr(scheduled_run, "run_pipeline", fake_pipeline)
    monkeypatch.setattr(scheduled_run, "run_extract", fake_extract)
    monkeypatch.setattr(scheduled_run, "load_pipeline_keywords", lambda: KEYWORDS)
    with Session(engine) as session, session.begin():
        row = ScheduledRun(trigger="manual", status="running", pid=1, started_at=utc(2026, 12, 7, 1, 0))
        session.add(row)
        session.flush()
        row_id = row.id
    calls["row_id"] = row_id
    return calls


def test_scheduled_run_uses_enabled_topics_and_limits(engine, child):
    save_settings(engine, monday_settings(max_searches_per_run=77, max_cost_usd_per_run=2.5,
                                          topic_enabled={"MT-03": False, "MT-02": True}), utc(2026, 11, 20, 0, 0))
    code = scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None)
    assert code == 0
    p = child["pipeline"]
    assert p["topics"] == ["MT-01", "MT-02"]                    # MT-03 switched off, MT-02 (P2) switched on
    assert p["all_pending"] is True and p["max_cost"] == 2.5 and p["max_searches"] == 77
    assert p["engine"] is engine and p["config"] is KEYWORDS
    e = child["extract"]
    assert e["retry_failed"] is True and e["max_retries"] == DEFAULTS.max_extract_retries
    assert e["run_id"] == p["run_id"] and e["engine"] is engine      # one run_id for the whole run
    row = runs(engine)[0]
    assert row.status == "ok" and row.run_id == p["run_id"] and row.finished_at is not None
    assert "3" in row.message and "1.25" in row.message                # new reports, cost
    end = activity(engine, "scheduled_run_end")
    assert len(end) == 1 and end[0].status == "ok" and end[0].run_id == p["run_id"]


def test_the_child_writes_its_own_pid_into_its_row(engine, child):
    import os
    assert runs(engine)[0].pid == 1
    scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None)
    assert runs(engine)[0].pid == os.getpid()


def test_scheduled_run_default_topics_are_p1(engine, child):
    assert scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None) == 0
    assert child["pipeline"]["topics"] == ["MT-01", "MT-03"]


def test_scheduled_run_row_gets_its_run_id_before_the_pipeline_runs(engine, child, monkeypatch):
    seen = {}
    original = scheduled_run.run_pipeline

    def watching(*args, **kwargs):
        seen["row_run_id"] = runs(engine)[0].run_id
        return original(*args, **kwargs)
    monkeypatch.setattr(scheduled_run, "run_pipeline", watching)
    scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None)
    assert seen["row_run_id"] == child["pipeline"]["run_id"]


def test_scheduled_run_error_recorded(engine, child, monkeypatch):
    def boom(*_a, **_k):
        raise ValueError("search exploded")
    monkeypatch.setattr(scheduled_run, "run_pipeline", boom)
    with pytest.raises(ValueError):
        scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None)
    row = runs(engine)[0]
    assert row.status == "error" and "ValueError" in row.message and "search exploded" in row.message
    assert row.finished_at is not None
    end = activity(engine, "scheduled_run_end")
    assert len(end) == 1 and end[0].status == "error" and "ValueError" in end[0].error


def test_scheduled_run_not_running_row_exits_with_2(engine, child):
    with Session(engine) as session, session.begin():
        session.get(ScheduledRun, child["row_id"]).status = "interrupted"
    assert scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None) == 2
    assert "pipeline" not in child
    assert scheduled_run.run_scheduled(9999, engine=engine, echo=lambda *_: None) == 2


def test_scheduled_run_with_no_enabled_topic_is_an_error(engine, child):
    save_settings(engine, monday_settings(topic_enabled={"MT-01": False, "MT-03": False}), utc(2026, 11, 20, 0, 0))
    assert scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None) == 1
    row = runs(engine)[0]
    assert row.status == "error" and "沒有啟用的主題" in row.message
    assert "pipeline" not in child


def test_scheduled_run_pipeline_step_error_makes_the_row_an_error(engine, child):
    child["pipeline_result"] = FakePipelineResult(steps=[FakeStep("篩選", error="RuntimeError: boom")], failed=1)
    assert scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None) == 1
    row = runs(engine)[0]
    assert row.status == "error" and "RuntimeError: boom" in row.message
    assert "extract" in child                                         # the free retry still ran


@pytest.mark.parametrize("step, error, detail", [
    ("篩選", "達到篩選單次花費上限，停止", ""),
    ("篩選", "達到總花費上限 US$3，停止", ""),
    ("摘要", "達到摘要花費上限 US$2，停止", ""),
    ("摘要", "總花費上限 US$3 已用完，沒有摘要", ""),
    ("搜尋", None, "查詢 150 次；達到搜尋上限 150 次，未搜尋主題：MT-09")])
def test_scheduled_run_per_run_limit_is_ok_with_a_note(engine, child, step, error, detail):
    child["pipeline_result"] = FakePipelineResult(steps=[FakeStep(step, error=error, detail=detail)], failed=1)
    assert scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None) == 0
    row = runs(engine)[0]
    assert row.status == "ok" and "達到每次上限，剩下的下次繼續" in row.message
    end = activity(engine, "scheduled_run_end")
    assert end[0].status == "ok"


def test_scheduled_run_limit_plus_a_real_error_is_still_an_error(engine, child):
    child["pipeline_result"] = FakePipelineResult(
        steps=[FakeStep("篩選", error="達到總花費上限 US$3，停止"), FakeStep("摘要", error="ValueError: bad")],
        failed=2)
    assert scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None) == 1
    row = runs(engine)[0]
    assert row.status == "error" and "ValueError: bad" in row.message


def test_failed_extract_retries_stay_in_the_message_only(engine, child):
    assert scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None) == 0
    row = runs(engine)[0]
    assert row.status == "ok" and "仍失敗 1" in row.message


def test_scheduled_run_stopped_at_the_monthly_cap_says_so(engine, child):
    for error in ("達到本月 AI 花費上限，停止", "MonthlyBudgetExceeded: 本月 AI 花費 US$10.00 已達上限 US$10，停止呼叫 AI"):
        with Session(engine) as session, session.begin():
            row = ScheduledRun(trigger="manual", status="running", pid=1, started_at=utc(2026, 12, 7, 1, 0))
            session.add(row)
            session.flush()
            row_id = row.id
        child["pipeline_result"] = FakePipelineResult(steps=[FakeStep("摘要", error=error)], failed=1)
        assert scheduled_run.run_scheduled(row_id, engine=engine, echo=lambda *_: None) == 1
        with Session(engine) as session:
            message = session.get(ScheduledRun, row_id).message
            assert session.get(ScheduledRun, row_id).status == "error"
        assert "達到本月 AI 花費上限" in message


def test_scheduled_run_budget_exception_is_recorded_with_the_cap_message(engine, child, monkeypatch):
    def over(*_a, **_k):
        raise MonthlyBudgetExceeded("本月 AI 花費 US$10.00 已達上限 US$10，停止呼叫 AI")
    monkeypatch.setattr(scheduled_run, "run_pipeline", over)
    with pytest.raises(MonthlyBudgetExceeded):
        scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None)
    row = runs(engine)[0]
    assert row.status == "error" and "達到本月 AI 花費上限" in row.message


def test_scheduled_run_does_not_search_when_the_month_is_already_used_up(engine, child):
    save_settings(engine, monday_settings(monthly_ai_budget_usd=1.0), utc(2026, 11, 20, 0, 0))
    db.log_activity("summarize_item", source="claude-sonnet-5-5", cost_usd=2.0, engine=engine)
    assert scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None) == 1
    row = runs(engine)[0]
    assert row.status == "error" and "達到本月 AI 花費上限" in row.message
    assert "pipeline" not in child                                    # no Tavily searches wasted


def test_scheduled_run_message_never_carries_a_key(engine, child, monkeypatch):
    fake_key = "sk-" + "ant-" + "a" * 30

    def boom(*_a, **_k):
        raise RuntimeError(f"bad key {fake_key}")
    monkeypatch.setattr(scheduled_run, "run_pipeline", boom)
    with pytest.raises(RuntimeError):
        scheduled_run.run_scheduled(child["row_id"], engine=engine, echo=lambda *_: None)
    assert fake_key not in runs(engine)[0].message
    assert all(fake_key not in (a.error or "") for a in activity(engine, "scheduled_run_end"))


def test_main_prints_a_redacted_traceback_and_exits_1(engine, child, monkeypatch, capsys):
    fake_key = "sk-" + "ant-" + "b" * 30

    def boom(*_a, **_k):
        raise RuntimeError(f"bad key {fake_key}")
    monkeypatch.setattr(scheduled_run, "run_pipeline", boom)
    monkeypatch.setattr(scheduled_run, "get_engine", lambda: engine)
    assert scheduled_run.main(["--row", str(child["row_id"])]) == 1
    out = capsys.readouterr()
    assert fake_key not in out.out + out.err and "RuntimeError" in out.err and "Traceback" in out.err
    assert runs(engine)[0].status == "error"


def test_redacting_stream_masks_keys_split_over_writes():
    import io
    fake_key = "sk-" + "ant-" + "c" * 30
    raw = io.StringIO()
    stream = scheduled_run.RedactingStream(raw)
    stream.write("key is " + fake_key[:12])
    stream.write(fake_key[12:] + "\nnext line")
    stream.flush()
    stream.close_all()
    assert fake_key not in raw.getvalue() and "next line" in raw.getvalue() and "***" in raw.getvalue()


def test_scheduled_run_is_a_registered_command():
    from mir.__main__ import COMMANDS
    assert COMMANDS["scheduled-run"] == "mir.scheduled_run"


# ---------- app wiring ----------

def test_scheduler_not_started_by_default(mir_db_path, tmp_path):
    from fastapi.testclient import TestClient
    app = create_app(make_settings(mir_db_path, tmp_path))
    assert app.state.scheduler is None and callable(app.state.spawn)
    before = {t.name for t in threading.enumerate()}
    with TestClient(app):
        assert "mir-scheduler" not in {t.name for t in threading.enumerate()} - before
    app_on = create_app(make_settings(mir_db_path, tmp_path, scheduler_enabled=True))
    with TestClient(app_on):
        assert app_on.state.scheduler is not None and app_on.state.scheduler.is_running()
        assert any(t.name == "mir-scheduler" for t in threading.enumerate())
    assert not app_on.state.scheduler.is_running()                       # stopped with the app


def test_app_start_reaps_a_run_the_last_server_left_running(mir_db_path, tmp_path):
    """Review focus 2: a restart must not leave the lock held. Reaping happens even with the scheduler off."""
    engine = db.get_engine(f"sqlite:///{mir_db_path.as_posix()}")
    with Session(engine) as session, session.begin():
        session.add(ScheduledRun(trigger="manual", status="running", pid=2 ** 22 + 12345,
                                 started_at=datetime.now(UTC).replace(tzinfo=None)))
    create_app(make_settings(mir_db_path, tmp_path), engine=engine)
    assert runs(engine)[0].status == "interrupted"


def test_spawn_on_app_state_is_what_the_loop_uses(mir_db_path, tmp_path):
    app = create_app(make_settings(mir_db_path, tmp_path, scheduler_enabled=True))
    calls = []
    app.state.spawn = lambda row_id: calls.append(row_id) or 31337
    loop = app.state.scheduler
    assert loop.spawn(5) == 31337 and calls == [5]


# ---------- settings from the environment ----------

def test_api_settings_read_keywords_and_scheduler_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    plain = load_api_settings(dict(LOGIN_ENV))
    assert plain.keywords_path is None and plain.scheduler_enabled is False
    s = load_api_settings({**LOGIN_ENV, "MIR_KEYWORDS": "~/mir/data/keywords.json", "MIR_SCHEDULER": "true"})
    assert s.keywords_path == (tmp_path / "mir" / "data" / "keywords.json").resolve() and s.scheduler_enabled is True
    assert load_api_settings({**LOGIN_ENV, "MIR_SCHEDULER": " False "}).scheduler_enabled is False
    assert load_api_settings({**LOGIN_ENV, "MIR_KEYWORDS": "  "}).keywords_path is None
    with pytest.raises(ApiConfigError, match="MIR_SCHEDULER"):
        load_api_settings({**LOGIN_ENV, "MIR_SCHEDULER": "sometimes"})


def test_report_filters_can_read_the_keyword_json(tmp_path):
    from mir.api.routes_reports import default_keyword_loader
    from mir.keywords import write_keyword_json
    from tests.test_keywords_json import small_config
    path = tmp_path / "keywords.json"
    write_keyword_json(small_config(), path)
    assert [t.id for t in default_keyword_loader(path)().topics] == ["MT-01"]


@pytest.fixture
def mir_db_path(tmp_path) -> Path:
    path = tmp_path / "mir-test.db"
    db.init_db(db.get_engine(f"sqlite:///{path.as_posix()}"))
    return path
