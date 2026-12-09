"""Command line for the API.

  python -m mir api                       serve on http://127.0.0.1:8000 (same as: python -m mir.api serve)
  python -m mir.api serve --port 8001
  python -m mir.api hash-password         ask for a login name and password, print the .env lines
  python -m mir.api migrate               upgrade an older database (backs it up first)
  python -m mir.api fake-activity         development only: 10 fake activity rows, one per second,
                                          into the MIR_DB_PATH test copy (to watch the live stream)
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from dotenv import load_dotenv

from mir.api.config import ENV_PATH, ApiConfigError, load_api_settings
from mir.api.passwords import MIN_PASSWORD_CHARS, hash_password, new_pepper

LOCAL_HOST = "127.0.0.1"
FAKE_STEP = "dev_fake"


def _same_file(a: Path, b: Path) -> bool:
    if os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve())):
        return True
    try:
        return a.exists() and b.exists() and a.samefile(b)
    except OSError:
        return False


def fake_activity_command(env: Mapping[str, str] | None = None, *, count: int = 10, interval: float = 1.0,
                          sleep: Callable[[float], None] = time.sleep,
                          out: Callable[[str], None] = print) -> int:
    """Write fake activity rows into the TEST database for checking the live stream by hand.
    No AI call. Refuses the real mir.db, DATABASE_URL's database, and data/backups/."""
    from mir.api.database import check_schema, is_backup, production_db_paths
    from mir.db import get_engine, log_activity, new_run_id

    if env is None:
        load_dotenv(ENV_PATH)
        env = os.environ
    raw = (env.get("MIR_DB_PATH") or "").strip()
    if not raw:
        out("沒有設定 MIR_DB_PATH。這個指令只寫入測試用的資料庫複本，請先設定 MIR_DB_PATH。")
        return 2
    path = Path(raw).expanduser().resolve()
    if any(_same_file(path, prod) for prod in production_db_paths()):
        out(f"拒絕執行：MIR_DB_PATH 指向正式資料庫（{path.name}）。請改指向複製到暫存位置的資料庫。")
        return 2
    if is_backup(path):
        out("拒絕執行：MIR_DB_PATH 指向 data/backups/ 的快照。請先複製到暫存位置。")
        return 2
    if not path.is_file():
        out(f"找不到資料庫檔案：{path}")
        return 2
    engine = get_engine(f"sqlite:///{path.as_posix()}")
    try:
        check_schema(engine)
    except ApiConfigError as exc:
        out(f"拒絕執行：{exc}")
        return 2
    run_id = new_run_id()
    out(f"寫入 {count} 筆假動態紀錄到 {path}（run_id {run_id}，步驟 {FAKE_STEP}）")
    for i in range(1, count + 1):
        row_id = log_activity(FAKE_STEP, run_id=run_id, source="fake-activity", result_count=i,
                              reason=f"假紀錄 {i}/{count}（測試即時動態用，不是真的執行）", engine=engine)
        out(f"  第 {i} 筆，id {row_id}")
        if i < count:
            sleep(interval)
    out("完成。")
    return 0


def _log_failed_upgrade(path: Path, backup: Path, error: str, busy_seconds: float) -> bool:
    """A db_migrate activity row with the error. False if even that cannot be written."""
    from sqlalchemy import create_engine

    from mir.db import log_activity

    engine = create_engine(f"sqlite:///{path.as_posix()}", connect_args={"timeout": busy_seconds})
    try:
        log_activity("db_migrate", source=path.name, reason=f"backup={backup.name}", error=error, engine=engine)
        return True
    except Exception:                           # log_activity already printed why
        return False
    finally:
        engine.dispose()


def migrate_command(env: Mapping[str, str] | None = None, *, out: Callable[[str], None] = print,
                    backup: Callable[[Path, Path], None] | None = None, busy_seconds: float = 5.0) -> int:
    """Upgrade the report database (same file the API would open). Backs it up first.
    Needs no login settings. Never prints a key or password."""
    from mir.api.config import ApiSettings
    from mir.api.database import UpgradeFailed, backup_database, migrate_report_db, report_db_path
    from mir.db import get_engine, log_activity, redact

    if env is None:
        load_dotenv(ENV_PATH)
        env = os.environ
    raw = (env.get("MIR_DB_PATH") or "").strip()
    try:
        path = report_db_path(ApiSettings(db_path=Path(raw).expanduser().resolve() if raw else None))
        out(f"資料庫：{path}")
        result = migrate_report_db(path, backup=backup or backup_database, busy_seconds=busy_seconds)
    except ApiConfigError as exc:
        out(f"沒有升級：{exc}")
        return 2
    except UpgradeFailed as exc:
        cause = exc.__cause__
        error = redact(f"{type(cause).__name__}: {cause}")
        out(f"升級失敗：{error}")
        out("資料庫沒有被改（升級只會全部成功或全部取消）。")
        out(f"升級前的備份已經存好：{exc.backup}")
        if not _log_failed_upgrade(path, exc.backup, error, busy_seconds):
            out("注意：這次失敗的動態紀錄也寫不進去。")
        out("資料庫忙碌的話（例如正在跑品質檢查），等它跑完再執行一次。")
        return 2
    except Exception as exc:                    # busy or broken database: say so, never fail silently
        out(f"升級失敗：{redact(f'{type(exc).__name__}: {exc}')}")
        out("資料庫忙碌的話（例如正在跑品質檢查），等它跑完再執行一次。")
        return 2
    if not result.changes:
        out("資料庫已經是最新，不需要升級（沒有備份、沒有改任何東西）。")
        return 0
    changes = "、".join(result.changes)
    out(f"升級前的備份：{result.backup}")
    out(f"已新增：{changes}")
    notes = "；".join(result.notes)
    for note in result.notes:
        out(f"注意：{note}")
    try:
        log_activity("db_migrate", source=path.name, result_count=len(result.changes),
                     reason=f"{changes} | backup={result.backup.name}" + (f" | {notes}" if notes else ""),
                     engine=get_engine(f"sqlite:///{path.as_posix()}"))
    except Exception:                           # log_activity already printed why
        out("注意：升級完成，但動態紀錄寫不進去。")
    out("完成。")
    return 0


def hash_password_command(ask: Callable[[str], str] = input,
                          ask_secret: Callable[[str], str] = getpass.getpass,
                          out: Callable[[str], None] = print) -> int:
    """Prints the .env lines. The password is never printed, logged or written to a file."""
    username = ask("登入帳號：").strip()
    if not username or any(c.isspace() for c in username) or "'" in username:
        out("帳號不能是空的，也不能有空白或單引號。")
        return 2
    password = ask_secret(f"密碼（至少 {MIN_PASSWORD_CHARS} 個字元，畫面不會顯示）：")
    if len(password) < MIN_PASSWORD_CHARS:
        out(f"密碼太短，至少 {MIN_PASSWORD_CHARS} 個字元。沒有產生任何東西。")
        return 2
    if ask_secret("再輸入一次密碼：") != password:
        out("兩次輸入的密碼不一樣。沒有產生任何東西。")
        return 2
    out("")
    out("把下面三行貼進專案根目錄的 .env（取代舊的同名欄位）。")
    out("（.env 已經有 MIR_SESSION_PEPPER 的話可以不換；換了之後所有人要重新登入。）")
    out("")
    out(f"MIR_ADMIN_USERNAME='{username}'")
    out(f"MIR_ADMIN_PASSWORD_HASH='{hash_password(password)}'")
    out(f"MIR_SESSION_PEPPER='{new_pepper()}'")
    return 0


def _serve(args) -> int:
    import uvicorn

    from mir.api.app import create_app
    from mir.api.database import open_report_db

    try:
        settings = load_api_settings()
        engine, path = open_report_db(settings)
        app = create_app(settings, engine=engine)
    except ApiConfigError as exc:
        print(f"API 沒有啟動：{exc}", file=sys.stderr)
        return 2
    print(f"資料庫：{path}")
    print(f"登入資料庫：{settings.auth_db_path}")
    if settings.web_dist is not None:
        print(f"前端：{settings.web_dist}（同一個網址提供畫面和 API）")
    if settings.cookie_secure:
        print("COOKIE_SECURE=true：只有 https 會送登入 cookie。本機用 http 開發時請在 .env 設 COOKIE_SECURE=false。")
    else:
        print("COOKIE_SECURE=false：只適合本機 http 開發。部署到 Agent37 時一定要設成 true。")
    if args.host != LOCAL_HOST:
        print(f"注意：API 聽 {args.host}，本機以外的電腦也連得到。開發時請用 {LOCAL_HOST}。")
    if settings.debug_login_ip:
        print("MIR_DEBUG_LOGIN_IP=true：登入失敗時紀錄會印出計數用的 IP（除錯用，驗收完改回 false）。")
    # proxy_headers=False: uvicorn must not rewrite the client IP from forwarding headers;
    # the API decides itself (X-Real-IP, and only from TRUSTED_PROXIES).
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=False, server_header=False,
                log_level="info")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m mir.api", description="MIR backend API")
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="啟動 API（預設）")
    serve.add_argument("--host", default=LOCAL_HOST)
    serve.add_argument("--port", type=int, default=8000)
    sub.add_parser("hash-password", help="產生 .env 的帳號、密碼雜湊、pepper")
    sub.add_parser("migrate", help="升級舊資料庫（先自動備份）")
    fake = sub.add_parser("fake-activity", help="開發用：往 MIR_DB_PATH 的測試資料庫寫假動態紀錄")
    fake.add_argument("--count", type=int, default=10)
    fake.add_argument("--interval", type=float, default=1.0)
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help")):
        argv.insert(0, "serve")           # python -m mir api --port 8001
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _serve(args)
    if args.command == "hash-password":
        return hash_password_command()
    if args.command == "migrate":
        return migrate_command()
    if args.command == "fake-activity":
        return fake_activity_command(count=args.count, interval=args.interval)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
