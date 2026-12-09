"""Open the report database (mir.db or a copy) for the API.

The running API never creates the database and never changes its structure: a
missing file, table or column stops it at start-up with a message. Upgrading is a
separate command run by a person (python -m mir.api migrate), which backs the
file up first. The stage acceptance snapshots in data/backups/ are refused so
they are never written to.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, insert, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from mir import db
from mir.api.config import BACKUPS_DIR, ApiConfigError, ApiSettings

# a database without these is not a mir database: neither the API nor migrate touches it
CORE_TABLES = (db.Report.__table__, db.ActivityLog.__table__)
REQUIRED_TABLES = CORE_TABLES + (db.ReportCuration.__table__, db.CurationHistory.__table__,
                                 db.NewsletterDraft.__table__, db.AppSetting.__table__,
                                 db.ScheduledRun.__table__, db.NewsletterUse.__table__)
TAIWAN = timezone(timedelta(hours=8))      # the Taiwan date of a saved newsletter (no DST)
MIGRATE_HINT = "請先執行 python -m mir.api migrate（會先自動備份資料庫）"


def _url_path(url: str) -> Path:
    parsed = make_url(url)
    if not parsed.drivername.startswith("sqlite") or parsed.database in (None, "", ":memory:"):
        raise ApiConfigError(f"API 只支援 SQLite 檔案資料庫，目前是 {parsed.drivername}")
    return Path(parsed.database).resolve()


def production_db_paths() -> set[Path]:
    """The real pipeline database: <project>/mir.db and DATABASE_URL in .env (if it is a SQLite file)."""
    paths = {(db.PROJECT_ROOT / "mir.db").resolve()}
    try:
        paths.add(_url_path(db._resolve_url(None)))
    except ApiConfigError:
        pass
    return paths


def is_backup(path: Path) -> bool:
    return path.resolve().is_relative_to(BACKUPS_DIR.resolve())


def report_db_path(settings: ApiSettings) -> Path:
    """MIR_DB_PATH if set, else DATABASE_URL in .env, else <project>/mir.db."""
    if settings.db_path is not None:
        return settings.db_path.resolve()
    return _url_path(db._resolve_url(None))


def check_schema(engine: Engine) -> None:
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    for table in REQUIRED_TABLES:
        if table.name not in tables:
            if table in CORE_TABLES:
                raise ApiConfigError(f"資料庫沒有 {table.name} 表，不是 mir 的資料庫")
            raise ApiConfigError(f"資料庫沒有 {table.name} 表（舊版結構）。API 不改資料庫結構；{MIGRATE_HINT}")
        existing = {c["name"] for c in insp.get_columns(table.name)}
        missing = [c.name for c in table.columns if c.name not in existing]
        if missing:
            raise ApiConfigError(f"資料庫的 {table.name} 表缺欄位：{', '.join(missing)}。"
                                 f"API 不改資料庫結構；{MIGRATE_HINT}")


def _refuse_unusable(path: Path) -> None:
    if is_backup(path):
        raise ApiConfigError(f"不能直接用 data/backups/ 裡的快照：{path.name}。請先複製到暫存位置，再用 MIR_DB_PATH 指定複製的檔案")
    if not path.is_file():
        raise ApiConfigError(f"找不到資料庫檔案：{path}（MIR_DB_PATH 設定對嗎？）")


def open_report_db(settings: ApiSettings) -> tuple[Engine, Path]:
    path = report_db_path(settings)
    _refuse_unusable(path)
    engine = db.get_engine(f"sqlite:///{path.as_posix()}")
    check_schema(engine)
    return engine, path


# ---------- writes (s21) ----------

class ReportDbBusy(RuntimeError):
    """The report database stayed locked longer than the busy timeout; nothing was saved."""


def make_write_engine(engine: Engine, busy_seconds: float) -> Engine:
    """A second engine on the same file for the write routes. Every transaction takes the write
    lock first (BEGIN IMMEDIATE), waiting up to `busy_seconds`. A normal transaction that reads
    and then writes can fail at once in WAL mode, and the audit row's old value could be stale."""
    writer = create_engine(engine.url, connect_args={"timeout": busy_seconds})

    @event.listens_for(writer, "connect")
    def _on_connect(dbapi_conn, _record):
        dbapi_conn.isolation_level = None          # sqlite3 must not send its own BEGIN
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    @event.listens_for(writer, "begin")
    def _on_begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")    # constant SQL, no input

    return writer


@contextmanager
def write_session(writer: Engine) -> Iterator[Session]:
    """One all-or-nothing transaction. A locked database becomes ReportDbBusy."""
    try:
        with Session(writer, expire_on_commit=False) as session, session.begin():
            yield session
    except OperationalError as exc:
        message = str(exc.orig)
        if "locked" in message or "busy" in message:
            raise ReportDbBusy(f"mir.db 忙碌：{message}") from exc
        raise


# ---------- upgrade (python -m mir.api migrate) ----------

@dataclass(frozen=True)
class Migration:
    changes: tuple[str, ...]       # what was added; empty = already up to date
    backup: Path | None            # copy made before the change


def pending_changes(path: Path) -> list[str]:
    """Tables and columns upgrade_schema() would add. Looks only: a plain engine, nothing is changed."""
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    try:
        insp = inspect(engine)
        tables = set(insp.get_table_names())
        missing_core = [t.name for t in CORE_TABLES if t.name not in tables]
        if missing_core:
            raise ApiConfigError(f"資料庫沒有 {', '.join(missing_core)} 表，不是 mir 的資料庫，不升級")
        changes = []
        for table in db.Base.metadata.sorted_tables:
            if table.name not in tables:
                changes.append(f"新表 {table.name}")
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            changes += [f"新欄位 {table.name}.{c.name}" for c in table.columns if c.name not in existing]
        return changes
    except SQLAlchemyError as exc:
        raise ApiConfigError(f"讀不了資料庫（{path.name}）：{type(exc).__name__}: {exc.__cause__ or exc}") from exc
    finally:
        engine.dispose()


def backup_database(source: Path, target: Path) -> None:
    """A consistent copy using SQLite's own backup (includes what is still in the WAL file)."""
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)


def _backup_path(path: Path, now: datetime) -> Path:
    stem = f"{path.stem}.before-migrate-{now:%Y%m%d-%H%M%S}"
    target, n = path.with_name(f"{stem}.db"), 2
    while target.exists():                     # never write over an earlier backup
        target, n = path.with_name(f"{stem}-{n}.db"), n + 1
    return target


class UpgradeFailed(RuntimeError):
    """The upgrade failed after the backup was made. __cause__ says why; nothing was changed."""

    def __init__(self, backup: Path):
        super().__init__(f"upgrade failed; backup: {backup}")
        self.backup = backup


def _backfill_newsletter_use(conn) -> None:
    """Newsletter-used (NU-20), only on the run that creates the table: every report in a saved newsletter counts as
    used. used_on is the Taiwan date of that newsletter's generated_at (the newest one wins when a report is in
    several); a report that no longer exists, and a newsletter never generated, add nothing."""
    drafts = db.NewsletterDraft.__table__
    newest: dict[int, datetime] = {}
    for report_ids, generated_at in conn.execute(select(drafts.c.report_ids, drafts.c.generated_at)):
        if generated_at is None:
            continue
        for rid in report_ids or []:
            if isinstance(rid, int) and (rid not in newest or generated_at > newest[rid]):
                newest[rid] = generated_at
    if not newest:
        return
    existing = set(conn.scalars(select(db.Report.__table__.c.id).where(db.Report.__table__.c.id.in_(list(newest)))))
    rows = []
    for rid, generated_at in sorted(newest.items()):
        if rid not in existing:
            continue
        used_on = generated_at.replace(tzinfo=UTC).astimezone(TAIWAN).date()
        rows.append({"report_id": rid, "used_on": used_on, "week_start": used_on - timedelta(days=used_on.weekday()),
                     "used_at": generated_at, "returned_at": None, "returned_by": None})
    if rows:
        conn.execute(insert(db.NewsletterUse.__table__), rows)


def upgrade_schema(path: Path, busy_seconds: float) -> None:
    """Add missing tables and nullable columns in ONE transaction: all of it or none of it.
    (db.init_db() cannot promise that: sqlite3 commits each CREATE or ALTER by itself.)"""
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    writer = make_write_engine(engine, busy_seconds)
    try:
        with writer.begin() as conn:              # BEGIN IMMEDIATE ... COMMIT, or ROLLBACK
            tables = set(inspect(conn).get_table_names())
            db.Base.metadata.create_all(conn)
            db.add_missing_columns(conn)
            if db.NewsletterUse.__tablename__ not in tables and db.NewsletterDraft.__tablename__ in tables:
                _backfill_newsletter_use(conn)
    finally:
        writer.dispose()
        engine.dispose()


def migrate_report_db(path: Path, *, backup: Callable[[Path, Path], None] = backup_database,
                      now: datetime | None = None, busy_seconds: float = 5.0) -> Migration:
    """Back up, then add missing tables and nullable columns (upgrade_schema). Old data is not
    touched. No backup, no change."""
    _refuse_unusable(path)
    changes = pending_changes(path)
    if not changes:
        return Migration((), None)
    target = _backup_path(path, now or datetime.now())
    try:
        backup(path, target)
    except Exception as exc:
        target.unlink(missing_ok=True)          # a half-written copy is not a backup
        raise ApiConfigError(f"備份失敗，沒有升級：{type(exc).__name__}: {exc}") from exc
    try:
        upgrade_schema(path, busy_seconds)
    except Exception as exc:
        raise UpgradeFailed(target) from exc
    return Migration(tuple(changes), target)
