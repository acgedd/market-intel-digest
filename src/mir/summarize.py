"""Summary step (Sonnet): Chinese summary, key points, cited numbers, readers.

For every report with status "new" whose relevance is in config/summarize.toml
relevance_levels (高 / 中) and that has no summary yet:

1. Input: title, publisher, date, topics, and either the first max_input_chars
   of the full text or, for paid / blocked / failed pages, only the search
   snippet (summary_basis "snippet_only"). The stored full text is never cut.
2. Sonnet answers with structured outputs, validated by SummaryOutput
   (Pydantic). The system prompt (summarize_v1.md) is the same for every
   report and is prompt-cached.
3. Number check (plain code, check_numbers): every number in the summary, key
   points and reader reasons must appear in the text the model was given
   (title + content; for snippet-only reports that is the snippet). Every cited
   quote must appear in that text too. If the check fails, the model rewrites
   once with the problems listed; if it still fails the summary is kept with
   summary_check "needs_review" (需人工確認) and the problems in
   summary_check_note.
4. Snippet-only summaries start with 【僅依搜尋摘要】 (added by code).
5. SharePoint category by code (sharepoint_category): library from config
   ("Public source" for search results); sub folder from the topic category
   (Market Trend / Competitors / Technology). Industry Event topics go to
   Market Trend with the note "待確認 Q3" (both set in config/summarize.toml).
6. status becomes "summarized". Failures are logged and stored in
   summary_error; the report stays "new" and is retried next run.

Each AI call logs tokens, cache tokens and cost (llm.py, step "summarize");
each report adds a "summarize_result" row; the run ends with "summarize_run".
The run stops once max_cost_usd_per_run has been spent.

Run: python -m mir.summarize --limit 3          (costs money, Sonnet)
     python -m mir.summarize --ids 4,18,85
     python -m mir.summarize --ids 4 --redo     summarize again
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir.db import (BASIS_FULL_TEXT, BASIS_SNIPPET_ONLY, CHECK_NEEDS_REVIEW, CHECK_OK, EXTRACT_OK,
                    STATUS_SUMMARIZED, Report, get_engine, init_db, log_activity, new_run_id)
from mir.keywords import KeywordConfig, load_keyword_config
from mir.llm import LLMError, LLMResult, call_sonnet
from mir.prompts import load_prompt, neutralize_tags
from mir.settings import SummarizeSettings, load_summarize_settings

STEP_CALL = "summarize"            # one row per AI call (written by llm.py)
STEP_RESULT = "summarize_result"   # one row per report
STEP_RUN = "summarize_run"         # one row per run

SNIPPET_LABEL = "【僅依搜尋摘要】"
SNIPPET_BASIS_LABEL = "只有摘要（搜尋結果附的一小段文字，不是全文）"
DATE_UNKNOWN_NOTE = "日期不明"
EVENT_ID_PREFIX = "EV"
EVENT_CATEGORY = "Industry Event"
READERS = ("業務", "研發", "PM", "主管")
CHECK_LABEL = {CHECK_OK: "通過", CHECK_NEEDS_REVIEW: "需人工確認"}


# ---------- model output ----------

class CitedNumber(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str = Field(min_length=1)
    quote: str = Field(min_length=1)


class ReaderPick(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reader: Literal["業務", "研發", "PM", "主管"]
    reason: str = Field(min_length=1)


class SummaryOutput(BaseModel):
    """What Sonnet must return for one report."""
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=20)   # prompt asks 150-250 chars; length is not enforced
    key_points: list[str] = Field(min_length=3, max_length=5)
    cited_numbers: list[CitedNumber]
    readers: list[ReaderPick] = Field(min_length=1)

    @field_validator("readers")
    @classmethod
    def _unique_readers(cls, v: list[ReaderPick]) -> list[ReaderPick]:
        names = [r.reader for r in v]
        if len(names) != len(set(names)):
            raise ValueError("同一類讀者出現兩次")
        return v


SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "key_points": {"type": "array", "items": {"type": "string"}},
        "cited_numbers": {"type": "array", "items": {
            "type": "object",
            "properties": {"number": {"type": "string"}, "quote": {"type": "string"}},
            "required": ["number", "quote"], "additionalProperties": False}},
        "readers": {"type": "array", "items": {
            "type": "object",
            "properties": {"reader": {"type": "string", "enum": list(READERS)},
                           "reason": {"type": "string"}},
            "required": ["reader", "reason"], "additionalProperties": False}},
    },
    "required": ["summary", "key_points", "cited_numbers", "readers"],
    "additionalProperties": False,
}


class OutputError(ValueError):
    """The model's answer is not valid JSON or breaks a rule."""


def parse_output(text: str) -> SummaryOutput:
    try:
        return SummaryOutput.model_validate_json(text)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(x) for x in first.get("loc", ())) or "JSON"
        raise OutputError(f"AI 回傳格式不符（{where}：{first.get('msg')}）") from exc


# ---------- number check (plain code) ----------

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', " ": " "})


def _normalize(text: str) -> str:
    """Full-width to half-width, curly to straight quotes, collapse whitespace."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES)
    return " ".join(text.split())


def numbers_in(text: str) -> list[str]:
    """Numbers in the text, normalized: '1,234' -> '1234'; order kept, no duplicates."""
    found = []
    for token in _NUMBER_RE.findall(_normalize(text)):
        token = token.replace(",", "")
        if token not in found:
            found.append(token)
    return found


# Only "data" numbers are checked: money, percentages (incl. CAGR), forecast years,
# quantities. Topic IDs (MT-01), dates, section numbers, standard names (IEC 62443),
# product names (Q3, Wi-Fi 7) are not data and are skipped.
_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DATE_RES = [
    re.compile(r"(?<!\d)\d{4}\s*[-/年]\s*(?:0?[1-9]|1[0-2])(?:\s*[-/月]\s*\d{1,2}\s*日?|\s*月)?(?!\d)"),
    re.compile(r"(?<!\d)\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?"),
    re.compile(r"(?<!\d)\d{1,2}\s*日"),
    re.compile(r"(?<!\d)\d{1,2}/\d{1,2}/\d{2,4}(?!\d)"),
    re.compile(_MONTHS + r"\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}(?!\d)", re.IGNORECASE),
    re.compile(r"(?<!\d)\d{1,2}(?:st|nd|rd|th)?\s+" + _MONTHS + r",?\s+\d{4}(?!\d)", re.IGNORECASE),
    re.compile(r"\b" + _MONTHS + r"\s+\d{4}(?!\d)", re.IGNORECASE),
]
_SKIP_BEFORE = re.compile(
    r"(?:[A-Za-z]-?|第\s*|#\s*|\b(?:chapter|section|sec\.|page|pp?\.|fig\.|figure|table|appendix|part|step|"
    r"item|no\.|iec|iso|ieee|en|ul|nist|sp|release|rel\.|gen|industry|level|version|wi-fi|wifi|class|"
    r"cat|type|tier|phase)\s*)$", re.IGNORECASE)
_SKIP_AFTER = re.compile(r"^\s*(?:[章節頁條]|\.\d+\s*[節章])")
_CURRENCY_BEFORE = re.compile(r"(?:US\$|NT\$|HK\$|\$|USD|EUR|TWD|NTD|RMB|€|£|¥)\s*$", re.IGNORECASE)
_UNIT = (r"(?:%|percent|個?百分點|億|萬|千|百萬|兆|美元|元|台幣|歐元|人民幣|日圓|million|billion|trillion|"
         r"thousand|bn|mn|[BMKT](?![A-Za-z])|倍|x(?![A-Za-z])|家|個|項|台|部|座|名|人|位|次|種|款|套|件|筆|處|國|"
         r"年|個?月|週|天|小時|分鐘|秒|毫秒|ms\b|GB|TB|MB|Gbps|Mbps|GHz|MHz|kW|MW|GW|units?|devices?|"
         r"companies|vendors?|nodes?|ports?|sites?|factories|plants?|employees|customers?|countries|"
         r"years?|months?|days?|hours?)")
_UNIT_AFTER = re.compile(r"^\s*(?:[-–~至到]\s*\d+(?:\.\d+)?\s*)?" + _UNIT, re.IGNORECASE)


def data_numbers_in(text: str) -> list[str]:
    """Numbers that are data (money, %, CAGR, forecast years, quantities), normalized like numbers_in."""
    text = _normalize(text)
    date_spans = [m.span() for rx in _DATE_RES for m in rx.finditer(text)]
    found = []
    for m in _NUMBER_RE.finditer(text):
        start, end = m.span()
        token = m.group().replace(",", "")
        if any(s <= start and end <= e for s, e in date_spans):
            continue
        before, after = text[max(0, start - 12):start], text[end:end + 16]
        money = _CURRENCY_BEFORE.search(before) is not None
        if not money and (_SKIP_BEFORE.search(before) or _SKIP_AFTER.match(after)):
            continue
        if re.fullmatch(r"0\d+", token):          # zero-padded: 01, 007 (IDs, numbering)
            continue
        is_year = re.fullmatch(r"(?:19|20)\d\d", token) is not None
        is_big = "," in m.group() or (token.isdigit() and int(token) >= 1000)
        if (money or _UNIT_AFTER.match(after) or is_year or is_big) \
                and token not in found:
            found.append(token)
    return found


def check_numbers(output: SummaryOutput, source: str) -> list[str]:
    """Problems found; empty list = every data number and every quote is in the source text."""
    source_numbers = set(numbers_in(source))
    source_norm = _normalize(source)
    problems = []
    written = "\n".join([output.summary, *output.key_points, *(r.reason for r in output.readers)])
    for n in data_numbers_in(written):
        if n not in source_numbers:
            problems.append(f"數字「{n}」不在原文中")
    for c in output.cited_numbers:
        quote = _normalize(c.quote)
        if quote not in source_norm:
            problems.append(f"引用句不在原文中：「{c.quote[:80]}」")
            continue
        wanted = numbers_in(c.number)
        if wanted and not set(wanted) <= set(numbers_in(quote)):
            problems.append(f"數字「{c.number}」不在它的引用句裡")
    return problems


# ---------- SharePoint category (plain code) ----------

@dataclass(frozen=True)
class Category:
    library: str
    subfolder: str | None      # Market Trend / Competitors / Technology
    subcategory: str | None    # topic subcategory from the workbook, e.g. IT/OT Convergence
    note: str | None           # e.g. 待確認 Q3


def main_topic_id(r: Report) -> str | None:
    """The search topic if the filter confirmed it, else the filter's first topic."""
    filtered = [t for t in (r.topic_ids or "").split(",") if t]
    if r.keyword_id and (not filtered or r.keyword_id in filtered):
        return r.keyword_id
    return filtered[0] if filtered else r.keyword_id


def sharepoint_category(topic_id: str | None, config: KeywordConfig,
                        settings: SummarizeSettings) -> Category:
    topic = next((t for t in config.topics if t.id == topic_id), None)
    if topic:
        category, subcategory = topic.category, topic.subcategory or None
    elif (topic_id or "").upper().startswith(EVENT_ID_PREFIX):
        category, subcategory = EVENT_CATEGORY, None
    else:
        return Category(settings.library, None, None, f"找不到主題 {topic_id or '-'}，需人工分類")
    subfolder = settings.subfolder_by_category.get(category)
    if subfolder is None:
        return Category(settings.library, None, subcategory, f"類別「{category}」沒有對應的子資料夾，需人工分類")
    return Category(settings.library, subfolder, subcategory, settings.subfolder_notes.get(category))


# ---------- prompt ----------

def report_input(r: Report, max_chars: int) -> tuple[str, str] | None:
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
        label = SNIPPET_BASIS_LABEL
    return load_prompt(
        f"{version}_input",
        title=neutralize_tags(r.title or "（無標題）"),
        publisher=neutralize_tags(r.publisher or r.source_domain or "（不明）"),
        published=r.published_at.isoformat() if r.published_at else DATE_UNKNOWN_NOTE,
        topics=r.topic_ids or r.keyword_id or "（不明）",
        basis=label,
        content=neutralize_tags(content),
    )


def with_snippet_label(summary: str, basis: str) -> str:
    text = summary.strip()
    if basis != BASIS_SNIPPET_ONLY:
        return text
    text = re.sub(r"^[【\[（(]?\s*僅依搜尋摘要\s*[】\]）)]?\s*[:：]?\s*", "", text)
    return SNIPPET_LABEL + text


# ---------- run ----------

@dataclass
class SummaryRow:
    report_id: int
    title: str
    basis: str | None = None
    output: SummaryOutput | None = None
    category: Category | None = None
    check: str | None = None
    problems: list[str] = field(default_factory=list)
    attempts: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_savings_usd: float = 0.0
    cost_usd: float = 0.0
    error: str | None = None
    final_summary: str | None = None

    def add(self, result: LLMResult) -> None:
        self.attempts += 1
        self.input_tokens += result.input_tokens + result.cache_read_tokens + result.cache_write_tokens
        self.output_tokens += result.output_tokens
        self.cache_read_tokens += result.cache_read_tokens
        self.cache_savings_usd += result.cache_savings_usd
        self.cost_usd += result.cost_usd


@dataclass
class SummarizeSummary:
    run_id: str
    rows: list[SummaryRow] = field(default_factory=list)
    stopped_for_budget: bool = False

    @property
    def cost_usd(self) -> float:
        return round(sum(r.cost_usd for r in self.rows), 8)

    @property
    def cache_savings_usd(self) -> float:
        return round(sum(r.cache_savings_usd for r in self.rows), 8)

    @property
    def counts(self) -> Counter:
        c = Counter(r.check for r in self.rows if r.check)
        c["error"] = sum(1 for r in self.rows if r.error)
        return c


def select_for_summary(session: Session, levels: tuple[str, ...], ids: list[int] | None = None,
                       limit: int | None = None) -> list[Report]:
    stmt = (select(Report)
            .where(Report.status == "new", Report.relevance_level.in_(levels), Report.summary.is_(None))
            .order_by(Report.id))
    if ids:
        stmt = stmt.where(Report.id.in_(ids))
    if limit:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def _call(prompt: str, system: str, settings: SummarizeSettings, r: Report, run_id: str,
          client, engine) -> LLMResult:
    return call_sonnet(prompt, step=STEP_CALL, system=system, max_tokens=settings.max_output_tokens,
                       effort=settings.effort, json_schema=SUMMARY_SCHEMA, cache_system=True,
                       run_id=run_id, keyword_id=r.keyword_id, client=client, engine=engine)


def _save_error(engine, report_id: int, message: str) -> None:
    with Session(engine) as session, session.begin():
        session.get(Report, report_id).summary_error = message


def _save(engine, row: SummaryRow, version: str) -> None:
    out, cat = row.output, row.category
    with Session(engine) as session, session.begin():
        r = session.get(Report, row.report_id)
        r.summary = row.final_summary
        r.key_points = json.dumps(out.key_points, ensure_ascii=False)
        r.cited_numbers = json.dumps([c.model_dump() for c in out.cited_numbers], ensure_ascii=False)
        r.readers = json.dumps([x.model_dump() for x in out.readers], ensure_ascii=False)
        r.library, r.category, r.subcategory, r.category_note = (cat.library, cat.subfolder,
                                                                  cat.subcategory, cat.note)
        r.summary_basis = row.basis
        r.summary_check = row.check
        r.summary_check_note = "；".join(row.problems) or None
        r.summary_prompt_version = version
        r.summarized_at = datetime.now(UTC)
        r.summary_error = None
        r.status = STATUS_SUMMARIZED


def summarize_reports(config: KeywordConfig | None = None, settings: SummarizeSettings | None = None, *,
                      ids: list[int] | None = None, limit: int | None = None, engine=None, client=None,
                      run_id: str | None = None, echo=None) -> SummarizeSummary:
    engine = init_db(engine or get_engine())
    config = config or load_keyword_config()
    settings = settings or load_summarize_settings()
    echo = echo or (lambda *_: None)
    summary = SummarizeSummary(run_id=run_id or new_run_id())
    version = settings.prompt_version
    system = load_prompt(version)

    with Session(engine, expire_on_commit=False) as session:
        reports = select_for_summary(session, settings.relevance_levels, ids, limit)

    for r in reports:
        if summary.cost_usd >= settings.max_cost_usd_per_run:
            summary.stopped_for_budget = True
            remaining = len(reports) - len(summary.rows)
            log_activity(STEP_RUN, run_id=summary.run_id,
                         reason=f"已花 US${summary.cost_usd:.4f}，達到單次上限 "
                                f"US${settings.max_cost_usd_per_run:g}；尚有 {remaining} 篇未摘要",
                         error="cost limit reached; waiting for a person to decide", engine=engine)
            echo(f"  已達單次花費上限 US${settings.max_cost_usd_per_run:g}，停止。尚有 {remaining} 篇未摘要。")
            break

        row = SummaryRow(report_id=r.id, title=r.title or "")
        summary.rows.append(row)
        try:
            prepared = report_input(r, settings.max_input_chars)
            if prepared is None:
                raise OutputError("沒有全文也沒有搜尋摘要，無法摘要")
            row.basis, content = prepared
            source = f"{r.title or ''}\n{content}"     # what the model saw = what numbers are checked against
            prompt = build_user_prompt(r, row.basis, content, version, settings.max_input_chars)

            result = _call(prompt, system, settings, r, summary.run_id, client, engine)
            row.add(result)
            if result.truncated:
                raise OutputError("AI 回答被截斷（max_output_tokens 太小）")
            row.output = parse_output(result.text)
            row.problems = check_numbers(row.output, source)

            if row.problems:   # one rewrite with the problems listed
                echo(f"  [重寫] #{r.id} 數字檢查沒過：{'；'.join(row.problems)}")
                retry = prompt + "\n\n" + load_prompt(f"{version}_retry",
                                                      problems="\n".join(f"- {p}" for p in row.problems))
                result = _call(retry, system, settings, r, summary.run_id, client, engine)
                row.add(result)
                try:
                    if result.truncated:
                        raise OutputError("AI 回答被截斷（max_output_tokens 太小）")
                    second = parse_output(result.text)
                    row.output, row.problems = second, check_numbers(second, source)
                except OutputError as exc:   # keep the first answer, flag it for a person
                    row.problems = row.problems + [f"重寫失敗：{exc}"]
        except (LLMError, OutputError) as exc:
            row.error = str(exc)
            _save_error(engine, r.id, row.error)
            log_activity(STEP_RESULT, run_id=summary.run_id, keyword_id=r.keyword_id,
                         source=r.source_domain, result_count=1, kept_count=0,
                         reason=f"report_id={r.id} | basis={row.basis}", error=row.error, engine=engine)
            echo(f"  [錯誤] #{r.id} {row.error}")
            continue

        row.check = CHECK_NEEDS_REVIEW if row.problems else CHECK_OK
        row.category = sharepoint_category(main_topic_id(r), config, settings)
        row.final_summary = with_snippet_label(row.output.summary, row.basis)
        _save(engine, row, version)
        cat = row.category
        log_activity(STEP_RESULT, run_id=summary.run_id, keyword_id=r.keyword_id, source=r.source_domain,
                     result_count=1, kept_count=1,
                     reason=(f"{CHECK_LABEL[row.check]} | basis={row.basis} | attempts={row.attempts} | "
                             f"{cat.library} / {cat.subfolder or '-'}{' (' + cat.note + ')' if cat.note else ''} | "
                             f"readers={','.join(x.reader for x in row.output.readers)} | "
                             f"{len(row.output.summary)} chars | report_id={r.id}"
                             + (f" | problems: {'；'.join(row.problems)}" if row.problems else "")),
                     engine=engine)
        echo(f"  [{CHECK_LABEL[row.check]}] #{r.id} {cat.subfolder or '-'} {row.final_summary[:40]}…")

    c = summary.counts
    log_activity(STEP_RUN, run_id=summary.run_id, result_count=len(summary.rows),
                 kept_count=c[CHECK_OK] + c[CHECK_NEEDS_REVIEW],
                 input_tokens=sum(r.input_tokens for r in summary.rows),
                 output_tokens=sum(r.output_tokens for r in summary.rows),
                 cache_read_tokens=sum(r.cache_read_tokens for r in summary.rows),
                 cost_usd=summary.cost_usd,
                 reason=(f"ok={c[CHECK_OK]} needs_review={c[CHECK_NEEDS_REVIEW]} error={c['error']} | "
                         f"snippet_only={sum(1 for r in summary.rows if r.basis == BASIS_SNIPPET_ONLY)} | "
                         f"cache saved US${summary.cache_savings_usd:.6f} | prompt={version}"),
                 engine=engine)
    return summary


def reset_summary(ids: list[int], *, engine=None, run_id: str | None = None) -> int:
    """Clear earlier summaries for these reports so they are summarized again."""
    engine = init_db(engine or get_engine())
    count = 0
    with Session(engine) as session, session.begin():
        for r in session.scalars(select(Report).where(Report.id.in_(ids))):
            if r.status not in ("new", STATUS_SUMMARIZED):
                continue
            r.status = "new"
            r.summary = r.key_points = r.cited_numbers = r.readers = None
            r.category = r.subcategory = r.library = r.category_note = None
            r.summary_basis = r.summary_check = r.summary_check_note = None
            r.summary_prompt_version = r.summarized_at = r.summary_error = None
            count += 1
            log_activity("summarize_reset", run_id=run_id, keyword_id=r.keyword_id, source=r.source_domain,
                         result_count=1, reason=f"report_id={r.id}", engine=engine)
    return count


# ---------- command line ----------

def print_summaries(s: SummarizeSummary) -> None:
    basis_label = {BASIS_FULL_TEXT: "全文", BASIS_SNIPPET_ONLY: "只有摘要", None: "-"}
    for row in s.rows:
        print(f"\n#{row.report_id}  {row.title[:80]}")
        print(f"  依據：{basis_label[row.basis]}　呼叫 {row.attempts} 次　tokens：輸入 {row.input_tokens}"
              f"（快取讀 {row.cache_read_tokens}）、輸出 {row.output_tokens}　花費：US${row.cost_usd:.4f}")
        if row.error:
            print(f"  錯誤：{row.error}")
            continue
        out, cat = row.output, row.category
        print(f"  數字檢查：{CHECK_LABEL[row.check]}" + (f"（{'；'.join(row.problems)}）" if row.problems else ""))
        print(f"  分類：{cat.library} / {cat.subfolder or '-'}" + (f"（{cat.note}）" if cat.note else "")
              + (f"　子題：{cat.subcategory}" if cat.subcategory else ""))
        print(f"  摘要（{len(out.summary)} 字）：{row.final_summary}")
        print("  重點：")
        for p in out.key_points:
            print(f"    - {p}")
        if out.cited_numbers:
            print("  引用數字：")
            for c in out.cited_numbers:
                print(f"    - {c.number}：{c.quote}")
        print("  讀者：")
        for x in out.readers:
            print(f"    - {x.reader}：{x.reason}")
    c = s.counts
    print(f"\nrun_id：{s.run_id}")
    print(f"本次：{len(s.rows)} 篇｜通過 {c[CHECK_OK]}、需人工確認 {c[CHECK_NEEDS_REVIEW]}、錯誤 {c['error']}")
    print(f"本次花費：US${s.cost_usd:.4f}｜快取節省：US${s.cache_savings_usd:.4f}")
    if s.stopped_for_budget:
        print("已達單次花費上限，停止。要繼續請確認後再執行。")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Sonnet 摘要與分類（會花錢）")
    parser.add_argument("--ids", help="只處理這些報告 id，用逗號分隔，例如 4,18,85")
    parser.add_argument("--limit", type=int, help="最多處理幾篇")
    parser.add_argument("--redo", action="store_true", help="清掉 --ids 這些報告之前的摘要再重做")
    args = parser.parse_args(argv)
    if args.redo and not args.ids:
        parser.error("--redo 必須搭配 --ids")
    ids = [int(x) for x in args.ids.split(",") if x.strip()] if args.ids else None
    run_id = new_run_id()
    if args.redo:
        print(f"清除 {reset_summary(ids, run_id=run_id)} 篇之前的摘要，重新摘要")
    s = summarize_reports(ids=ids, limit=args.limit, run_id=run_id, echo=print)
    print_summaries(s)
    return 1 if s.counts["error"] or s.stopped_for_budget else 0


if __name__ == "__main__":
    raise SystemExit(main())
