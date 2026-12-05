"""python -m mir scheduled-run --row N  (s23)

The collection the weekly schedule or the "run now" button starts. The server writes a `running` row in
`scheduled_runs` and starts this command as its own process. It does the same work as the settings say:

1. reads the settings and the keyword file; the topics are the enabled ones (`effective_topics`);
2. `run_pipeline` for those topics with `all_pending=True` (reports left over from earlier runs are
   handled too), the per-run cost and search limits from the settings;
3. `run_extract(retry_failed=True)` for pages that failed for a reason worth another try;
4. writes the result on the row (`ok` / `error`) and an activity_log row `scheduled_run_end`.

It stops at once if the month's AI budget is already used up (no Tavily searches are spent for
reports that could not be filtered). Any exception is written to the row and to activity_log first, then
raised again: nothing is skipped quietly. Exit code: 0 ok, 1 error, 2 the row is not `running`.
Costs money (Claude, Tavily): only the server and the "run now" button start it.
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from mir.app_settings import effective_topics, load_run_settings
from mir.budget import budget_status, exceeded_message
from mir.db import EXTRACT_FAILED, ScheduledRun, get_engine, init_db, log_activity, new_run_id, redact
from mir.extract import run_extract
from mir.keywords import load_pipeline_keywords
from mir.llm import MonthlyBudgetExceeded
from mir.pipeline import print_pipeline, run_pipeline
from mir.settings import load_schedule_settings

RUNNING, OK, ERROR = "running", "ok", "error"
MONTHLY_CAP_TEXT = "達到本月 AI 花費上限"
LIMIT_NOTE = "達到每次上限，剩下的下次繼續"
# a stop at one of the per-run limits is normal when there is a backlog: not an error (the monthly cap is)
PER_RUN_LIMIT_ERRORS = ("達到篩選單次花費上限", "達到總花費上限", "達到摘要花費上限", "總花費上限 US$")
SEARCH_LIMIT_DETAIL = "達到搜尋上限"


class RedactingStream:
    """Wraps stdout / stderr of the child: complete lines go through db.redact() before they reach
    scheduled_runs.log, so a key that ends up in a message or a traceback is never written to the file.
    A line is held back until it is complete (a key may arrive in pieces).
    Limits: bytes written straight to `.buffer` and the output of the PDF worker subprocess do not pass through
    here, so they are not redacted."""

    def __init__(self, raw):
        self._raw, self._pending = raw, ""

    def write(self, text: str) -> int:
        self._pending += text
        *lines, self._pending = self._pending.split("\n")
        for line in lines:
            self._raw.write((redact(line) or "") + "\n")
        return len(text)

    def flush(self) -> None:
        self._raw.flush()

    def close_all(self) -> None:
        if self._pending:
            self._raw.write(redact(self._pending) or "")
            self._pending = ""
        self._raw.flush()

    def __getattr__(self, name):
        return getattr(self._raw, name)


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _update_row(engine, row_id: int, **changes) -> None:
    with Session(engine) as session, session.begin():
        row = session.get(ScheduledRun, row_id)
        for name, value in changes.items():
            setattr(row, name, value)


def _finish(engine, row_id: int, status: str, message: str, run_id: str | None) -> None:
    message = redact(message) or ""
    _update_row(engine, row_id, status=status, message=message, finished_at=_utcnow())
    log_activity("scheduled_run_end", run_id=run_id, reason=message if status == OK else None,
                 error=message if status != OK else None, engine=engine)


def _mentions_monthly_cap(text: str) -> bool:
    return "MonthlyBudgetExceeded" in text or "本月 AI 花費" in text


def _split_errors(summary) -> tuple[list[str], bool]:
    """(real step errors, whether the run stopped at a per-run limit)."""
    real, limited = [], False
    for step in summary.steps:
        if step.error and step.error.startswith(PER_RUN_LIMIT_ERRORS):
            limited = True
        elif step.error:
            real.append(f"{step.name}：{step.error}")
        if SEARCH_LIMIT_DETAIL in (step.detail or ""):
            limited = True
    return real, limited


def _execute(engine, row_id: int, run_id: str, echo) -> tuple[str, str]:
    defaults = load_schedule_settings()
    with Session(engine) as session:
        settings = load_run_settings(session, defaults)
    config = load_pipeline_keywords()
    topics = effective_topics(config, settings, defaults)
    if not topics:
        return ERROR, "沒有啟用的主題，這次沒有執行。請到設定頁勾選要蒐集的主題"
    status = budget_status(engine)
    if status["exceeded"]:
        return ERROR, f"{MONTHLY_CAP_TEXT}：{exceeded_message(status)}。這次沒有搜尋，也沒有呼叫 AI"

    _update_row(engine, row_id, run_id=run_id)
    echo(f"排程蒐集：{len(topics)} 個主題，搜尋上限 {settings.max_searches_per_run} 次，"
         f"本次 AI 花費上限 US${settings.max_cost_usd_per_run:g}")
    summary = run_pipeline([t.id for t in topics], all_pending=True, engine=engine, config=config,
                           max_cost=settings.max_cost_usd_per_run, max_searches=settings.max_searches_per_run,
                           run_id=run_id, echo=echo)
    print_pipeline(summary)
    # failed pages worth another try (timeout, network error, HTTP 5xx); costs no AI
    retry = run_extract(engine=engine, retry_failed=True, max_retries=defaults.max_extract_retries,
                        run_id=run_id, echo=echo)

    step_errors, limited = _split_errors(summary)
    parts = [f"新報告 {len(summary.new_report_ids)} 篇", f"搜尋 {summary.searches} 次",
             f"摘要 {len(summary.summarized_ids)} 篇", f"花費 US${summary.cost_usd:.2f}",
             f"流程失敗 {summary.failed}",
             f"重試擷取 {retry.total} 篇（仍失敗 {retry.counts[EXTRACT_FAILED]}）"]
    failed_uploads = getattr(summary, "upload_retry", None)
    if failed_uploads is not None:                       # s20: uploads that failed earlier are retried at the end
        if failed_uploads.still_failed or failed_uploads.not_tried:
            parts.append(f"重試失敗的上傳 {failed_uploads.found} 份（仍失敗 {failed_uploads.still_failed}、"
                         f"未重跑 {failed_uploads.not_tried}）")
        if failed_uploads.budget_stop:
            parts.append(f"{MONTHLY_CAP_TEXT}，上傳重試停止")
        limited = limited or failed_uploads.cap_stop
    if limited:
        parts.append(LIMIT_NOTE)
    if step_errors:
        errors = "；".join(step_errors)
        if _mentions_monthly_cap(errors) and MONTHLY_CAP_TEXT not in errors:
            errors = f"{MONTHLY_CAP_TEXT}（{errors}）"
        parts.append("停止原因：" + errors)
    return (ERROR if step_errors else OK), "；".join(parts)


def run_scheduled(row_id: int, *, engine=None, echo=print) -> int:
    engine = init_db(engine or get_engine())
    with Session(engine) as session, session.begin():
        row = session.get(ScheduledRun, row_id)
        if row is None or row.status != RUNNING:
            echo(f"第 {row_id} 筆排程紀錄不存在或不是執行中，不做事")
            return 2
        row.pid = os.getpid()      # the server's own write after the spawn may fail: the row must still show who runs
    run_id = new_run_id()
    try:
        status, message = _execute(engine, row_id, run_id, echo)
    except Exception as exc:
        message = redact(f"{type(exc).__name__}: {exc}") or ""
        if isinstance(exc, MonthlyBudgetExceeded):
            message = f"{MONTHLY_CAP_TEXT}：{message}"
        _finish(engine, row_id, ERROR, message, run_id)
        raise
    _finish(engine, row_id, status, message, run_id)
    echo(f"結束：{status}｜{message}")
    return 0 if status == OK else 1


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m mir scheduled-run",
                                     description="排程或「立即執行一次」的蒐集（會花錢；由伺服器啟動）")
    parser.add_argument("--row", type=int, required=True, help="scheduled_runs 的編號")
    args = parser.parse_args(argv)
    streams = [RedactingStream(sys.stdout), RedactingStream(sys.stderr)]
    sys.stdout, sys.stderr = streams
    try:
        return run_scheduled(args.row)
    except Exception:
        # run_scheduled already wrote the error on the row; the traceback goes to the log with keys masked
        print(traceback.format_exc(), file=sys.stderr)
        return 1
    finally:
        for stream in streams:
            stream.close_all()


if __name__ == "__main__":
    raise SystemExit(main())
