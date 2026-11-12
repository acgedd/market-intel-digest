"""Filter step. Runs after extract.

Part 1 (this file now): date check, plain code, no AI cost. Runs BEFORE the
Haiku relevance check so old reports never reach the paid model.

- Window from the keyword workbook, 查詢組合規則 > 日期 (default 12 months).
- Event topics (ID starting with EV, or category Industry Event) keep the
  current and the previous edition: window x 2, same rule as search.py.
- Older than the window -> status "excluded", status_reason
  "發布超過 12 個月" (row kept, hidden from the dashboard by default).
- No publish date -> kept, date_status "unknown" (日期不明); later steps and
  the client decide.
- Otherwise date_status "ok".

Only reports that went through extract (extract_status set) are checked,
because extract is where most publish dates are found.

Part 2 (next): Haiku relevance check. Input to the model must be capped:
Haiku 5.5 input above 100k tokens costs 5x (see docs/memory/STATUS.md).

Every checked report writes one activity_log row (step "date_check"); the
run ends with one "date_check_run" row.

Run: python -m mir.filter
"""

from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from mir.db import (DATE_OK, DATE_TOO_OLD, DATE_UNKNOWN, STATUS_EXCLUDED, Report, get_engine,
                    init_db, log_activity, new_run_id)
from mir.keywords import KeywordConfig, load_keyword_config
from mir.search import EVENT_CATEGORY, months_ago

EVENT_ID_PREFIX = "EV"
DATE_UNKNOWN_NOTE = "日期不明"


def is_event(keyword_id: str | None, config: KeywordConfig) -> bool:
    if (keyword_id or "").upper().startswith(EVENT_ID_PREFIX):
        return True
    topic = next((t for t in config.topics if t.id == keyword_id), None)
    return bool(topic and topic.category == EVENT_CATEGORY)


def window_for(keyword_id: str | None, config: KeywordConfig) -> int:
    months = config.date_window_months()
    return months * 2 if is_event(keyword_id, config) else months


def too_old_reason(months: int, event: bool) -> str:
    reason = f"發布超過 {months} 個月"
    return reason + "（展會保留當屆與前一屆）" if event else reason


@dataclass
class DateCheckSummary:
    run_id: str
    counts: Counter = field(default_factory=Counter)


def check_dates(config: KeywordConfig | None = None, *, engine=None, today: date | None = None,
                run_id: str | None = None, echo=None) -> DateCheckSummary:
    engine = init_db(engine or get_engine())
    config = config or load_keyword_config()
    today = today or date.today()
    echo = echo or (lambda *_: None)
    summary = DateCheckSummary(run_id=run_id or new_run_id())

    logs = []
    with Session(engine) as session, session.begin():
        rows = session.scalars(
            select(Report).where(Report.status == "new", Report.extract_status.is_not(None),
                                 Report.date_status.is_(None)).order_by(Report.id))
        for r in rows:
            event = is_event(r.keyword_id, config)
            months = window_for(r.keyword_id, config)
            cutoff = months_ago(today, months)
            if r.published_at is None:
                r.date_status = DATE_UNKNOWN
                note = f"{DATE_UNKNOWN_NOTE}; kept"
            elif r.published_at < cutoff:
                r.date_status = DATE_TOO_OLD
                r.status = STATUS_EXCLUDED
                r.status_reason = too_old_reason(months, event)
                note = f"{r.status_reason}; excluded"
            else:
                r.date_status = DATE_OK
                note = "within window; kept"
            summary.counts[r.date_status] += 1
            logs.append((r.id, r.keyword_id, r.source_domain, r.date_status,
                         f"{note} | published={r.published_at or 'unknown'} | since {cutoff} "
                         f"({months} months) | report_id={r.id}"))

    for report_id, keyword_id, domain, status, reason in logs:
        log_activity("date_check", run_id=summary.run_id, keyword_id=keyword_id, source=domain,
                     result_count=1, kept_count=0 if status == DATE_TOO_OLD else 1,
                     reason=reason, engine=engine)
        echo(f"  [{status}] #{report_id} {domain}  {reason.split(' | ')[0]}")

    total = sum(summary.counts.values())
    log_activity("date_check_run", run_id=summary.run_id, result_count=total,
                 kept_count=total - summary.counts[DATE_TOO_OLD],
                 reason=" ".join(f"{s}={summary.counts[s]}" for s in (DATE_OK, DATE_UNKNOWN, DATE_TOO_OLD)),
                 engine=engine)
    return summary


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    s = check_dates(echo=print)
    c = s.counts
    print(f"\nrun_id：{s.run_id}")
    print(f"日期檢查：在期限內 {c[DATE_OK]}、日期不明（保留）{c[DATE_UNKNOWN]}、超過期限（排除）{c[DATE_TOO_OLD]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
