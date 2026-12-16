"""English version of a report's summary, written on demand (report page button "English").

User decision 2026-11-30: Sonnet writes it from the source text (not a translation of the Chinese
summary): a summary, key points and one reason for each reader. Reader scores and the primary
reader stay those of the Chinese summary. Same number rule as the Chinese summary: every data
number must be in the text the model saw (summarize.unsupported_numbers); one rewrite with the
problems listed; still wrong -> kept with summary_en_check "needs_review" and the problems in
summary_en_check_note, shown in red on the report page.

- Only reports that already have a Chinese summary. Redoing the Chinese summary clears the
  English one (summarize.clear_english).
- The number check covers data numbers written as digits (money, %, years, quantities, numbers of
  1,000 or more), like the Chinese check. Number words ("three", "double") are not checked; the
  prompt asks for numbers exactly as the source writes them.
- One English version is written at a time in this process, so the cost limit is checked against
  everything already spent (and again before a rewrite). Limit: [english] max_cost_usd_per_day in config/summarize.toml, counted
  over the last 24 hours from the activity_log rows of the AI calls (step summarize_en).
- Every AI call is logged by llm.py (step summarize_en); every request ends with one
  summarize_en_result row (who asked, cost, result or error).
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mir.budget import BUDGET_CODE, DAILY_CODE, budget_status, exceeded_message, exceeded_params
from mir.coded import CodedError
from mir.db import (BASIS_REPORT_PDF, BASIS_SNIPPET_ONLY, CHECK_NEEDS_REVIEW, CHECK_OK, PDF_SOURCE_UPLOAD,
                    STATUS_SUMMARIZED, ActivityLog, Report, log_activity)
from mir.llm import LLMError, LLMResult, MonthlyBudgetExceeded, call_sonnet, has_api_key
from mir.prompts import load_prompt, neutralize_tags
from mir.settings import EnglishSettings, SummarizeSettings, load_summarize_settings
from mir.summarize import (DATE_UNKNOWN_NOTE, READERS, OutputError, estimate_text_cost_usd, parse_output,
                           saved_summary_input, unsupported_numbers)

STEP_CALL = "summarize_en"            # one row per AI call (written by llm.py)
STEP_RESULT = "summarize_en_result"   # one row per request
SNIPPET_LABEL_EN = "[Search snippet only] "
MAX_WORDS = 180
# One call must not hold the one-at-a-time lock for the SDK's default 10 minutes, and SDK retries
# are not seen by the cost cap: a short timeout and one retry at most.
CALL_TIMEOUT_SECONDS = 120
CALL_MAX_RETRIES = 1
READER_LABEL_EN = {"業務": "Sales", "研發": "R&D", "PM": "Product management", "主管": "Executives"}
BASIS_LABEL_EN = {"full_text": "full text", BASIS_SNIPPET_ONLY: "search snippet only (not the full text)",
                  BASIS_REPORT_PDF: "full text of the report PDF"}


# ---------- model output ----------

class EnglishReader(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reader: Literal["業務", "研發", "PM", "主管"]
    reason: str = Field(min_length=1)


class EnglishOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=20)
    key_points: list[str] = Field(min_length=3, max_length=5)
    readers: list[EnglishReader] = Field(min_length=1)

    @field_validator("readers")
    @classmethod
    def _unique_readers(cls, v: list[EnglishReader]) -> list[EnglishReader]:
        names = [r.reader for r in v]
        if len(names) != len(set(names)):
            raise ValueError("同一類讀者出現兩次")
        return v


ENGLISH_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "key_points": {"type": "array", "items": {"type": "string"}},
        "readers": {"type": "array", "items": {
            "type": "object",
            "properties": {"reader": {"type": "string", "enum": list(READERS)},
                           "reason": {"type": "string"}},
            "required": ["reader", "reason"], "additionalProperties": False}},
    },
    "required": ["summary", "key_points", "readers"],
    "additionalProperties": False,
}


# ---------- errors (the API turns each into an HTTP status) ----------

class EnglishError(CodedError):
    """The English version was not written. The message is shown to the user.
    `code` / `params` (i18n) say the same for the dashboard's own language."""
    status = 502
    code = "english.failed"


class NotFound(EnglishError):
    status = 404
    code = "report.not_found"


class NotReady(EnglishError):
    status = 409
    code = "english.not_ready"


class Busy(EnglishError):
    status = 409
    code = "english.busy"


class OverBudget(EnglishError):
    status = 429
    code = BUDGET_CODE


class NoApiKey(EnglishError):
    status = 501      # not 503: the front end shows a fixed busy text for 503
    code = "english.no_ai_key"


@dataclass
class EnglishResult:
    report_id: int
    generated: bool                     # False: an English version was already there
    cost_usd: float = 0.0
    check: str | None = None
    problems: list[str] = field(default_factory=list)


_one_at_a_time = threading.Lock()


# ---------- helpers ----------

def spent_last_day(engine, now: datetime) -> float:
    """US$ spent on English versions (step summarize_en) in the 24 hours before `now`."""
    since = (now - timedelta(hours=24)).astimezone(UTC).replace(tzinfo=None)
    with Session(engine) as session:
        total = session.scalar(select(func.sum(ActivityLog.cost_usd))
                               .where(ActivityLog.step == STEP_CALL, ActivityLog.created_at >= since))
    return float(total or 0.0)


def readers_to_cover(r: Report) -> list[dict]:
    """[{"reader", "score"}] from the Chinese summary, in its order. Unreadable -> empty list."""
    try:
        entries = json.loads(r.readers or "[]")
    except ValueError:
        return []
    if not isinstance(entries, list):
        return []
    out = []
    for e in entries:
        if isinstance(e, dict) and e.get("reader") in READERS and e["reader"] not in [x["reader"] for x in out]:
            out.append({"reader": e["reader"], "score": e.get("score")})
    return out


def readers_prompt(readers: list[dict], primary: str | None) -> str:
    lines = []
    for x in readers:
        score = f"score {x['score']}" if isinstance(x.get("score"), int) else "score not given"
        lead = ", primary reader" if x["reader"] == primary else ""
        lines.append(f"- {x['reader']} ({READER_LABEL_EN[x['reader']]}): {score}{lead}")
    return "\n".join(lines)


def build_prompt(r: Report, basis: str, content: str, readers: list[dict], version: str,
                 max_chars: int) -> str:
    label = BASIS_LABEL_EN.get(basis, basis)
    full_len = len(r.extracted_text or "")
    if basis == "full_text" and full_len > max_chars:
        label = f"first {max_chars} characters of the full text ({full_len} in all)"
    if basis == BASIS_REPORT_PDF and len(r.report_text or "") > len(content):
        label = f"first {len(content)} characters of the text of the report PDF ({len(r.report_text)} in all)"
    return load_prompt(
        f"{version}_input",
        title=neutralize_tags(r.title or "(no title)"),
        publisher=neutralize_tags(r.publisher or r.source_domain or "(unknown)"),
        published=r.published_at.isoformat() if r.published_at else DATE_UNKNOWN_NOTE,
        basis=label,
        readers=readers_prompt(readers, r.primary_reader),
        content=neutralize_tags(content),
    )


def check_english(out: EnglishOutput, source: str, readers: list[dict]) -> list[str]:
    """Problems found; empty list = the answer keeps every rule the program can check."""
    written = "\n".join([out.summary, *out.key_points, *(x.reason for x in out.readers)])
    problems = [f"數字「{n}」不在原文中" for n in unsupported_numbers(written, source)]
    words = len(out.summary.split())
    if words > MAX_WORDS:
        problems.append(f"英文摘要 {words} 字，超過 {MAX_WORDS} 字")
    wanted, got = [x["reader"] for x in readers], [x.reader for x in out.readers]
    if sorted(wanted) != sorted(got):
        problems.append(f"讀者應該是 {'、'.join(wanted)}，回答的是 {'、'.join(got)}")
    return problems


def with_label(summary: str, basis: str | None) -> str:
    text = summary.strip()
    return SNIPPET_LABEL_EN + text if basis == BASIS_SNIPPET_ONLY else text


# ---------- write one English version ----------

def write_english(report_id: int, *, settings: EnglishSettings, max_input_chars: int, engine, write_engine,
                  write_session: Callable[[], AbstractContextManager[Session]], by: str,
                  client=None, now: Callable[[], datetime] = lambda: datetime.now(UTC),
                  summarize_settings: SummarizeSettings | None = None) -> EnglishResult:
    """Write the English version of one report, or return the one already there.

    engine: read engine; write_engine: for activity_log rows; write_session(): one write transaction.
    summarize_settings: the cost cap of one report for a summary read from a saved PDF ([full_report] in
    config/summarize.toml); None = read from the project's file when it is needed.
    Raises an EnglishError subclass when nothing was written.
    """
    r = _load(report_id, engine)
    if r.summary_en:                       # already written: no lock needed, nothing to pay
        return EnglishResult(report_id, generated=False, check=r.summary_en_check)
    if not _one_at_a_time.acquire(blocking=False):
        _refuse(r, by, write_engine, Busy("另一篇英文版正在產生，請稍候幾秒再按一次"))   # code english.busy
    try:
        return _write(_load(report_id, engine), settings, max_input_chars, engine, write_engine, write_session,
                      by, client, now, summarize_settings)
    finally:
        _one_at_a_time.release()


def _load(report_id: int, engine) -> Report:
    with Session(engine, expire_on_commit=False) as session:
        r = session.get(Report, report_id)
        if r is None:
            raise NotFound("找不到這篇報告")
        session.expunge(r)
    return r


def _refuse(r: Report, by: str, write_engine, exc: EnglishError):
    """Never silent (hard rule 8): a refusal is in activity_log too, then raised."""
    log_activity(STEP_RESULT, keyword_id=r.keyword_id, source=r.source_domain, result_count=1, kept_count=0,
                 reason=f"report_id={r.id} | by {by} | refused ({type(exc).__name__})", error=str(exc),
                 engine=write_engine)
    raise exc


def over_budget(engine, settings: EnglishSettings, now: datetime) -> OverBudget | None:
    spent = spent_last_day(engine, now)
    if spent < settings.max_cost_usd_per_day:
        return None
    return OverBudget(f"過去 24 小時英文版已花 US${spent:.2f}，達到上限 US${settings.max_cost_usd_per_day:g}，"
                      "請明天再試（上限在 config/summarize.toml 的 [english]）", code=DAILY_CODE,
                      params={"spent_usd": f"{spent:.2f}", "limit_usd": f"{settings.max_cost_usd_per_day:g}"})


def monthly_over_budget(engine, now: datetime) -> EnglishError | None:
    """The monthly AI limit (all AI calls, config/schedule.toml or the settings page) has been reached
    (OverBudget, 429), or the saved limit is damaged (EnglishError, 502)."""
    try:
        status = budget_status(engine, now)
    except ValueError as exc:
        return EnglishError(f"無法確認本月 AI 花費上限：{exc}", code="budget.limit_unreadable")
    if not status["exceeded"]:
        return None
    return OverBudget(exceeded_message(status), code=BUDGET_CODE, params=exceeded_params(status))


def pdf_too_costly(content: str, summarize_settings: SummarizeSettings | None) -> NotReady | None:
    """The same guard as the Chinese summary has before it sends the text of a saved PDF: the estimated input
    cost of one read (summarize.estimate_text_cost_usd; a rewrite repeats it) must not be above the cap of one
    report. The Chinese summary passed it with the same text, so this only refuses when the cap was lowered
    since, or the summary was written before the guard looked at the text."""
    cap = summarize_settings or load_summarize_settings()
    estimate, limit = estimate_text_cost_usd(content, cap), cap.max_cost_usd_per_report
    if estimate <= limit:
        return None
    return NotReady(f"這篇的完整報告 PDF 太長：英文版預估費用 US${estimate:.2f} 超過單份上限 US${limit:g}，沒有產生"
                    "（上限在 config/summarize.toml 的 [full_report]）", code="english.report_too_costly",
                    params={"estimate_usd": f"{estimate:.2f}", "limit_usd": f"{limit:g}"})


def _write(r, settings, max_input_chars, engine, write_engine, write_session, by, client, now,
           summarize_settings=None):
    report_id = r.id
    if r.summary_en:                       # written while this request waited for the lock
        return EnglishResult(report_id, generated=False, check=r.summary_en_check)
    if r.status != STATUS_SUMMARIZED or not r.summary:
        _refuse(r, by, write_engine, NotReady("這篇還沒有中文摘要，不能產生英文版", code="english.no_summary"))
    readers = readers_to_cover(r)
    prepared = saved_summary_input(r, max_input_chars)     # the same source as the Chinese summary
    if not readers or prepared is None:
        _refuse(r, by, write_engine, NotReady("這篇的摘要資料不完整（沒有讀者或原文），不能產生英文版",
                                              code="english.incomplete"))
    if client is None and not has_api_key():
        _refuse(r, by, write_engine, NoApiKey("伺服器沒有設定 AI 的 API key，無法產生英文版"))
    refused = over_budget(engine, settings, now()) or monthly_over_budget(engine, now())
    if refused:
        _refuse(r, by, write_engine, refused)

    basis, content = prepared
    # the client chose a PDF that was uploaded: the cost cap of one report does not hold for it (full report C)
    capped = basis == BASIS_REPORT_PDF and r.pdf_source != PDF_SOURCE_UPLOAD
    too_costly = pdf_too_costly(content, summarize_settings) if capped else None
    if too_costly:
        _refuse(r, by, write_engine, too_costly)
    source = f"{r.title or ''}\n{content}"      # what the model saw = what numbers are checked against
    version = settings.prompt_version
    system = load_prompt(version)
    prompt = build_prompt(r, basis, content, readers, version, max_input_chars)
    result = EnglishResult(report_id, generated=True)

    def ask(text: str) -> EnglishOutput:
        answer: LLMResult = call_sonnet(text, step=STEP_CALL, system=system,
                                        max_tokens=settings.max_output_tokens, effort=settings.effort,
                                        json_schema=ENGLISH_SCHEMA, cache_system=True,
                                        keyword_id=r.keyword_id, client=client, engine=write_engine,
                                        timeout=CALL_TIMEOUT_SECONDS, max_retries=CALL_MAX_RETRIES)
        result.cost_usd += answer.cost_usd
        if answer.truncated:
            raise OutputError("AI 回答被截斷（max_output_tokens 太小）")
        return parse_output(answer.text, EnglishOutput)

    def log(error: str | None = None, detail: str = "") -> None:
        log_activity(STEP_RESULT, keyword_id=r.keyword_id, source=r.source_domain, result_count=1,
                     kept_count=0 if error else 1, cost_usd=round(result.cost_usd, 8),
                     reason=f"report_id={r.id} | basis={basis} | by {by}{detail}", error=error,
                     engine=write_engine)

    try:
        out = ask(prompt)
        problems = check_english(out, source, readers)
        if problems and over_budget(engine, settings, now()):    # the first call reached the cap
            problems = problems + ["已達每日花費上限，沒有重寫"]
        elif problems and monthly_over_budget(engine, now()):    # the first call reached the monthly cap
            problems = problems + ["已達本月 AI 花費上限，沒有重寫"]
        elif problems:      # one rewrite with the problems listed
            retry = prompt + "\n\n" + load_prompt(f"{version}_retry",
                                                  problems="\n".join(f"- {p}" for p in problems))
            try:
                out = ask(retry)
                problems = check_english(out, source, readers)
            except (OutputError, MonthlyBudgetExceeded) as exc:   # keep the first answer, flag it for a person
                problems = problems + [f"重寫失敗：{exc}"]
    except MonthlyBudgetExceeded as exc:     # the cap was reached before the first call went out
        log(error=str(exc))
        raise OverBudget(str(exc), code=BUDGET_CODE, params=exc.params) from exc
    except (LLMError, OutputError) as exc:
        log(error=str(exc))
        raise EnglishError(f"英文版產生失敗：{exc}") from exc     # code english.failed: the cause text stays out

    result.check = CHECK_NEEDS_REVIEW if problems else CHECK_OK
    result.problems = problems
    with write_session() as session:
        current = session.get(Report, report_id)
        if current is None or current.summarized_at != r.summarized_at or current.summary != r.summary:
            changed = True
        else:
            changed = False
            if current.summary_en:            # written meanwhile by another process: keep that one
                result.generated = False
            else:
                current.summary_en = with_label(out.summary, r.summary_basis or basis)
                current.key_points_en = json.dumps(out.key_points, ensure_ascii=False)
                current.readers_en = json.dumps([x.model_dump() for x in out.readers], ensure_ascii=False)
                current.summary_en_check = result.check
                current.summary_en_check_note = "；".join(problems) or None
                current.summary_en_prompt_version = version
                current.summary_en_at = now()
    if changed:
        log(error="中文摘要在產生期間被更新，英文版沒有儲存")
        raise EnglishError("中文摘要在產生期間被更新，英文版沒有儲存，請再按一次", code="english.summary_changed")
    log(detail=f" | {result.check} | {len(out.summary.split())} words"
               + (f" | problems: {'；'.join(problems)}" if problems else "")
               + ("" if result.generated else " | already written, not saved"))
    return result
