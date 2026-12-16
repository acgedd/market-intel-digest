"""Whole stage-1 pipeline in one command.

Order: keywords -> search -> extract -> date check -> relevance filter -> full report -> summary -> quality.
The full-report step (fullreport.py) looks for the free PDF of each relevant Full Report and keeps it, so the
summary can be written from the whole report; a download that fails is counted and the run goes on.
All steps share one run_id, so the dashboard can show one run as a unit. Every
step still writes its own activity_log rows; this module adds one "pipeline_step"
row per step and one "pipeline_run" row at the end.

Scope: extract, filter, full report and summary only touch the reports this run's search
saved (the date check handles every report not checked yet; it is free). Use
--all-pending to also catch up on reports left over from earlier runs.

If a step stops with an error (missing API key, bad config), it is logged and
the later steps are skipped; the summary shows which step failed.

Sampled summaries (run options only; config defaults are not changed):
  --summarize-min-relevance 高   summarize only this level and above
  --summarize-max-per-topic 3    at most N reports per search topic (full text first, newest first);
                                 quality runs before the summary so near duplicates and 內容不足 are
                                 skipped; other 高/中 reports are flagged 待摘要 (summary_pending)
  --summarize-budget 2.5         summary cost limit for this run (instead of config max_cost_usd_per_run)
  --max-cost 3                   AI cost limit for the whole run (filter + summary)
  --max-searches 200             Tavily searches allowed in this run

Run: python -m mir run --topics MT-02,CP-01       (uses Tavily credits and costs money)
     python -m mir run --topics MT-02 --all-pending
     python -m mir run --topics MT-06,MT-07 --summarize-min-relevance 高 --summarize-max-per-topic 3
         --summarize-budget 2.5 --max-cost 3 --max-searches 200
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field, replace

from sqlalchemy.orm import Session

from mir.db import (CHECK_NEEDS_REVIEW, CHECK_OK, DATE_OK, DATE_TOO_OLD, DATE_UNKNOWN, EXTRACT_BLOCKED,
                    EXTRACT_FAILED, EXTRACT_OK, EXTRACT_RESTRICTED, get_engine, init_db, log_activity,
                    new_run_id)
from mir.extract import run_extract
from mir.filter import check_dates, check_relevance
from mir.fullreport import ACCESS_FAILED, ACCESS_LABELS, ACCESS_ORDER, run_fullreport
from mir.identity import DIFFERENT, NO_ANSWER, SAME, UNSURE
from mir.keywords import load_pipeline_keywords
from mir.quality import run_quality
from mir.report_upload import reap_stale
from mir.search import pick_topics, run_search
from mir.settings import load_fullreport_settings, load_summarize_settings
from mir.summarize import mark_summary_pending, pick_summary_sample, summarize_reports
from mir.upload import RetryResult, load_upload_settings, retry_failed_uploads

STEP_STEP = "pipeline_step"
STEP_RUN = "pipeline_run"
STEP_NAMES = ("讀關鍵字", "搜尋", "擷取", "日期檢查", "篩選", "完整報告", "摘要", "品質檢查")
SAMPLED_STEP_NAMES = ("讀關鍵字", "搜尋", "擷取", "日期檢查", "篩選", "完整報告", "品質檢查（摘要前）",
                      "摘要（抽樣）", "品質檢查")
# i18n: the key of each step in the same order (activity.pipeline_step.<key> is the reason code of its row)
STEP_KEYS = ("keywords", "search", "extract", "dates", "relevance", "fullreport", "summary", "quality")
SAMPLED_STEP_KEYS = ("keywords", "search", "extract", "dates", "relevance", "fullreport", "quality", "summary",
                     "quality")
LEVEL_ORDER = ("高", "中", "低", "無關")


def levels_from(min_relevance: str) -> tuple[str, ...]:
    """'高' -> ('高',); '中' -> ('高', '中')."""
    if min_relevance not in LEVEL_ORDER[:2]:
        raise ValueError(f"--summarize-min-relevance 只能是 高 或 中，收到：{min_relevance}")
    return LEVEL_ORDER[:LEVEL_ORDER.index(min_relevance) + 1]


@dataclass
class StepResult:
    name: str            # Chinese label shown to people
    count: int = 0       # items handled by the step
    failed: int = 0
    cost_usd: float = 0.0
    detail: str = ""
    error: str | None = None
    skipped: bool = False
    key: str = ""        # i18n: which step (STEP_KEYS, or upload_retry) ...
    params: dict = field(default_factory=dict)   # ... and its numbers, for the dashboard's own sentence
    skip_why: str = ""   # no_new | previous_failed


@dataclass
class PipelineSummary:
    run_id: str
    steps: list[StepResult] = field(default_factory=list)
    new_report_ids: list[int] = field(default_factory=list)
    searches: int = 0
    summarized_ids: list[int] = field(default_factory=list)
    pending: int = 0          # 待摘要 flagged in a sampled run
    upload_retry: RetryResult | None = None   # s20: the RetryResult of the failed uploads retried at the end (None: none failed)

    @property
    def cost_usd(self) -> float:
        return round(sum(s.cost_usd for s in self.steps), 8)

    @property
    def failed(self) -> int:
        return sum(s.failed for s in self.steps) + sum(1 for s in self.steps if s.error)


def _log_step(step: StepResult, run_id: str, engine) -> None:
    if step.skipped:
        code, params = "activity.pipeline_step_skipped", {"step": step.key, "why": step.skip_why}
    else:
        code, params = f"activity.pipeline_step.{step.key}", step.params
    log_activity(STEP_STEP, run_id=run_id, result_count=step.count,
                 kept_count=step.count - step.failed, cost_usd=step.cost_usd or None,
                 reason=f"{step.name} | {step.detail}" + (" | skipped" if step.skipped else ""),
                 reason_code=code if step.key else None, reason_params=params if step.key else None,
                 error=step.error, engine=engine)


def run_pipeline(topic_ids: list[str] | None = None, *, all_pending: bool = False, engine=None,
                 config=None, search_settings=None, search_client=None, llm_client=None,
                 fetcher=None, today=None, run_id: str | None = None, echo=None,
                 summarize_min_relevance: str | None = None, summarize_max_per_topic: int | None = None,
                 summarize_budget: float | None = None, max_cost: float | None = None,
                 max_searches: int | None = None, summarize_settings=None) -> PipelineSummary:
    engine = init_db(engine or get_engine())
    echo = echo or (lambda *_: None)
    s = PipelineSummary(run_id=run_id or new_run_id())
    new_ids = s.new_report_ids
    state: dict = {}
    config_in = config
    sampled = summarize_max_per_topic is not None
    levels = levels_from(summarize_min_relevance) if summarize_min_relevance else None

    def spent() -> float:
        return sum(x.cost_usd for x in s.steps)

    def scoped() -> list[int] | None:
        return None if all_pending else new_ids

    def nothing_new(r: StepResult) -> bool:
        if not all_pending and not new_ids:
            r.skipped, r.detail, r.skip_why = True, "沒有新報告", "no_new"
            return True
        return False

    def keywords(r: StepResult) -> None:
        config = config_in or load_pipeline_keywords()
        topics = pick_topics(config, topic_ids)
        state["config"], state["topics"] = config, topics
        r.count = len(topics)
        r.detail = f"啟用主題 {len(config.topics)} 個；本次 " + "、".join(f"{t.id} {t.topic_zh}" for t in topics)
        r.params = {"enabled": len(config.topics), "topics": ",".join(t.id for t in topics)}

    def search(r: StepResult) -> None:
        res = run_search(state["topics"], state["config"], client=search_client, engine=engine,
                         settings=search_settings, today=today, run_id=s.run_id, echo=echo,
                         max_queries=max_searches)
        new_ids.extend(res.saved_report_ids)
        s.searches = res.queries
        r.count, r.failed = res.queries, res.failed_queries
        r.detail = (f"查詢 {res.queries} 次（失敗 {res.failed_queries}），找到 {res.returned} 筆，"
                    f"新增 {res.saved} 筆（排除網域 {res.excluded_domain}、已在資料庫 {res.already_in_db}）")
        if res.stopped_at_query_limit:
            r.detail += f"；達到搜尋上限 {max_searches} 次，未搜尋主題：{'、'.join(res.skipped_topics) or '無'}"
        r.params = {"queries": res.queries, "failed": res.failed_queries, "returned": res.returned,
                    "saved": res.saved, "excluded_domain": res.excluded_domain,
                    "already_in_db": res.already_in_db,
                    **({"query_limit": max_searches, "skipped_topics": ",".join(res.skipped_topics)}
                       if res.stopped_at_query_limit else {})}

    def extract(r: StepResult) -> None:
        if nothing_new(r):
            return
        res = run_extract(engine=engine, fetcher=fetcher, ids=scoped(), today=today, run_id=s.run_id,
                          echo=echo)
        c = res.counts
        r.count, r.failed = res.total, c[EXTRACT_FAILED]
        r.detail = (f"全文 {c[EXTRACT_OK]}、付費 {c[EXTRACT_RESTRICTED]}、禁止 {c[EXTRACT_BLOCKED]}、"
                    f"失敗 {c[EXTRACT_FAILED]}")
        r.params = {"ok": c[EXTRACT_OK], "restricted": c[EXTRACT_RESTRICTED], "blocked": c[EXTRACT_BLOCKED],
                    "failed": c[EXTRACT_FAILED]}

    def dates(r: StepResult) -> None:
        res = check_dates(state["config"], engine=engine, today=today, run_id=s.run_id, echo=echo)
        c = res.counts
        r.count = sum(c.values())
        r.detail = f"期限內 {c[DATE_OK]}、日期不明 {c[DATE_UNKNOWN]}、太舊排除 {c[DATE_TOO_OLD]}"
        r.params = {"ok": c[DATE_OK], "unknown": c[DATE_UNKNOWN], "too_old": c[DATE_TOO_OLD]}

    def relevance(r: StepResult) -> None:
        if nothing_new(r):
            return
        res = check_relevance(state["config"], ids=scoped(), engine=engine, client=llm_client,
                              run_id=s.run_id, echo=echo)
        c = res.counts
        r.count, r.failed, r.cost_usd = len(res.rows), c["error"], res.cost_usd
        r.detail = f"高 {c['高']}、中 {c['中']}、低 {c['低']}、無關 {c['無關']}、錯誤 {c['error']}"
        r.params = {"high": c["高"], "mid": c["中"], "low": c["低"], "irrelevant": c["無關"], "error": c["error"]}
        if res.monthly_budget_stop:
            r.error = "達到本月 AI 花費上限，停止"
        elif res.stopped_for_budget:
            r.error = "達到篩選單次花費上限，停止"
        elif max_cost is not None and res.cost_usd >= max_cost:
            r.error = f"達到總花費上限 US${max_cost:g}，停止"

    def fullreport(r: StepResult) -> None:
        if nothing_new(r):
            return
        settings = load_fullreport_settings()
        res = run_fullreport(engine=engine, settings=settings, fetcher=fetcher, ids=scoped(),
                             limit=settings.max_reports_per_run, today=today, run_id=s.run_id, echo=echo)
        c = res.counts
        # a download that failed is counted, not an error of the step: the summary is then written from the page
        r.count, r.failed = len(res.report_ids), c[ACCESS_FAILED]
        r.detail = "、".join(f"{ACCESS_LABELS[value]} {c[value]}" for value in ACCESS_ORDER)
        r.params = {value: c[value] for value in ACCESS_ORDER}
        if res.waiting:
            r.detail += f"；達到每次上限 {settings.max_reports_per_run} 篇，還有 {res.waiting} 篇等下次"
            r.params["waiting"] = res.waiting

    def summary(r: StepResult) -> None:
        if nothing_new(r):
            return
        reap_stale(engine, load_upload_settings())      # an uploaded PDF whose process died: this run may read it
        settings = summarize_settings or load_summarize_settings()
        budget = summarize_budget if summarize_budget is not None else settings.max_cost_usd_per_run
        if max_cost is not None:
            budget = min(budget, round(max_cost - spent(), 6))
        if budget <= 0:
            r.error = f"總花費上限 US${max_cost:g} 已用完，沒有摘要"
            return
        settings = replace(settings, max_cost_usd_per_run=budget,
                           relevance_levels=levels or settings.relevance_levels)
        ids = scoped()
        if sampled:
            with Session(engine) as session:
                ids = pick_summary_sample(session, ids, settings.relevance_levels, summarize_max_per_topic)
            echo(f"  抽樣 {len(ids)} 篇（每個主題最多 {summarize_max_per_topic} 篇，"
                 f"相關度 {'、'.join(settings.relevance_levels)}），本次摘要上限 US${budget:g}")
            if not ids:
                s.pending = mark_summary_pending(scoped(), engine=engine)
                r.detail = f"沒有符合抽樣條件的報告；待摘要 {s.pending} 篇"
                r.params = {"sample_empty": True, "pending": s.pending}
                return
        res = summarize_reports(state["config"], settings, ids=ids, engine=engine, client=llm_client,
                                run_id=s.run_id, echo=echo)
        s.summarized_ids = [x.report_id for x in res.rows if x.check]
        if sampled:
            s.pending = mark_summary_pending(scoped(), engine=engine)
        c = res.counts
        r.count, r.failed, r.cost_usd = len(res.rows), c["error"], res.cost_usd
        r.detail = f"通過 {c[CHECK_OK]}、需人工確認 {c[CHECK_NEEDS_REVIEW]}、錯誤 {c['error']}"
        r.params = {"ok": c[CHECK_OK], "needs_review": c[CHECK_NEEDS_REVIEW], "error": c["error"]}
        if res.upgraded or res.full_text_waiting:      # summaries whose PDF arrived after them
            r.detail += f"；改用全文重寫 {len(res.upgraded)} 篇，還有 {res.full_text_waiting} 篇等下次"
            r.params |= {"upgraded": len(res.upgraded), "waiting": res.full_text_waiting}
        if res.checks:                                 # downloaded PDFs asked about before they were read
            other = res.checks[DIFFERENT] + res.checks[UNSURE]
            r.detail += f"；確認 PDF 是不是這份報告：相符 {res.checks[SAME]}、不符 {other}、沒有回答 {res.checks[NO_ANSWER]}"
            r.params |= {"pdf_same": res.checks[SAME], "pdf_other": other, "pdf_no_answer": res.checks[NO_ANSWER]}
        if sampled:
            r.detail += f"；待摘要 {s.pending} 篇"
            r.params["pending"] = s.pending
        if res.monthly_budget_stop:
            r.error = "達到本月 AI 花費上限，停止"
        elif res.stopped_for_budget:
            r.error = f"達到摘要花費上限 US${budget:g}，停止"

    def quality(r: StepResult) -> None:
        res = run_quality(state["config"], engine=engine, run_id=s.run_id, echo=echo)
        r.count = sum(1 for _ in res.key_number_counts)
        r.detail = (f"近似重複 {len(res.duplicates)}、內容不足 {len(res.insufficient)}、"
                    f"分類改變 {len(res.recategorized)}、數字檢查改變 {len(res.rechecked)}")
        r.params = {"duplicates": len(res.duplicates), "insufficient": len(res.insufficient),
                    "recategorized": len(res.recategorized), "rechecked": len(res.rechecked)}

    names = SAMPLED_STEP_NAMES if sampled else STEP_NAMES
    keys = SAMPLED_STEP_KEYS if sampled else STEP_KEYS
    fns = ((keywords, search, extract, dates, relevance, fullreport, quality, summary, quality) if sampled
           else (keywords, search, extract, dates, relevance, fullreport, summary, quality))
    for name, key, fn in zip(names, keys, fns):
        result = StepResult(name, key=key)
        echo(f"\n== {name} ==")
        try:
            fn(result)
        except Exception as exc:   # logged and shown, never skipped silently
            result.error = f"{type(exc).__name__}: {exc}"
            echo(f"  [錯誤] {result.error}")
        s.steps.append(result)
        _log_step(result, s.run_id, engine)
        if result.error:
            for rest in names[len(s.steps):]:
                skipped = StepResult(rest, skipped=True, detail="前一步失敗，未執行", key=keys[len(s.steps)],
                                     skip_why="previous_failed")
                s.steps.append(skipped)
                _log_step(skipped, s.run_id, engine)
            break

    # D10: the weekly run also retries failed uploads (any relevance level). Skipped when an earlier step
    # stopped for an error or a cap, so a stopped run does not spend more.
    capped = max_cost is not None and spent() >= max_cost
    if not any(x.error for x in s.steps) and not capped:
        retry = retry_failed_uploads(engine, state.get("config") or config_in, llm_client, run_id=s.run_id,
                                     echo=echo, max_cost=None if max_cost is None else max(max_cost - spent(), 0.0))
        if retry.found or retry.still_failed or retry.internal_error:
            s.upload_retry = retry
            step = StepResult("重試失敗的上傳", count=retry.found, cost_usd=retry.cost_usd, detail=retry.detail,
                              key="upload_retry",
                              params={"found": retry.found, "marked_done": retry.marked_done,
                                      "retried_ok": retry.retried_ok, "still_failed": retry.still_failed,
                                      "not_tried": retry.not_tried, "budget_stop": retry.budget_stop,
                                      "cap_stop": retry.cap_stop})
            if retry.internal_error:       # the retry broke before it could count anything: say so, never pass quietly
                step.error = "處理時出錯（詳見動態紀錄）"
            elif retry.budget_stop:        # the monthly cap is an error for the run (the per-run cap is not)
                step.error = "達到本月 AI 花費上限，停止"
            s.steps.append(step)

    log_activity(STEP_RUN, run_id=s.run_id, result_count=len(new_ids), cost_usd=s.cost_usd or None,
                 reason=(" | ".join(f"{x.name}: {x.count}, failed {x.failed}" for x in s.steps)
                         + f" | new reports {len(new_ids)} | total US${s.cost_usd:.4f}"),
                 reason_code="activity.pipeline_run",
                 reason_params={"new_reports": len(new_ids), "total_cost": round(s.cost_usd, 4),
                                "steps": len(s.steps), "failed": s.failed},
                 error=f"{s.failed} failures" if s.failed else None, engine=engine)
    return s


def print_pipeline(s: PipelineSummary) -> None:
    print(f"\n==== 總結（run_id {s.run_id}）====")
    print(f"新報告：{len(s.new_report_ids)} 篇；Tavily 搜尋 {s.searches} 次")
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
                                     description="整條流程：關鍵字、搜尋、擷取、日期檢查、篩選、完整報告、摘要（會花錢）")
    parser.add_argument("--topics", help="主題 ID，用逗號分隔，例如 MT-02,CP-01；不填就用 3 個 P1 主題")
    parser.add_argument("--all-pending", action="store_true", help="也處理之前留下、還沒做完的報告")
    parser.add_argument("--summarize-min-relevance", choices=["高", "中"],
                        help="只摘要這個相關度以上的報告（不改 config）")
    parser.add_argument("--summarize-max-per-topic", type=int,
                        help="抽樣摘要：每個主題最多幾篇；其餘高、中報告標成待摘要")
    parser.add_argument("--summarize-budget", type=float, help="這次摘要的花費上限（US$，不改 config）")
    parser.add_argument("--max-cost", type=float, help="這次篩選加摘要的總花費上限（US$）")
    parser.add_argument("--max-searches", type=int, help="這次 Tavily 搜尋次數上限")
    args = parser.parse_args(argv)
    if args.summarize_max_per_topic is not None and args.summarize_max_per_topic < 1:
        parser.error("--summarize-max-per-topic 至少 1")
    topics = [t.strip() for t in args.topics.split(",") if t.strip()] if args.topics else None
    s = run_pipeline(topics, all_pending=args.all_pending, echo=print,
                     summarize_min_relevance=args.summarize_min_relevance,
                     summarize_max_per_topic=args.summarize_max_per_topic,
                     summarize_budget=args.summarize_budget, max_cost=args.max_cost,
                     max_searches=args.max_searches)
    print_pipeline(s)
    return 1 if s.failed else 0
