"""python -m mir process-report-pdf --id N: the child process the report-pdf route starts (full report C).

The client uploaded the PDF of a report; its text is in reports.report_text. This writes the summary again from that
text and checks it, for this report only. The old summary stays until the new one is complete. The report stays filed
where it was (FG-11): the new summary may name a competitor first, or its topic may be switched off by now.

Its output goes to report_pdf_process.log next to the database. Every line passes db.redact() first, so a key-like
string in a message or a traceback never reaches the file (same wrapper as the weekly run).
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy.orm import Session

from mir.db import (REPORT_UPLOAD_DONE, REPORT_UPLOAD_FAILED, Report, get_engine, init_db, lock_for_writing, log_activity,
                    redact, upload_in_progress, when_not_locked)
from mir.llm import LLMError, MonthlyBudgetExceeded
from mir.report_upload import MAX_ERROR_CHARS, STEP_PROCESS, log_failure
from mir.scheduled_run import RedactingStream

REPLACED = "處理期間又上傳了另一份 PDF，這次的結果不使用"


def _upload_of(session: Session, report_id: int) -> tuple | None:
    """What tells one upload to a report from the next: the file and when it was accepted. None: no such report."""
    r = session.get(Report, report_id)
    return None if r is None else (r.pdf_sha256, r.report_processing_started_at)


FILED = ("library", "category", "subcategory", "category_note")


def _filed(session: Session, report_id: int) -> dict:
    """Where the report is filed automatically; empty when it has no folder yet (the new summary then gives it one)."""
    r = session.get(Report, report_id)
    return {} if r is None or r.category is None else {name: getattr(r, name) for name in FILED}


def _finish(engine, report_id: int, mine: tuple | None, filed: dict, status: str, error: str | None) -> bool:
    """Write how the upload ended and file the report where it was, unless the client has uploaded again since (that one
    has its own process). Returns False in that case."""
    def write() -> bool:
        with Session(engine) as session, session.begin():
            lock_for_writing(session)
            r = session.get(Report, report_id)
            if r is None:
                return True
            if mine is not None and _upload_of(session, report_id) != mine:
                return False
            if mine is None and not upload_in_progress(r):
                return True
            r.report_upload_status, r.report_error = status, error
            for name, value in filed.items():
                setattr(r, name, value)
            return True
    return when_not_locked(write)


def _reason(exc: Exception) -> str:
    """Why it failed, as the client reads it on the page of the report."""
    from mir.summarize import OutputError

    message = redact(str(exc)) or type(exc).__name__
    if isinstance(exc, MonthlyBudgetExceeded):
        return message[:MAX_ERROR_CHARS]
    if isinstance(exc, (LLMError, OutputError)):
        return f"摘要失敗：{message}"[:MAX_ERROR_CHARS]
    return f"處理時出錯（{type(exc).__name__}）：{message}"[:MAX_ERROR_CHARS]


def process_report_pdf(report_id: int, *, engine, client=None, config=None, settings=None,
                       run_id: str | None = None) -> None:
    """Summary and quality checks of one report from the PDF the client uploaded, whatever its relevance and without
    the cost cap of one report (the monthly cap holds). Never raises: a failure is saved on the report and in the
    activity log; the PDF, its text and the previous summary stay."""
    mine, filed = None, {}
    try:
        from mir.keywords import load_pipeline_keywords
        from mir.quality import run_quality
        from mir.settings import load_summarize_settings
        from mir.summarize import SummarySuperseded, write_summary_from_pdf

        engine = init_db(engine)
        with Session(engine) as session:
            mine, filed = _upload_of(session, report_id), _filed(session, report_id)
        config = config or load_pipeline_keywords()
        settings = settings or load_summarize_settings()
        try:
            write_summary_from_pdf(report_id, config=config, settings=settings, engine=engine, client=client,
                                   run_id=run_id, per_report_cap=False, accept_needs_review=True,
                                   from_upload=True)
            try:
                when_not_locked(lambda: run_quality(config, summarize_settings=settings, engine=engine, run_id=run_id,
                                                    only_ids=[report_id]))   # no other report is changed
            except Exception as exc:  # noqa: BLE001 - the summary is written: the upload is done, the failure is shown
                _quality_failed(engine, report_id, exc, run_id)
            current = _finish(engine, report_id, mine, filed, REPORT_UPLOAD_DONE, None)
        except SummarySuperseded:
            current = False
        if not current:
            log_activity(STEP_PROCESS, run_id=run_id, source="upload", reason=f"report_id={report_id} | {REPLACED}",
                         engine=engine)
    except Exception as exc:  # noqa: BLE001 - never raise (see docstring)
        _fail(engine, report_id, mine, filed, _reason(exc), run_id)


QUALITY_FAILED = "品質檢查失敗（摘要已依 PDF 寫好，下次品質檢查會再做）"


def _quality_failed(engine, report_id: int, exc: Exception, run_id: str | None) -> None:
    """The new summary is saved but its quality check broke: one red activity row; the upload still counts as done
    (the weekly check looks at the report again). Never raises."""
    try:
        log_activity(STEP_PROCESS, run_id=run_id, source="upload", reason=f"report_id={report_id} | {QUALITY_FAILED}",
                     error=exc, engine=engine)
    except Exception as log_exc:  # noqa: BLE001 - log_activity already printed why
        print(f"[upload] report_id={report_id}: {QUALITY_FAILED}：{redact(str(exc))}"
              f"（動態紀錄寫不進去：{type(log_exc).__name__}）", file=sys.stderr)


def _fail(engine, report_id: int, mine: tuple | None, filed: dict, message: str, run_id: str | None) -> None:
    """Never raises. When the status cannot be written the report stays "processing" until it counts as stale."""
    try:
        _finish(engine, report_id, mine, filed, REPORT_UPLOAD_FAILED, message)
    except Exception as exc:  # noqa: BLE001 - usually a database that stays locked
        print(f"[upload] report_id={report_id}: {message}（失敗狀態寫不進資料庫：{type(exc).__name__}）", file=sys.stderr)
    log_failure(engine, report_id, message, run_id=run_id)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m mir process-report-pdf")
    parser.add_argument("--id", type=int, required=True, help="report id the PDF was uploaded to")
    args = parser.parse_args(argv)
    streams = [RedactingStream(sys.stdout), RedactingStream(sys.stderr)]
    sys.stdout, sys.stderr = streams
    try:
        process_report_pdf(args.id, engine=get_engine())       # never raises: a failure is saved on the report
    finally:
        for stream in streams:
            stream.close_all()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
