"""python -m mir <command>

  run      whole pipeline: keywords, search, extract, date check, filter, summary (costs money)
  quality  quality checks: number recheck, key data, competitor category, duplicates, 內容不足 (free)
  fullreport [--ids 1,2] [--limit N] [--redo]   look for the free PDF of each relevant Full Report and keep it
           (no AI cost; contacts the sites of the reports)
  scheduled-run --row N   the collection the weekly schedule or "run now" starts (costs money; the server starts it)
  process-upload --id N   relevance, summary and quality for one uploaded report (costs money; the server starts it)
  process-report-pdf --id N   read the PDF the client uploaded to a report and write its summary again (costs money;
           the server starts it)
  review   write output/review_stage1.md with every summary and a spot check (free)
  api      start the backend API on http://127.0.0.1:8000 (see python -m mir.api --help;
           an older database needs one run of: python -m mir.api migrate)
"""

import sys

COMMANDS = {"run": "mir.pipeline", "review": "mir.review", "quality": "mir.quality", "api": "mir.api.cli",
            "scheduled-run": "mir.scheduled_run", "process-upload": "mir.process_upload",
            "process-report-pdf": "mir.process_report_pdf",
            "fullreport": "mir.fullreport"}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in COMMANDS:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    import importlib
    return importlib.import_module(COMMANDS[argv[0]]).main(argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
