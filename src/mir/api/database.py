"""Open the report database (mir.db or a copy) for the API.

The API never creates the database and never changes its structure: a missing
file, table or column stops the API at start-up with a message. The stage
acceptance snapshots in data/backups/ are refused so they are never written to
(the API writes login events to activity_log).
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, inspect
from sqlalchemy.engine import make_url

from mir import db
from mir.api.config import BACKUPS_DIR, ApiConfigError, ApiSettings

REQUIRED_TABLES = (db.Report.__table__, db.ActivityLog.__table__)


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
            raise ApiConfigError(f"資料庫沒有 {table.name} 表，不是 mir 的資料庫")
        existing = {c["name"] for c in insp.get_columns(table.name)}
        missing = [c.name for c in table.columns if c.name not in existing]
        if missing:
            raise ApiConfigError(f"資料庫的 {table.name} 表缺欄位：{', '.join(missing)}。"
                                 "API 不改資料庫結構；請先用階段 1 的指令（例如 python -m mir quality）更新資料庫")


def open_report_db(settings: ApiSettings) -> tuple[Engine, Path]:
    path = report_db_path(settings)
    if is_backup(path):
        raise ApiConfigError(f"不能直接用 data/backups/ 裡的快照：{path.name}。請先複製到暫存位置，再用 MIR_DB_PATH 指定複製的檔案")
    if not path.is_file():
        raise ApiConfigError(f"找不到資料庫檔案：{path}（MIR_DB_PATH 設定對嗎？）")
    engine = db.get_engine(f"sqlite:///{path.as_posix()}")
    check_schema(engine)
    return engine, path
