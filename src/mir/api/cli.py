"""Command line for the API.

  python -m mir api                       serve on http://127.0.0.1:8000 (same as: python -m mir.api serve)
  python -m mir.api serve --port 8001
"""

from __future__ import annotations

import argparse
import sys

from mir.api.config import ApiConfigError, load_api_settings

LOCAL_HOST = "127.0.0.1"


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
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help")):
        argv.insert(0, "serve")           # python -m mir api --port 8001
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _serve(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
