"""Weekly scheduler (s23): when a collection run is due, who starts it, and what happens after a restart.

The server looks at the clock every `check_interval_seconds` (SchedulerLoop). When the latest weekly time
slot (Taiwan time) has passed, is not older than the moment the schedule was switched on or changed (C8),
and has no row in `scheduled_runs` yet, it starts `python -m mir scheduled-run --row N` as a separate
process. The run is a child process so that stopping or restarting the API does not kill a collection.

- One run at a time: a `running` row blocks every other start (RunBusy).
- A run that was interrupted (server restart, killed process) is marked `interrupted` by `reap_stale`,
  so the lock is never held forever.
- A server that was asleep catches up only the most recent slot, never every missed week.
- Nothing is skipped quietly: a slot that cannot start (a run is busy, a key is missing, the month's AI budget is used up)
  writes an activity_log row `scheduler_skip` and a `scheduled_runs` row with status `skipped`, so the slot is
  used up for good (a restart days later does not run it late); any other failure writes `scheduler_error`.

Datetimes in the database are UTC without a time zone. Slots are computed in the schedule's time zone.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from mir.api.database import write_session
from mir.app_settings import RunSettings, load_run_settings
from mir.budget import budget_status, exceeded_message
from mir.db import PROJECT_ROOT, ActivityLog, ScheduledRun, log_activity, redact
from mir.settings import ScheduleSettings

TZ = "Asia/Taipei"
RUNNING, OK, ERROR, INTERRUPTED, SKIPPED = "running", "ok", "error", "interrupted", "skipped"
LOG_NAME = "scheduled_runs.log"
NO_PID_GRACE = timedelta(minutes=2)       # a row that never got a pid: the spawn itself must have failed
MAX_RUN_AGE = timedelta(hours=12)         # a "running" row older than this is never a live run (pid reuse)
KEY_NAMES = (("ANTHROPIC_API_KEY", "沒有 AI key（ANTHROPIC_API_KEY）"),
             ("TAVILY_API_KEY", "沒有 Tavily key（TAVILY_API_KEY）"))
INTERRUPTED_MESSAGE = "伺服器重開或程序中斷，這次蒐集沒有完成（interrupted）"


class RunBusy(Exception):
    """A collection is already running."""


class SlotTaken(Exception):
    """This time slot already has a scheduled run (or a skipped row)."""


def key_present(name: str) -> bool:
    """True when the environment variable (or <project>/.env, loaded as search.py and llm.py load it) is not
    empty. The value itself is never returned or logged."""
    load_dotenv(PROJECT_ROOT / ".env")
    return bool(os.environ.get(name, "").strip())


def _naive_utc(moment: datetime) -> datetime:
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC).replace(tzinfo=None)
    return moment


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# ---------- time slots ----------

def latest_slot(settings: RunSettings, now: datetime, tz: str = TZ) -> datetime | None:
    """The most recent weekly time at or before `now` (UTC without a time zone); None when the schedule is off."""
    if not settings.enabled:
        return None
    zone = ZoneInfo(tz)
    local_now = _naive_utc(now).replace(tzinfo=UTC).astimezone(zone)
    days_back = (local_now.weekday() - settings.weekday) % 7
    day = local_now.date() - timedelta(days=days_back)
    slot = datetime.combine(day, time(settings.hour, settings.minute), tzinfo=zone)
    if slot > local_now:
        slot = datetime.combine(day - timedelta(days=7), time(settings.hour, settings.minute), tzinfo=zone)
    return slot.astimezone(UTC).replace(tzinfo=None)


def next_slot(settings: RunSettings, now: datetime, tz: str = TZ, *, session: Session | None = None,
              floor: datetime | None = None) -> datetime | None:
    """What the schedule will do next (UTC without a time zone); None when the schedule is off.

    With a `session`, the latest slot is returned while it is still due (it passes the `schedule_since` /
    `floor` check and has no scheduled_runs row): the loop starts it at its next look. Otherwise it is the
    first weekly time after `now`."""
    last = latest_slot(settings, now, tz)
    if last is None:
        return None
    if session is not None and due_slot(session, settings, now, tz=tz, floor=floor) is not None:
        return last
    zone = ZoneInfo(tz)
    day = last.replace(tzinfo=UTC).astimezone(zone).date() + timedelta(days=7)
    slot = datetime.combine(day, time(settings.hour, settings.minute), tzinfo=zone)
    return slot.astimezone(UTC).replace(tzinfo=None)


def due_slot(session: Session, settings: RunSettings, now: datetime, *, tz: str = TZ,
             floor: datetime | None = None) -> datetime | None:
    """The slot to run now, or None.

    The latest slot is due when it is not before `schedule_since` (so switching the schedule on, or changing
    its time, never runs a slot that had already passed: C8) and no scheduled run has used it yet.
    `floor` stands in for `schedule_since` when the schedule was never saved (enabled by the config file
    only), so a server that starts later never runs a slot from before it started."""
    slot = latest_slot(settings, now, tz)
    if slot is None:
        return None
    since = settings.schedule_since or floor
    if since is not None and slot < since:
        return None
    used = session.scalar(select(ScheduledRun.id).where(ScheduledRun.slot == slot, ScheduledRun.trigger == "schedule"))
    return None if used is not None else slot


# ---------- processes ----------

_children: dict[int, subprocess.Popen] = {}      # children this server started (so a finished one is not "alive")


def pid_alive(pid: int) -> bool:
    child = _children.get(pid)
    if child is not None:
        if child.poll() is None:
            return True
        _children.pop(pid, None)
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        return _windows_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True                   # exists, but belongs to someone else
    return True


_kernel32_lib = None


def _kernel32():
    """kernel32 with the argument and return types of the three calls declared (a 64-bit handle must not
    be squeezed into a C int)."""
    global _kernel32_lib
    if _kernel32_lib is None:
        import ctypes
        from ctypes import wintypes
        lib = ctypes.WinDLL("kernel32", use_last_error=True)
        lib.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        lib.OpenProcess.restype = wintypes.HANDLE
        lib.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        lib.GetExitCodeProcess.restype = wintypes.BOOL
        lib.CloseHandle.argtypes = [wintypes.HANDLE]
        lib.CloseHandle.restype = wintypes.BOOL
        _kernel32_lib = lib
    return _kernel32_lib


def prune_children() -> None:
    """Forget (and so reap) children that have finished, so none stays a zombie."""
    for pid, child in list(_children.items()):
        if child.poll() is not None:
            _children.pop(pid, None)


def _windows_pid_alive(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION, STILL_ACTIVE = 0x1000, 259
    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False                  # no such process (or no right to ask: treated as gone)
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def child_command(row_id: int) -> list[str]:
    return [sys.executable, "-m", "mir", "scheduled-run", "--row", str(row_id)]


def spawn_scheduled_run(row_id: int, db_path: Path, keywords_path: Path | None = None) -> int:
    """Start the collection as its own process and return its pid.

    The child inherits this process's environment (which may already hold keys this process loaded from
    <project>/.env), then gets the database, the keyword file and the source folder explicitly. No key is
    added by name; the child also reads <project>/.env itself like the command line does. Its output is
    appended to scheduled_runs.log next to the database, with key-like text masked by the child. It is
    detached from this process (new process group / session), so stopping the API does not stop it."""
    db_path = Path(db_path).resolve()
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    env["PYTHONIOENCODING"] = "utf-8"
    if keywords_path is not None:
        env["MIR_KEYWORDS"] = str(Path(keywords_path).resolve())
    detach = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
              else {"start_new_session": True})
    with open(db_path.parent / LOG_NAME, "ab") as log:
        proc = subprocess.Popen(child_command(row_id), cwd=PROJECT_ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, **detach)
    _children[proc.pid] = proc
    return proc.pid


# ---------- runs ----------

def start_run(write_engine: Engine, *, trigger: str, slot: datetime | None, by: str | None, now: datetime,
              spawn: Callable[[int], int]) -> ScheduledRun:
    """Write a `running` row and start the child. Raises RunBusy when a run is already going.

    The row is committed before `spawn` is called (the child reads it at once and exits if it is not
    `running`). If the child cannot be started the row becomes `error` and the exception is raised.
    A scheduled slot that already has a row (any status) raises SlotTaken, checked in the same transaction
    that writes the row."""
    now = _naive_utc(now)
    with write_session(write_engine) as session:
        # a slot that is already used is reported first: it is not waiting for the lock, it is finished
        if trigger == "schedule" and slot is not None and session.scalar(select(ScheduledRun.id).where(
                ScheduledRun.trigger == "schedule", ScheduledRun.slot == slot).limit(1)) is not None:
            raise SlotTaken(f"slot {slot.isoformat()}Z 已經有一筆紀錄")
        if session.scalar(select(ScheduledRun.id).where(ScheduledRun.status == RUNNING).limit(1)) is not None:
            raise RunBusy("已經有一次蒐集在執行")
        row = ScheduledRun(trigger=trigger, slot=slot, status=RUNNING, started_at=now, requested_by=by)
        session.add(row)
        session.flush()
        row_id = row.id
        if trigger == "manual":          # the press of 立即執行一次 is on record together with the run row
            session.add(ActivityLog(step="run_now", status="ok", reason=redact(f"run {row_id} | by {by}")))
    try:
        pid = spawn(row_id)
    except Exception as exc:
        message = redact(f"{type(exc).__name__}: {exc}")
        with write_session(write_engine) as session:
            failed = session.get(ScheduledRun, row_id)
            failed.status, failed.finished_at, failed.message = ERROR, now, f"無法啟動蒐集程序：{message}"
        log_activity("scheduled_run_end", reason=f"{trigger}：無法啟動", error=f"無法啟動蒐集程序：{message}",
                     engine=write_engine)
        raise
    with write_session(write_engine) as session:
        row = session.get(ScheduledRun, row_id)
        row.pid = pid
    log_activity("scheduled_run_start", reason=f"{trigger}" + (f" | slot {slot.isoformat()}Z" if slot else "")
                 + (f" | by {by}" if by else ""), engine=write_engine)
    return row


def reap_stale(write_engine: Engine, *, alive: Callable[[int], bool] = pid_alive, now: datetime | None = None) -> int:
    """Mark `running` rows whose process is gone as `interrupted`, so the lock is released. Returns how many.

    A row with no pid (the spawn failed half way), or one older than MAX_RUN_AGE (the pid may have been
    given to another program since), is also released."""
    now = _naive_utc(now) if now else utcnow()
    reaped: list[tuple[int, str]] = []
    with write_session(write_engine) as session:
        for row in session.scalars(select(ScheduledRun).where(ScheduledRun.status == RUNNING)):
            started = row.started_at or now
            note = ""
            if row.pid is None:
                dead = now - started > NO_PID_GRACE
                note = "（沒有記錄程序編號）"
            elif now - started > MAX_RUN_AGE:
                dead = True
                note = f"（超過 12 小時；程序{'還在' if alive(row.pid) else '已不在'}）"
            else:
                dead = not alive(row.pid)
            if dead:
                row.status, row.finished_at, row.message = INTERRUPTED, now, INTERRUPTED_MESSAGE + note
                reaped.append((row.id, INTERRUPTED_MESSAGE + note))
    for row_id, message in reaped:
        log_activity("scheduled_run_end", reason=f"run {row_id}", error=message, engine=write_engine)
    return len(reaped)


# ---------- the loop ----------

class SchedulerLoop:
    """Looks at the clock in a daemon thread. `tick(now)` does one look (tests call it directly)."""

    def __init__(self, engine: Engine, write_engine: Engine, defaults: ScheduleSettings,
                 spawn: Callable[[int], int], *, interval: float | None = None,
                 alive: Callable[[int], bool] = pid_alive, has_key: Callable[[str], bool] | None = None):
        self.engine, self.write_engine, self.defaults = engine, write_engine, defaults
        self.has_key = has_key or key_present
        self.spawn = spawn
        self.interval = float(interval if interval is not None else defaults.check_interval_seconds)
        self.alive = alive
        self.started_at = utcnow()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._skipped: set[datetime] = set()       # slots already reported as skipped: logged once
        self._last_error: str | None = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running():
            return
        self._stop.clear()
        self.started_at = utcnow()
        self._thread = threading.Thread(target=self._run, name="mir-scheduler", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            self.tick()
            if self._stop.wait(self.interval):
                break

    def tick(self, now: datetime | None = None) -> ScheduledRun | None:
        """One look at the clock. Returns the run it started, if any. Never raises: a failure is written to
        activity_log (scheduler_error, once per distinct message) and the loop goes on."""
        now = _naive_utc(now) if now else utcnow()
        try:
            started = self._tick(now)
        except Exception as exc:
            message = redact(f"{type(exc).__name__}: {exc}")
            print(f"[scheduler] {message}", file=sys.stderr)
            if message != self._last_error:
                self._last_error = message
                try:
                    log_activity("scheduler_error", reason="排程檢查失敗", error=message, engine=self.write_engine)
                except Exception:        # log_activity already printed why
                    pass
            return None
        self._last_error = None
        return started

    def _skip(self, slot: datetime, why: str, now: datetime) -> None:
        """Use the slot up for good: a `skipped` row (survives a restart), plus an activity_log row.
        The row is added only when the slot has none yet (checked in the same write transaction).
        The in-memory set only covers the case that the row cannot be written (that failure is logged)."""
        message = f"slot {slot.isoformat()}Z 沒有執行：{why}"
        try:
            with write_session(self.write_engine) as session:
                if session.scalar(select(ScheduledRun.id).where(
                        ScheduledRun.trigger == "schedule", ScheduledRun.slot == slot).limit(1)) is not None:
                    return                 # the slot already has a row (a run, or an earlier skip): nothing to add
                session.add(ScheduledRun(trigger="schedule", slot=slot, status=SKIPPED, started_at=now,
                                         finished_at=now, message=message))
        except Exception as exc:
            self._skipped.add(slot)
            log_activity("scheduler_error", reason="跳過的時間點寫不進 scheduled_runs，只記在記憶體",
                         error=redact(f"{type(exc).__name__}: {exc}"), engine=self.write_engine)
        log_activity("scheduler_skip", reason=message, engine=self.write_engine)

    def _tick(self, now: datetime) -> ScheduledRun | None:
        prune_children()
        reap_stale(self.write_engine, alive=self.alive, now=now)
        with Session(self.engine) as session:
            settings = load_run_settings(session, self.defaults)
            slot = due_slot(session, settings, now, tz=self.defaults.timezone, floor=self.started_at)
        if slot is None or slot in self._skipped:
            return None
        missing = [text for name, text in KEY_NAMES if not self.has_key(name)]
        if missing:                        # a run would only fail (or spend searches for nothing)
            self._skip(slot, "、".join(missing), now)
            return None
        status = budget_status(self.engine, now)
        if status["exceeded"]:
            self._skip(slot, exceeded_message(status), now)
            return None
        try:
            return start_run(self.write_engine, trigger="schedule", slot=slot, by=None, now=now,
                             spawn=lambda row_id: self.spawn(row_id))
        except RunBusy as exc:
            self._skip(slot, f"{exc}（執行中）", now)
            return None
        except SlotTaken:                  # another look already used this slot: nothing to do
            return None
