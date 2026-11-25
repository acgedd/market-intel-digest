"""Login state in its own SQLite file, data/auth.db (stage 2 decision 4).

Not in mir.db: the quality check holds a write lock on mir.db for minutes, and
login must not wait for it. *.db is in .gitignore, and no API route reads files.

Tables (times are UTC epoch seconds):
  sessions        token_hash (HMAC-SHA256 with the pepper; the token itself is never stored),
                  username, created_at, last_used_at
  login_attempts  ts, ip, success (0/1)
  lockouts        ip, started_at, until
  auth_events     ts, event (login_ok / login_fail / locked / logout), ip, reason. Never a password.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from mir.api.config import ApiSettings

TOUCH_INTERVAL = 60.0            # last_used_at is written at most once a minute per session

EVENT_LOGIN_OK = "login_ok"
EVENT_LOGIN_FAIL = "login_fail"
EVENT_LOCKED = "locked"
EVENT_LOGOUT = "logout"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_used_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    ip TEXT NOT NULL,
    success INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_login_attempts_ip_ts ON login_attempts (ip, ts);
CREATE INDEX IF NOT EXISTS ix_login_attempts_ts ON login_attempts (ts);
CREATE TABLE IF NOT EXISTS lockouts (
    id INTEGER PRIMARY KEY,
    ip TEXT NOT NULL,
    started_at REAL NOT NULL,
    until REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_lockouts_ip ON lockouts (ip, until);
CREATE TABLE IF NOT EXISTS auth_events (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    event TEXT NOT NULL,
    ip TEXT,
    reason TEXT
);
"""


class AuthStoreBusy(RuntimeError):
    """auth.db stayed locked longer than the busy timeout."""


@dataclass(frozen=True)
class SessionInfo:
    username: str
    created_at: float
    last_used_at: float
    expires_at: float


class AuthStore:
    def __init__(self, settings: ApiSettings, clock: Callable[[], float]):
        self.path = Path(settings.auth_db_path)
        self.settings = settings
        self.clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as con:
            con.executescript(SCHEMA)

    # ---------- plumbing ----------

    @contextmanager
    def _conn(self):
        try:
            con = sqlite3.connect(self.path, timeout=self.settings.auth_db_busy_seconds)
        except sqlite3.OperationalError as exc:
            raise AuthStoreBusy(f"auth.db 打不開：{exc}") from exc
        try:
            con.execute("PRAGMA journal_mode=WAL")
            with con:                     # one transaction, committed on success
                yield con
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc) or "busy" in str(exc):
                raise AuthStoreBusy(f"auth.db 忙碌：{exc}") from exc
            raise
        finally:
            con.close()

    def token_hash(self, token: str) -> str:
        return hmac.new(self.settings.session_pepper.encode("utf-8"), token.encode("utf-8"),
                        hashlib.sha256).hexdigest()

    def _expires(self, created_at: float, last_used_at: float) -> float:
        return min(last_used_at + self.settings.session_idle_seconds,
                   created_at + self.settings.session_max_seconds)

    # ---------- sessions ----------

    def create_session(self, username: str) -> tuple[str, SessionInfo]:
        token = secrets.token_urlsafe(32)
        now = self.clock()
        with self._conn() as con:
            con.execute("INSERT INTO sessions (token_hash, username, created_at, last_used_at) VALUES (?, ?, ?, ?)",
                        (self.token_hash(token), username, now, now))
        return token, SessionInfo(username, now, now, self._expires(now, now))

    def get_session(self, token: str | None, *, touch: bool = True) -> SessionInfo | None:
        """The live session for this token, or None (unknown, expired, or logged out)."""
        if not token or len(token) > 200:
            return None
        key = self.token_hash(token)
        now = self.clock()
        with self._conn() as con:
            row = con.execute("SELECT username, created_at, last_used_at FROM sessions WHERE token_hash = ?",
                              (key,)).fetchone()
            if row is None:
                return None
            username, created, last_used = row
            if now >= self._expires(created, last_used):
                con.execute("DELETE FROM sessions WHERE token_hash = ?", (key,))
                return None
            if touch and now - last_used >= TOUCH_INTERVAL:
                con.execute("UPDATE sessions SET last_used_at = ? WHERE token_hash = ?", (now, key))
                last_used = now
        return SessionInfo(username, created, last_used, self._expires(created, last_used))

    def delete_session(self, token: str | None) -> bool:
        if not token or len(token) > 200:
            return False
        with self._conn() as con:
            return con.execute("DELETE FROM sessions WHERE token_hash = ?", (self.token_hash(token),)).rowcount > 0

    def purge_expired(self) -> int:
        now = self.clock()
        s = self.settings
        with self._conn() as con:
            n = con.execute("DELETE FROM sessions WHERE last_used_at + ? <= ? OR created_at + ? <= ?",
                            (s.session_idle_seconds, now, s.session_max_seconds, now)).rowcount
            keep = max(s.ip_fail_window_seconds, s.global_fail_window_seconds, s.ip_lock_seconds) * 2
            con.execute("DELETE FROM login_attempts WHERE ts < ?", (now - keep,))
            con.execute("DELETE FROM lockouts WHERE until < ?", (now - keep,))
        return n

    # ---------- failed-login limits (decision 2) ----------

    def lock_retry_after(self, ip: str) -> int:
        """Seconds this IP must still wait, 0 if not locked."""
        now = self.clock()
        with self._conn() as con:
            row = con.execute("SELECT MAX(until) FROM lockouts WHERE ip = ?", (ip,)).fetchone()
        until = row[0] if row else None
        return max(1, int(until - now + 0.999)) if until and until > now else 0

    def record_attempt(self, ip: str, success: bool) -> bool:
        """Store one attempt. Returns True when this failure locks the IP."""
        s = self.settings
        now = self.clock()
        with self._conn() as con:
            con.execute("INSERT INTO login_attempts (ts, ip, success) VALUES (?, ?, ?)", (now, ip, int(success)))
            if success:
                return False
            # failures within the window, after the last success and after the last lock ended
            since = now - s.ip_fail_window_seconds
            last_lock = con.execute("SELECT MAX(until) FROM lockouts WHERE ip = ?", (ip,)).fetchone()[0]
            since = max(since, last_lock or since)
            last_ok_id = con.execute("SELECT MAX(id) FROM login_attempts WHERE ip = ? AND success = 1",
                                     (ip,)).fetchone()[0] or 0
            fails = con.execute("SELECT COUNT(*) FROM login_attempts "
                                "WHERE ip = ? AND success = 0 AND ts >= ? AND id > ?",
                                (ip, since, last_ok_id)).fetchone()[0]
            if fails >= s.ip_fail_limit:
                con.execute("INSERT INTO lockouts (ip, started_at, until) VALUES (?, ?, ?)",
                            (ip, now, now + s.ip_lock_seconds))
                return True
        return False

    def global_failures(self) -> int:
        now = self.clock()
        with self._conn() as con:
            return con.execute("SELECT COUNT(*) FROM login_attempts WHERE success = 0 AND ts >= ?",
                               (now - self.settings.global_fail_window_seconds,)).fetchone()[0]

    # ---------- events ----------

    def event(self, event: str, ip: str | None, reason: str | None = None) -> None:
        with self._conn() as con:
            con.execute("INSERT INTO auth_events (ts, event, ip, reason) VALUES (?, ?, ?, ?)",
                        (self.clock(), event, ip, reason))

    def events(self) -> list[tuple[str, str | None, str | None]]:
        with self._conn() as con:
            return con.execute("SELECT event, ip, reason FROM auth_events ORDER BY id").fetchall()
