"""Open the report database (mir.db or a copy) for the API.

The running API never creates the database and never changes its structure: a
missing file, table or column stops it at start-up with a message. Upgrading is a
separate command run by a person (python -m mir.api migrate), which backs the
file up first. The stage acceptance snapshots in data/backups/ are refused so
they are never written to.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from mir import db
from mir.api.config import BACKUPS_DIR, ApiConfigError, ApiSettings

# a database without these is not a mir database: neither the API nor migrate touches it
CORE_TABLES = (db.Report.__table__, db.ActivityLog.__table__)
REQUIRED_TABLES = CORE_TABLES + (db.ReportCuration.__table__, db.CurationHistory.__table__)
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


# ---------- upgrade (python -m mir.api migrate) ----------

@dataclass(frozen=True)
class Migration:
    changes: tuple[str, ...]       # what was added; empty = already up to date
    backup: Path | None            # copy made before the change


def pending_changes(path: Path) -> list[str]:
    """Tables and columns init_db() would add. Looks only: a plain engine, nothing is changed."""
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


def migrate_report_db(path: Path, *, backup: Callable[[Path, Path], None] = backup_database,
                      now: datetime | None = None) -> Migration:
    """Back up, then add missing tables and nullable columns with db.init_db(). Old data is not touched.
    No backup, no change."""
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
    db.init_db(db.get_engine(f"sqlite:///{path.as_posix()}"))
    return Migration(tuple(changes), target)
