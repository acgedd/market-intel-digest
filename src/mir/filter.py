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

Every checked report writes one activity_log row (step "date_check"); the
run ends with one "date_check_run" row.

Part 2: Haiku relevance check (check_relevance), only after the date check.
- Input: title, publisher, date (or 日期不明), search topic ID, and either the
  first max_input_chars of the full text (config/filter.toml) or, for paid /
  blocked / failed pages, only the search snippet (filter_basis
  "snippet_only", 只有摘要). The stored full text is never cut.
- Prompt: src/mir/prompts/<prompt_version>.md (system) and
  <prompt_version>_input.md (one report). Disambiguation, exclusion,
  product-line and topic tables are filled in from the keyword workbook.
- Output: structured JSON, validated with FilterVerdict (Pydantic) and against
  the known topic IDs and product-line codes. Invalid output is an error: the
  report stays unfiltered and is retried next run.
- 無關 -> status "filtered_out"; 高 / 中 / 低 stay "new" for the summary step.
- Each AI call logs tokens and cost (llm.py, step "filter"); each report adds
  a "filter_result" row; the run ends with a "filter_run" row. The run stops
  once max_cost_usd_per_run has been spent.

Run: python -m mir.filter                       date check only (no cost)
     python -m mir.filter --relevance --limit 5  Haiku relevance check (costs money)
     python -m mir.filter --relevance --ids 4,53 --redo   filter these again
- The system prompt is the same for every report and is prompt-cached;
  cache read / write tokens and the estimated saving are logged.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from mir.db import (BASIS_FULL_TEXT, BASIS_SNIPPET_ONLY, CONTENT_TYPES, DATE_OK, DATE_TOO_OLD, DATE_UNKNOWN,
                    EXTRACT_OK, STATUS_EXCLUDED, STATUS_FILTERED_OUT, STATUS_SUMMARIZED, ActivityLog, Report,
                    get_engine, init_db, log_activity, new_run_id)
from mir.keywords import SCOPE_REPORT_TYPE, KeywordConfig, load_keyword_config
from mir.llm import LLMError, MonthlyBudgetExceeded, call_haiku
from mir.prompts import load_prompt, neutralize_tags
from mir.search import EVENT_CATEGORY, months_ago
from mir.settings import FilterSettings, load_filter_settings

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


# ======================================================================
# Part 2: Haiku relevance check
# ======================================================================

STEP_FILTER = "filter"            # one row per AI call (written by llm.py, with tokens and cost)
STEP_RESULT = "filter_result"     # one row per report
STEP_RUN = "filter_run"           # one row per run

RelevanceLevel = Literal["高", "中", "低", "無關"]
ReportType = Literal["研究報告", "新聞稿", "產品頁"]
ContentType = Literal["full_report", "news", "short_article"]
RELEVANCE_SCORE = {"高": 1.0, "中": 0.67, "低": 0.33, "無關": 0.0}
SNIPPET_ONLY_LABEL = "只有摘要（搜尋結果附的一小段文字，不是全文）"
AI_IRRELEVANT_PREFIX = "AI 判定無關："
NO_CONTENT_ERROR = "沒有全文也沒有搜尋摘要，無法判斷"


class FilterVerdict(BaseModel):
    """What Haiku must return for one report."""
    model_config = ConfigDict(extra="forbid")

    relevance: RelevanceLevel
    reason: str = Field(min_length=1)  # prompt asks for <= 80 chars; longer is not an error
    topic_ids: list[str]
    product_lines: list[str]
    report_type: ReportType
    content_type: ContentType


class VerdictError(ValueError):
    """The model's answer is not valid JSON or breaks a rule."""


def verdict_schema(config: KeywordConfig) -> dict:
    """JSON Schema for structured outputs. Topic IDs and product-line codes are
    limited to the ones in the keyword workbook."""
    return {
        "type": "object",
        "properties": {
            "relevance": {"type": "string", "enum": list(RELEVANCE_SCORE)},
            "reason": {"type": "string"},
            "topic_ids": {"type": "array",
                          "items": {"type": "string", "enum": [t.id for t in config.topics]}},
            "product_lines": {"type": "array",
                              "items": {"type": "string", "enum": [p.code for p in config.product_lines]}},
            "report_type": {"type": "string", "enum": ["研究報告", "新聞稿", "產品頁"]},
            "content_type": {"type": "string", "enum": list(CONTENT_TYPES)},
        },
        "required": ["relevance", "reason", "topic_ids", "product_lines", "report_type", "content_type"],
        "additionalProperties": False,
    }


def parse_verdict(text: str, config: KeywordConfig) -> FilterVerdict:
    """Validate the model's answer. Raises VerdictError with a readable reason."""
    try:
        verdict = FilterVerdict.model_validate_json(text)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(x) for x in first.get("loc", ())) or "JSON"
        raise VerdictError(f"AI 回傳格式不符（{where}：{first.get('msg')}）") from exc
    known_topics = {t.id for t in config.topics}
    known_lines = {p.code for p in config.product_lines}
    bad_topics = [t for t in verdict.topic_ids if t not in known_topics]
    bad_lines = [c for c in verdict.product_lines if c not in known_lines]
    if bad_topics:
        raise VerdictError(f"AI 回傳不存在的主題 ID：{', '.join(bad_topics)}")
    if bad_lines:
        raise VerdictError(f"AI 回傳不存在的產品線代碼：{', '.join(bad_lines)}")
    if verdict.relevance in ("高", "中") and not verdict.topic_ids:   # 低 / 無關 may have none
        raise VerdictError(f"相關度為「{verdict.relevance}」但沒有對應的主題 ID")
    if verdict.report_type == "產品頁" and verdict.relevance in ("高", "中"):
        # the prompt says product pages are always 低; the model sometimes labels the type but not the level
        verdict = verdict.model_copy(update={
            "relevance": "低", "reason": f"{verdict.reason}（產品頁一律判低，程式依規則調整）"})
    return verdict


# ---------- prompt ----------

def _rule_lines(config: KeywordConfig, kinds: tuple[str, ...]) -> str:
    lines = [f"- [{e.kind}] {'、'.join(e.terms)}：{e.rule}" for e in config.exclusions if e.kind in kinds]
    return "\n".join(lines) or "（無）"


def build_system_prompt(config: KeywordConfig, version: str) -> str:
    """System prompt with the workbook tables filled in (same text for every report)."""
    report_rule = config.rule_for(SCOPE_REPORT_TYPE)
    product_lines = "\n".join(
        f"- {p.code}：{p.name_zh}（{p.name_en}）｜{', '.join(p.anchors_en + p.anchors_zh)}"
        for p in config.product_lines) or "（無）"
    topics = "\n".join(
        f"- {t.id}｜{t.category}｜{t.topic_en}（{t.topic_zh}）｜{t.priority}｜{','.join(t.product_lines) or '-'}"
        for t in config.topics) or "（無）"
    return load_prompt(
        version,
        disambiguation_rules=_rule_lines(config, ("消歧",)),
        exclusion_rules=_rule_lines(config, ("排除", "提示")),
        report_type_rule=report_rule.rule if report_rule else "（未設定）",
        product_lines=product_lines,
        topics=topics,
    )


def report_input(r: Report, max_chars: int) -> tuple[str, str] | None:
    """(basis, content) sent to the AI, or None when there is nothing to judge.

    Only reports whose full text was extracted send text, cut to max_chars.
    Paid / blocked / failed pages send only the search snippet.
    """
    if r.extract_status == EXTRACT_OK and r.extracted_text and r.extracted_text.strip():
        return BASIS_FULL_TEXT, r.extracted_text[:max_chars]
    if r.snippet and r.snippet.strip():
        return BASIS_SNIPPET_ONLY, r.snippet.strip()
    return None


def build_user_prompt(r: Report, basis: str, content: str, version: str, max_chars: int) -> str:
    if basis == BASIS_FULL_TEXT:
        full_len = len(r.extracted_text or "")
        label = f"全文前 {max_chars} 字（全文共 {full_len} 字）" if full_len > max_chars else "全文"
    else:
        label = SNIPPET_ONLY_LABEL
    return load_prompt(
        f"{version}_input",
        title=neutralize_tags(r.title or "（無標題）"),
        publisher=neutralize_tags(r.publisher or r.source_domain or "（不明）"),
        published=r.published_at.isoformat() if r.published_at else DATE_UNKNOWN_NOTE,
        keyword_id=r.keyword_id or "（不明）",
        basis=label,
        content=neutralize_tags(content),
    )


# ---------- run ----------

@dataclass
class FilterRow:
    report_id: int
    title: str
    basis: str | None
    verdict: FilterVerdict | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cache_savings_usd: float = 0.0
    error: str | None = None
    previous: str | None = None      # level before this run (refilter only), e.g. "中 (filter_v2)"


@dataclass
class RelevanceSummary:
    run_id: str
    rows: list[FilterRow] = field(default_factory=list)
    stopped_for_budget: bool = False       # the per-run cap or the monthly AI cap stopped the run
    monthly_budget_stop: bool = False      # ... and it was the monthly cap (stopped_for_budget is set too)

    @property
    def cost_usd(self) -> float:
        return round(sum(r.cost_usd for r in self.rows), 8)

    @property
    def cache_savings_usd(self) -> float:
        return round(sum(r.cache_savings_usd for r in self.rows), 8)

    @property
    def counts(self) -> Counter:
        c = Counter(r.verdict.relevance for r in self.rows if r.verdict)
        c["error"] = sum(1 for r in self.rows if r.error)
        return c


def select_for_relevance(session: Session, ids: list[int] | None = None,
                         limit: int | None = None) -> list[Report]:
    """status "new", date checked (ok or unknown), not filtered yet."""
    stmt = (select(Report)
            .where(Report.status == "new", Report.date_status.in_((DATE_OK, DATE_UNKNOWN)),
                   Report.relevance_level.is_(None))
            .order_by(Report.id))
    if ids:
        stmt = stmt.where(Report.id.in_(ids))
    if limit:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def select_for_refilter(session: Session, ids: list[int] | None = None) -> list[Report]:
    """Reports already judged by the AI that are still in play (new, summarized, or set aside as 無關
    by the AI). Used after a prompt change; summaries are kept."""
    stmt = (select(Report)
            .where(Report.relevance_level.is_not(None),
                   Report.date_status.in_((DATE_OK, DATE_UNKNOWN)),
                   or_(Report.status.in_(("new", STATUS_SUMMARIZED)),
                       and_(Report.status == STATUS_FILTERED_OUT,
                            Report.status_reason.like(f"{AI_IRRELEVANT_PREFIX}%"))))
            .order_by(Report.id))
    if ids:
        stmt = stmt.where(Report.id.in_(ids))
    return list(session.scalars(stmt))


def _save_error(engine, report_id: int, message: str, basis: str | None) -> None:
    with Session(engine) as session, session.begin():
        r = session.get(Report, report_id)
        r.filter_error = message
        r.filter_basis = basis


def _save_verdict(engine, report_id: int, v: FilterVerdict, basis: str, version: str) -> None:
    with Session(engine) as session, session.begin():
        r = session.get(Report, report_id)
        r.relevance_level = v.relevance
        r.relevance_score = RELEVANCE_SCORE[v.relevance]
        r.relevance_reason = v.reason
        r.topic_ids = ",".join(v.topic_ids) or None
        r.product_lines = ",".join(v.product_lines) or None
        r.report_type = v.report_type
        r.content_type = v.content_type     # automatic value only; the client's choice lives in report_curation
        r.filter_basis = basis
        r.filter_prompt_version = version
        r.filtered_at = datetime.now(UTC)
        r.filter_error = None
        if r.status == STATUS_SUMMARIZED:
            return            # keep the summary; the newsletter only uses 高 / 中 anyway
        if v.relevance == "無關":
            r.status = STATUS_FILTERED_OUT
            r.status_reason = f"{AI_IRRELEVANT_PREFIX}{v.reason}"
        elif r.status == STATUS_FILTERED_OUT:
            r.status, r.status_reason = "new", None


def check_relevance(config: KeywordConfig | None = None, settings: FilterSettings | None = None, *,
                    ids: list[int] | None = None, limit: int | None = None, engine=None,
                    client=None, run_id: str | None = None, echo=None,
                    refilter: bool = False) -> RelevanceSummary:
    engine = init_db(engine or get_engine())
    config = config or load_keyword_config()
    settings = settings or load_filter_settings()
    echo = echo or (lambda *_: None)
    summary = RelevanceSummary(run_id=run_id or new_run_id())
    version = settings.prompt_version
    system = build_system_prompt(config, version)
    schema = verdict_schema(config)

    with Session(engine, expire_on_commit=False) as session:
        reports = select_for_refilter(session, ids) if refilter else select_for_relevance(session, ids, limit)

    for r in reports:
        if summary.cost_usd >= settings.max_cost_usd_per_run:
            summary.stopped_for_budget = True
            remaining = len(reports) - len(summary.rows)
            log_activity(STEP_RUN, run_id=summary.run_id,
                         reason=f"已花 US${summary.cost_usd:.4f}，達到單次上限 "
                                f"US${settings.max_cost_usd_per_run:g}；尚有 {remaining} 篇未篩選",
                         reason_code="activity.filter_cost_limit",
                         reason_params={"spent": round(summary.cost_usd, 4),
                                        "limit": settings.max_cost_usd_per_run, "remaining": remaining},
                         error="cost limit reached; waiting for a person to decide", engine=engine)
            echo(f"  已達單次花費上限 US${settings.max_cost_usd_per_run:g}，停止。尚有 {remaining} 篇未篩選。")
            break

        row = FilterRow(report_id=r.id, title=r.title or "", basis=None,
                        previous=f"{r.relevance_level} ({r.filter_prompt_version})" if refilter else None)
        summary.rows.append(row)
        prepared = report_input(r, settings.max_input_chars)
        if prepared is None:
            row.error = NO_CONTENT_ERROR
            _save_error(engine, r.id, row.error, None)
            log_activity(STEP_RESULT, run_id=summary.run_id, keyword_id=r.keyword_id,
                         source=r.source_domain, result_count=1, kept_count=0,
                         reason=f"report_id={r.id}", reason_code="activity.filter_error",
                         reason_params={"report_id": r.id}, error=row.error, engine=engine)
            echo(f"  [錯誤] #{r.id} {row.error}")
            continue
        row.basis, content = prepared
        prompt = build_user_prompt(r, row.basis, content, version, settings.max_input_chars)

        try:
            result = call_haiku(prompt, step=STEP_FILTER, system=system,
                                max_tokens=settings.max_output_tokens, json_schema=schema,
                                cache_system=True, run_id=summary.run_id, keyword_id=r.keyword_id,
                                client=client, engine=engine)
            row.input_tokens = result.input_tokens + result.cache_read_tokens + result.cache_write_tokens
            row.output_tokens = result.output_tokens
            row.cache_read_tokens = result.cache_read_tokens
            row.cache_write_tokens = result.cache_write_tokens
            row.cache_savings_usd = result.cache_savings_usd
            row.cost_usd = result.cost_usd
            if result.truncated:
                raise VerdictError("AI 回答被截斷（max_output_tokens 太小）")
            row.verdict = parse_verdict(result.text, config)
        except MonthlyBudgetExceeded as exc:
            # not a problem with this report: stop here, once, and leave the rest waiting (no filter_error)
            summary.rows.pop()
            summary.stopped_for_budget = summary.monthly_budget_stop = True
            remaining = len(reports) - len(summary.rows)
            log_activity(STEP_RUN, run_id=summary.run_id,
                         reason=f"已花 US${summary.cost_usd:.4f}；{exc}；尚有 {remaining} 篇未篩選",
                         reason_code="activity.filter_monthly_stop",
                         reason_params={"spent": round(summary.cost_usd, 4), "remaining": remaining},
                         error=str(exc), engine=engine)
            echo(f"  {exc}。尚有 {remaining} 篇未篩選。")
            break
        except (LLMError, VerdictError) as exc:
            row.error = str(exc)
            _save_error(engine, r.id, row.error, row.basis)
            log_activity(STEP_RESULT, run_id=summary.run_id, keyword_id=r.keyword_id,
                         source=r.source_domain, result_count=1, kept_count=0,
                         reason=f"report_id={r.id} | basis={row.basis}", reason_code="activity.filter_error",
                         reason_params={"report_id": r.id, "basis": row.basis}, error=row.error,
                         engine=engine)
            echo(f"  [錯誤] #{r.id} {row.error}")
            continue

        v = row.verdict
        _save_verdict(engine, r.id, v, row.basis, version)
        date_note = f" | {DATE_UNKNOWN_NOTE}" if r.published_at is None else ""
        log_activity(STEP_RESULT, run_id=summary.run_id, keyword_id=r.keyword_id,
                     source=r.source_domain, result_count=1,
                     kept_count=0 if v.relevance == "無關" else 1,
                     reason=(f"{v.relevance} | {v.report_type} | basis={row.basis}{date_note} | "
                             f"topics={','.join(v.topic_ids) or '-'} | lines={','.join(v.product_lines) or '-'} | "
                             f"{v.reason} | report_id={r.id}"
                             + (f" | previous={row.previous}" if row.previous else "")),
                     reason_code="activity.filter_result",
                     reason_params={"report_id": r.id, "relevance": v.relevance, "report_type": v.report_type,
                                    "basis": row.basis, "topics": ",".join(v.topic_ids),
                                    "lines": ",".join(v.product_lines), "date_unknown": r.published_at is None,
                                    **({"previous": row.previous} if row.previous else {})},
                     engine=engine)
        echo(f"  [{v.relevance}] #{r.id} {v.reason}")

    c = summary.counts
    log_activity(STEP_RUN, run_id=summary.run_id, result_count=len(summary.rows),
                 kept_count=sum(c[k] for k in ("高", "中", "低")),
                 input_tokens=sum(r.input_tokens for r in summary.rows),
                 output_tokens=sum(r.output_tokens for r in summary.rows),
                 cache_read_tokens=sum(r.cache_read_tokens for r in summary.rows),
                 cache_write_tokens=sum(r.cache_write_tokens for r in summary.rows),
                 cost_usd=summary.cost_usd,
                 reason=" ".join(f"{k}={c[k]}" for k in ("高", "中", "低", "無關", "error"))
                        + f" | snippet_only={sum(1 for r in summary.rows if r.basis == BASIS_SNIPPET_ONLY)}"
                        + f" | cache saved US${summary.cache_savings_usd:.6f} | prompt={version}",
                 reason_code="activity.filter_run",
                 reason_params={"high": c["高"], "mid": c["中"], "low": c["低"], "irrelevant": c["無關"],
                                "error": c["error"],
                                "snippet_only": sum(1 for r in summary.rows if r.basis == BASIS_SNIPPET_ONLY),
                                "cache_saved": round(summary.cache_savings_usd, 6), "prompt": version},
                 engine=engine)
    return summary


def reset_filter(ids: list[int], *, engine=None, run_id: str | None = None) -> int:
    """Clear earlier filter results for these reports so they are filtered again
    (e.g. after a prompt change). Reports set to filtered_out by the AI go back to new."""
    engine = init_db(engine or get_engine())
    count = 0
    with Session(engine) as session, session.begin():
        for r in session.scalars(select(Report).where(Report.id.in_(ids))):
            if r.status == STATUS_FILTERED_OUT and (r.status_reason or "").startswith(AI_IRRELEVANT_PREFIX):
                r.status, r.status_reason = "new", None
            if r.status != "new":
                continue
            old = f"{r.relevance_level or '-'} ({r.filter_prompt_version or '-'})"
            r.relevance_level = r.relevance_score = r.relevance_reason = None
            r.topic_ids = r.product_lines = r.report_type = r.content_type = r.filter_basis = None
            r.filter_prompt_version = r.filtered_at = r.filter_error = None
            count += 1
            log_activity("filter_reset", run_id=run_id, keyword_id=r.keyword_id, source=r.source_domain,
                         result_count=1, reason=f"report_id={r.id} | previous={old}", engine=engine)
    return count


def total_filter_cost(engine=None) -> float:
    """All money spent on filter AI calls so far (every run)."""
    engine = engine or get_engine()
    with Session(engine) as session:
        total = session.scalar(select(func.sum(ActivityLog.cost_usd)).where(ActivityLog.step == STEP_FILTER))
    return round(total or 0.0, 6)


# ---------- command line ----------

def _short(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def print_relevance(s: RelevanceSummary, engine=None) -> None:
    basis_label = {BASIS_FULL_TEXT: "全文", BASIS_SNIPPET_ONLY: "只有摘要", None: "-"}
    print()
    for row in s.rows:
        print(f"#{row.report_id}  {_short(row.title, 70)}")
        print(f"    依據：{basis_label[row.basis]}　tokens：輸入 {row.input_tokens}（快取讀 {row.cache_read_tokens}、"
              f"寫 {row.cache_write_tokens}）、輸出 {row.output_tokens}　花費：US${row.cost_usd:.6f}")
        if row.verdict:
            v = row.verdict
            print(f"    相關度：{v.relevance}　型態：{v.report_type}　主題：{','.join(v.topic_ids) or '-'}"
                  f"　產品線：{','.join(v.product_lines) or '-'}")
            print(f"    理由：{v.reason}")
        else:
            print(f"    錯誤：{row.error}")
    c = s.counts
    print(f"\nrun_id：{s.run_id}")
    print(f"本次：{len(s.rows)} 篇｜高 {c['高']}、中 {c['中']}、低 {c['低']}、無關 {c['無關']}、錯誤 {c['error']}")
    snippet_only = sum(1 for r in s.rows if r.basis == BASIS_SNIPPET_ONLY)
    print(f"只有摘要：{snippet_only} 篇")
    print(f"本次花費：US${s.cost_usd:.6f}｜快取節省：US${s.cache_savings_usd:.6f}"
          f"｜篩選累計花費：US${total_filter_cost(engine):.6f}")
    if s.monthly_budget_stop:
        print("已達本月 AI 花費上限，停止。到設定頁調整上限或等下個月。")
    elif s.stopped_for_budget:
        print("已達單次花費上限，停止。要繼續請確認後再執行。")


def print_changes(s: RelevanceSummary) -> None:
    """After --refilter: reports whose level changed."""
    changed = [r for r in s.rows if r.verdict and r.previous
               and r.previous.split(" ")[0] != r.verdict.relevance]
    print()
    print(f"相關度有變：{len(changed)} 篇")
    for r in changed:
        print(f"  #{r.report_id} {r.previous.split(' ')[0]} → {r.verdict.relevance}　{_short(r.title, 50)}"
              f"｜{r.verdict.reason}")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="日期檢查（預設，不花錢）或 Haiku 相關度篩選（--relevance，會花錢）")
    parser.add_argument("--relevance", action="store_true", help="執行 Haiku 相關度篩選")
    parser.add_argument("--ids", help="只處理這些報告 id，用逗號分隔，例如 3,8,15")
    parser.add_argument("--limit", type=int, help="最多處理幾篇")
    parser.add_argument("--refilter", action="store_true",
                        help="換 prompt 後重新篩選所有已篩過的報告（保留已有摘要），列出相關度有變的篇")
    parser.add_argument("--redo", action="store_true",
                        help="清掉 --ids 這些報告之前的篩選結果再重跑（例如換了 prompt）")
    args = parser.parse_args(argv)
    if args.refilter:
        args.relevance = True
    if args.redo and not (args.relevance and args.ids):
        parser.error("--redo 必須搭配 --relevance 和 --ids")

    if not args.relevance:
        s = check_dates(echo=print)
        c = s.counts
        print(f"\nrun_id：{s.run_id}")
        print(f"日期檢查：在期限內 {c[DATE_OK]}、日期不明（保留）{c[DATE_UNKNOWN]}、超過期限（排除）{c[DATE_TOO_OLD]}")
        return 0

    ids = [int(x) for x in args.ids.split(",") if x.strip()] if args.ids else None
    run_id = new_run_id()
    if args.redo:
        print(f"清除 {reset_filter(ids, run_id=run_id)} 篇之前的篩選結果，重新篩選")
    s = check_relevance(ids=ids, limit=args.limit, run_id=run_id, echo=print, refilter=args.refilter)
    print_relevance(s)
    if args.refilter:
        print_changes(s)
    return 1 if s.counts["error"] or s.stopped_for_budget else 0


if __name__ == "__main__":
    raise SystemExit(main())
