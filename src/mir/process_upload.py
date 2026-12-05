"""python -m mir process-upload --id N: the child process the upload route starts (relevance, summary, quality)."""

from __future__ import annotations

import argparse
import sys

from mir.db import get_engine
from mir.upload import process_upload


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m mir process-upload")
    parser.add_argument("--id", type=int, required=True, help="report id of the uploaded report")
    args = parser.parse_args(argv)
    process_upload(args.id, engine=get_engine())       # never raises: a failure is saved on the report
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
