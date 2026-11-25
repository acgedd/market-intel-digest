"""Command line for the API.

  python -m mir api                       serve on http://127.0.0.1:8000 (same as: python -m mir.api serve)
  python -m mir.api serve --port 8001
  python -m mir.api hash-password         ask for a login name and password, print the .env lines
"""

from __future__ import annotations

import argparse
import getpass
import sys
from collections.abc import Callable

from mir.api.config import ApiConfigError, load_api_settings
from mir.api.passwords import MIN_PASSWORD_CHARS, hash_password, new_pepper

LOCAL_HOST = "127.0.0.1"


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
    if settings.cookie_secure:
        print("COOKIE_SECURE=true：只有 https 會送登入 cookie。本機用 http 開發時請在 .env 設 COOKIE_SECURE=false。")
    else:
        print("COOKIE_SECURE=false：只適合本機 http 開發。部署到 Agent37 時一定要設成 true。")
    if args.host != LOCAL_HOST:
        print(f"注意：API 聽 {args.host}，本機以外的電腦也連得到。開發時請用 {LOCAL_HOST}。")
    # proxy_headers=False: uvicorn must not rewrite the client IP from X-Forwarded-For;
    # the API decides itself, and only for TRUSTED_PROXIES.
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
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help")):
        argv.insert(0, "serve")           # python -m mir api --port 8001
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _serve(args)
    if args.command == "hash-password":
        return hash_password_command()
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
