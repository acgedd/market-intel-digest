"""Whole stage-1 pipeline in one command.

Order: keywords -> search -> extract -> date check -> relevance filter -> summary -> quality.
All steps share one run_id, so the dashboard can show one run as a unit. Every
step still writes its own activity_log rows; this module adds one "pipeline_step"
row per step and one "pipeline_run" row at the end.

Scope: extract, filter and summary only touch the reports this run's search
saved (the date check handles every report not checked yet; it is free). Use
--all-pending to also catch up on reports left over from earlier runs.

If a step stops with an error (missing API key, bad config), it is logged and
the later steps are skipped; the summary shows which step failed.

Run: python -m mir run --topics MT-02,CP-01       (uses Tavily credits and costs money)
     python -m mir run --topics MT-02 --all-pending
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field

from mir.db import (CHECK_NEEDS_REVIEW, CHECK_OK, DATE_OK, DATE_TOO_OLD, DATE_UNKNOWN, EXTRACT_BLOCKED,
                    EXTRACT_FAILED, EXTRACT_OK, EXTRACT_RESTRICTED, get_engine, init_db, log_activity,
                    new_run_id)
from mir.extract import run_extract
from mir.filter import check_dates, check_relevance
from mir.keywords import load_keyword_config
from mir.quality import run_quality
from mir.search import pick_topics, run_search
from mir.summarize import summarize_reports

STEP_STEP = "pipeline_step"
STEP_RUN = "pipeline_run"
STEP_NAMES = ("讀關鍵字", "搜尋", "擷取", "日期檢查", "篩選", "摘要", "品質檢查")


@dataclass
class StepResult:
    name: str            # Chinese label shown to people
    count: int = 0       # items handled by the step
    failed: int = 0
    cost_usd: float = 0.0
    detail: str = ""
    error: str | None = None
    skipped: bool = False


@dataclass
class PipelineSummary:
    run_id: str
    steps: list[StepResult] = field(default_factory=list)
    new_report_ids: list[int] = field(default_factory=list)

    @property
    def cost_usd(self) -> float:
        return round(sum(s.cost_usd for s in self.steps), 8)

    @property
    def failed(self) -> int:
        return sum(s.failed for s in self.steps) + sum(1 for s in self.steps if s.error)


def _log_step(step: StepResult, run_id: str, engine) -> None:
    log_activity(STEP_STEP, run_id=run_id, result_count=step.count,
                 kept_count=step.count - step.failed, cost_usd=step.cost_usd or None,
                 reason=f"{step.name} | {step.detail}" + (" | skipped" if step.skipped else ""),
                 error=step.error, engine=engine)


def run_pipeline(topic_ids: list[str] | None = None, *, all_pending: bool = False, engine=None,
                 config=None, search_settings=None, search_client=None, llm_client=None,
                 fetcher=None, today=None,
                 run_id: str | None = None, echo=None) -> PipelineSummary:
    engine = init_db(engine or get_engine())
    echo = echo or (lambda *_: None)
    s = PipelineSummary(run_id=run_id or new_run_id())
    new_ids = s.new_report_ids
    state: dict = {}
    config_in = config

    def scoped() -> list[int] | None:
        return None if all_pending else new_ids

    def nothing_new(r: StepResult) -> bool:
        if not all_pending and not new_ids:
            r.skipped, r.detail = True, "沒有新報告"
            return True
        return False

    def keywords(r: StepResult) -> None:
        config = config_in or load_keyword_config()
        topics = pick_topics(config, topic_ids)
        state["config"], state["topics"] = config, topics
        r.count = len(topics)
        r.detail = f"啟用主題 {len(config.topics)} 個；本次 " + "、".join(f"{t.id} {t.topic_zh}" for t in topics)

    def search(r: StepResult) -> None:
        res = run_search(state["topics"], state["config"], client=search_client, engine=engine,
                         settings=search_settings, today=today, run_id=s.run_id, echo=echo)
        new_ids.extend(res.saved_report_ids)
        r.count, r.failed = res.queries, res.failed_queries
        r.detail = (f"查詢 {res.queries} 次（失敗 {res.failed_queries}），找到 {res.returned} 筆，"
                    f"新增 {res.saved} 筆（排除網域 {res.excluded_domain}、已在資料庫 {res.already_in_db}）")

    def extract(r: StepResult) -> None:
        if nothing_new(r):
            return
        res = run_extract(engine=engine, fetcher=fetcher, ids=scoped(), today=today, run_id=s.run_id,
                          echo=echo)
        c = res.counts
        r.count, r.failed = res.total, c[EXTRACT_FAILED]
        r.detail = (f"全文 {c[EXTRACT_OK]}、付費 {c[EXTRACT_RESTRICTED]}、禁止 {c[EXTRACT_BLOCKED]}、"
                    f"失敗 {c[EXTRACT_FAILED]}")

    def dates(r: StepResult) -> None:
        res = check_dates(state["config"], engine=engine, today=today, run_id=s.run_id, echo=echo)
        c = res.counts
        r.count = sum(c.values())
        r.detail = f"期限內 {c[DATE_OK]}、日期不明 {c[DATE_UNKNOWN]}、太舊排除 {c[DATE_TOO_OLD]}"

    def relevance(r: StepResult) -> None:
        if nothing_new(r):
            return
        res = check_relevance(state["config"], ids=scoped(), engine=engine, client=llm_client,
                              run_id=s.run_id, echo=echo)
        c = res.counts
        r.count, r.failed, r.cost_usd = len(res.rows), c["error"], res.cost_usd
        r.detail = f"高 {c['高']}、中 {c['中']}、低 {c['低']}、無關 {c['無關']}、錯誤 {c['error']}"
        if res.stopped_for_budget:
            r.error = "達到篩選單次花費上限，停止"

    def summary(r: StepResult) -> None:
        if nothing_new(r):
            return
        res = summarize_reports(state["config"], ids=scoped(), engine=engine, client=llm_client,
                                run_id=s.run_id, echo=echo)
        c = res.counts
        r.count, r.failed, r.cost_usd = len(res.rows), c["error"], res.cost_usd
        r.detail = f"通過 {c[CHECK_OK]}、需人工確認 {c[CHECK_NEEDS_REVIEW]}、錯誤 {c['error']}"
        if res.stopped_for_budget:
            r.error = "達到摘要單次花費上限，停止"

    def quality(r: StepResult) -> None:
        res = run_quality(state["config"], engine=engine, run_id=s.run_id, echo=echo)
        r.count = sum(1 for _ in res.key_number_counts)
        r.detail = (f"近似重複 {len(res.duplicates)}、內容不足 {len(res.insufficient)}、"
                    f"分類改變 {len(res.recategorized)}、數字檢查改變 {len(res.rechecked)}")

    for name, fn in zip(STEP_NAMES, (keywords, search, extract, dates, relevance, summary, quality)):
        result = StepResult(name)
        echo(f"\n== {name} ==")
        try:
            fn(result)
        except Exception as exc:   # logged and shown, never skipped silently
            result.error = f"{type(exc).__name__}: {exc}"
            echo(f"  [錯誤] {result.error}")
        s.steps.append(result)
        _log_step(result, s.run_id, engine)
        if result.error:
            for rest in STEP_NAMES[len(s.steps):]:
                skipped = StepResult(rest, skipped=True, detail="前一步失敗，未執行")
                s.steps.append(skipped)
                _log_step(skipped, s.run_id, engine)
            break

    log_activity(STEP_RUN, run_id=s.run_id, result_count=len(new_ids), cost_usd=s.cost_usd or None,
                 reason=(" | ".join(f"{x.name}: {x.count}, failed {x.failed}" for x in s.steps)
                         + f" | new reports {len(new_ids)} | total US${s.cost_usd:.4f}"),
                 error=f"{s.failed} failures" if s.failed else None, engine=engine)
    return s


def print_pipeline(s: PipelineSummary) -> None:
    print(f"\n==== 總結（run_id {s.run_id}）====")
    print(f"新報告：{len(s.new_report_ids)} 篇")
    for x in s.steps:
        status = "（略過）" if x.skipped else ""
        err = f"［錯誤：{x.error}］" if x.error else ""
        print(f"- {x.name}：數量 {x.count}，失敗 {x.failed}，花費 US${x.cost_usd:.4f}　{status}{x.detail}{err}")
    print(f"總花費：US${s.cost_usd:.4f}　失敗合計：{s.failed}")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m mir run",
                                     description="整條流程：關鍵字、搜尋、擷取、日期檢查、篩選、摘要（會花錢）")
    parser.add_argument("--topics", help="主題 ID，用逗號分隔，例如 MT-02,CP-01；不填就用 3 個 P1 主題")
    parser.add_argument("--all-pending", action="store_true", help="也處理之前留下、還沒做完的報告")
    args = parser.parse_args(argv)
    topics = [t.strip() for t in args.topics.split(",") if t.strip()] if args.topics else None
    s = run_pipeline(topics, all_pending=args.all_pending, echo=print)
    print_pipeline(s)
    return 1 if s.failed else 0
