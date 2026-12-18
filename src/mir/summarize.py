"""Summary step (Sonnet): Chinese summary, key points, cited numbers, readers.

For every report with status "new" whose relevance is in config/summarize.toml
relevance_levels (高 / 中) and that has no summary yet:

1. Input: title, publisher, date, topics, and either the first max_input_chars
   of the full text or, for paid / blocked / failed pages, only the search
   snippet (summary_basis "snippet_only"). The stored full text is never cut.
   A report whose PDF was saved (full report B, reports.report_text) is
   summarized from the first max_report_chars of that text instead
   (summary_basis "report_pdf"). If reading it is estimated to cost more than
   max_cost_usd_per_report, the PDF is not sent: the summary is written from
   the page as above and reports.report_error says why.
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
   (Market Trend / Competitors / Technology / Exhibition; Industry Event topics go
   to Exhibition, client Q3 2026-11-22). A report about a competitor (workbook
   Key Competitor topics plus extra_competitors) goes to Competitors. All of it is
   set in config/summarize.toml.
6. status becomes "summarized". Failures are logged and stored in
   summary_error; the report stays "new" and is retried next run.
7. Without --ids, after all of these: at most max_full_text_upgrades_per_run
   summaries whose PDF was saved after they were written are written again from
   it (select_for_full_text). The old summary stays until the new one passed
   its checks, then is replaced in one transaction (write_summary_from_pdf).
8. A PDF the client uploaded to a report (full report C) has its own process
   (process_report_pdf.py): a report it is working on is left alone here, also
   when the upload arrives while a summary is being written. The cost cap of
   one report never holds for such a PDF: the client chose to have it read.
9. Before the text of a downloaded PDF is used for the first time, the cheap
   model is asked whether it is the report at all (identity.py). If not, the
   PDF is taken away and the report is treated as if it had none. A run
   without --ids starts with this question for every unchecked PDF.

Each AI call logs tokens, cache tokens and cost (llm.py, step "summarize");
each report adds a "summarize_result" row; the run ends with "summarize_run".
The run stops once max_cost_usd_per_run has been spent.

Run: python -m mir.summarize --limit 3          (costs money, Sonnet)
     python -m mir.summarize --ids 4,18,85
     python -m mir.summarize --ids 4 --redo     summarize again
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from mir import identity
from mir.curation import in_order_of_use
from mir.db import (BASIS_FULL_TEXT, BASIS_REPORT_PDF, BASIS_SNIPPET_ONLY, CHECK_NEEDS_REVIEW, CHECK_OK,
                    EXTRACT_OK, INTERNAL_LIBRARY, PDF_SOURCE_UPLOAD, REPORT_UPLOAD_DONE, REPORT_UPLOAD_FAILED,
                    REPORT_UPLOAD_PROCESSING, STATUS_SUMMARIZED, NewsletterUse, Report, ReportCuration, get_engine,
                    init_db, lock_for_writing, log_activity, new_run_id, summary_is_from_saved_pdf, upload_in_progress,
                    when_not_locked)
from mir.fullreport import reject_pdf
from mir.keywords import KeywordConfig, load_keyword_config
from mir.llm import PRICES, SONNET, LLMError, LLMResult, LLMUnavailable, MonthlyBudgetExceeded, call_sonnet
from mir.prompts import load_prompt, neutralize_tags
from mir.settings import SummarizeSettings, load_summarize_settings

STEP_CALL = "summarize"            # one row per AI call (written by llm.py)
STEP_RESULT = "summarize_result"   # one row per report
STEP_RUN = "summarize_run"         # one row per run
STEP_RESET = "summarize_reset"     # one row per summary that was cleared so it is written again

SNIPPET_LABEL = "【僅依搜尋摘要】"
SNIPPET_BASIS_LABEL = "只有摘要（搜尋結果附的一小段文字，不是全文）"
PDF_BASIS_LABEL = "完整報告 PDF 全文"
PDF_NOT_READ = "沒有讀全文"          # end of the note in reports.report_error when the cost cap kept the PDF from the AI
DATE_UNKNOWN_NOTE = "日期不明"
MONTHLY_NO_REWRITE_NOTE = "已達本月 AI 花費上限，沒有重寫"
REPORT_CAP_NO_REWRITE_NOTE = "超過單份費用上限，沒有重寫"     # a rewrite would send the text of a long PDF once more
EVENT_ID_PREFIX = "EV"
EVENT_CATEGORY = "Industry Event"
READERS = ("業務", "研發", "PM", "主管")
CHECK_LABEL = {CHECK_OK: "通過", CHECK_NEEDS_REVIEW: "需人工確認"}
CHECK_ANSWER_LABELS = {identity.SAME: "相符", identity.DIFFERENT: "不符", identity.UNSURE: "無法確定",
                       identity.NO_ANSWER: "沒有回答"}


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


# ---------- summarize_v2: every reader scored 1-3 ----------

class ReportTooCostly(OutputError):
    """Reading the saved PDF would cost more than one report may; nothing was sent to the AI."""


class PdfNotChecked(OutputError):
    """Nobody has found out yet whether the downloaded PDF is the report at all (identity.py)."""


class SummaryNotReplaced(OutputError):
    """The new summary failed its checks, so the one that passed them stays."""


class SummarySuperseded(OutputError):
    """The client uploaded a PDF to the report while this summary was being written: the summary of that PDF counts,
    this one is not saved. Not a failure of the report."""


class ReaderScore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reader: Literal["業務", "研發", "PM", "主管"]
    score: int = Field(ge=1, le=3)
    reason: str = Field(min_length=1)


class SummaryOutputV2(BaseModel):
    """summarize_v2: same as v1, but all four readers carry a 1-3 score."""
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=20)
    key_points: list[str] = Field(min_length=3, max_length=5)
    cited_numbers: list[CitedNumber]
    readers: list[ReaderScore] = Field(min_length=1)

    @field_validator("readers")
    @classmethod
    def _unique_readers(cls, v: list[ReaderScore]) -> list[ReaderScore]:
        names = [r.reader for r in v]
        if len(names) != len(set(names)):
            raise ValueError("同一類讀者出現兩次")
        return v


SUMMARY_SCHEMA_V2 = {
    **SUMMARY_SCHEMA,
    "properties": {
        **SUMMARY_SCHEMA["properties"],
        "readers": {"type": "array", "items": {
            "type": "object",
            "properties": {"reader": {"type": "string", "enum": list(READERS)},
                           "score": {"type": "integer", "enum": [1, 2, 3]},
                           "reason": {"type": "string"}},
            "required": ["reader", "score", "reason"], "additionalProperties": False}},
    },
}

# ---------- summarize_v3: v2 plus one primary reader ----------

class SummaryOutputV3(SummaryOutputV2):
    """summarize_v3: v2 plus the primary reader (must score 3); at most 3 readers score 2 or more."""
    primary_reader: Literal["業務", "研發", "PM", "主管"]


SUMMARY_SCHEMA_V3 = {
    **SUMMARY_SCHEMA_V2,
    "properties": {**SUMMARY_SCHEMA_V2["properties"],
                   "primary_reader": {"type": "string", "enum": list(READERS)}},
    "required": [*SUMMARY_SCHEMA_V2["required"], "primary_reader"],
}


class ReasonFix(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reader: Literal["業務", "研發", "PM", "主管"]
    reason: str = Field(min_length=1)


class ReasonRewrite(BaseModel):
    """Answer to the reasons-only rewrite: new reasons for the flagged readers; scores stay."""
    model_config = ConfigDict(extra="forbid")
    readers: list[ReasonFix] = Field(min_length=1)


REASON_REWRITE_SCHEMA = {
    "type": "object",
    "properties": {"readers": {"type": "array", "items": {
        "type": "object",
        "properties": {"reader": {"type": "string", "enum": list(READERS)}, "reason": {"type": "string"}},
        "required": ["reader", "reason"], "additionalProperties": False}}},
    "required": ["readers"],
    "additionalProperties": False,
}

OUTPUT_SPECS = {"summarize_v1": (SummaryOutput, SUMMARY_SCHEMA),
                "summarize_v2": (SummaryOutputV2, SUMMARY_SCHEMA_V2),
                "summarize_v3": (SummaryOutputV3, SUMMARY_SCHEMA_V3),
                # v4 = v3 prompt asking for 230 chars (code still checks 250, the gap is a buffer)
                "summarize_v4": (SummaryOutputV3, SUMMARY_SCHEMA_V3)}
MAX_SUMMARY_CHARS = 250
MAX_TOP_READERS = 2          # readers with score 3
LIST_MIN_SCORE = 2           # readers shown / used by the newsletter
MAX_LISTED_READERS = 3       # v3: readers with score 2 or 3, so at least one reader scores 1
VAGUE_PHRASES = ("可作為參考", "可做為參考", "值得參考", "提供參考", "參考價值", "值得關注", "有助於了解",
                 "有助了解", "可以參考", "具參考性")


def output_spec(version: str) -> tuple[type[BaseModel], dict]:
    try:
        return OUTPUT_SPECS[version]
    except KeyError:
        raise OutputError(f"不支援的摘要 prompt 版本：{version}") from None


def parse_output(text: str, model: type[BaseModel] = SummaryOutput):
    try:
        return model.model_validate_json(text)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(x) for x in first.get("loc", ())) or "JSON"
        raise OutputError(f"AI 回傳格式不符（{where}：{first.get('msg')}）") from exc


_CJK = r"　-〿一-鿿＀-￯"
_HALF_TO_FULL = {",": "，", ":": "：", ";": "；", "?": "？", "!": "！", "(": "（", ")": "）"}
_PUNCT_NEAR_CJK = re.compile(r"(?<=[" + _CJK + r"])([,:;?!()])[ ]?|([,:;?!()])(?=[" + _CJK + r"])")


def to_fullwidth_punct(text: str) -> str:
    """Half-width , : ; ? ! ( ) next to Chinese become full-width. Numbers (3.8, 1,250) and
    English names (IEC 62443-4-2) are left alone."""
    text = _PUNCT_NEAR_CJK.sub(lambda m: _HALF_TO_FULL[m.group(1) or m.group(2)], text)
    # a full-width opening bracket closes with a full-width one
    return re.sub(r"（([^（）()]*)\)", r"（\1）", text)


def normalize_v2(out: SummaryOutputV2) -> SummaryOutputV2:
    return out.model_copy(update={
        "summary": to_fullwidth_punct(out.summary),
        "key_points": [to_fullwidth_punct(p) for p in out.key_points],
        "readers": [r.model_copy(update={"reason": to_fullwidth_punct(r.reason)}) for r in out.readers],
    })


def check_format(out: SummaryOutputV2, vague_phrases: tuple[str, ...] = VAGUE_PHRASES) -> list[str]:
    """summarize_v2/v3 rules checked by code; any problem sends the answer back for one rewrite.
    v3 passes vague_phrases=() because banned phrases get a reasons-only rewrite instead."""
    problems = []
    if len(out.summary) > MAX_SUMMARY_CHARS:
        problems.append(f"摘要有 {len(out.summary)} 字，超過 {MAX_SUMMARY_CHARS} 字")
    missing = [r for r in READERS if r not in {x.reader for x in out.readers}]
    if missing:
        problems.append(f"讀者沒有評分：{'、'.join(missing)}")
    top = [x.reader for x in out.readers if x.score == 3]
    if len(top) > MAX_TOP_READERS:
        problems.append(f"給 3 分的讀者有 {len(top)} 類（{'、'.join(top)}），最多 {MAX_TOP_READERS} 類")
    if isinstance(out, SummaryOutputV3):
        listed = [x.reader for x in out.readers if x.score >= LIST_MIN_SCORE]
        if len(listed) > MAX_LISTED_READERS:
            problems.append(f"2 分以上的讀者有 {len(listed)} 類（{'、'.join(listed)}），最多 "
                            f"{MAX_LISTED_READERS} 類；至少要有一類讀者是 1 分")
        primary = next((x for x in out.readers if x.reader == out.primary_reader), None)
        if primary is None or primary.score != 3:
            problems.append(f"主要讀者 {out.primary_reader} 必須是 3 分")
    for x in out.readers:
        vague = [p for p in vague_phrases if p in x.reason]
        if vague:
            problems.append(f"{x.reader} 的理由太空泛（{'、'.join(vague)}），要引用這篇的具體內容")
    return problems


def banned_hits(out: SummaryOutputV2, phrases: tuple[str, ...]) -> dict[str, list[str]]:
    """reader -> banned phrases found in that reader's reason."""
    hits = {}
    for x in out.readers:
        found = [p for p in phrases if p in x.reason]
        if found:
            hits[x.reader] = found
    return hits


def format_hits(hits: dict[str, list[str]]) -> str:
    return "；".join(f"{reader}：{'、'.join(found)}" for reader, found in hits.items())


def apply_reason_fixes(out: SummaryOutputV2, fixes: ReasonRewrite, readers: set[str]) -> SummaryOutputV2:
    """Swap in new reasons for the flagged readers only; scores and other readers stay."""
    new = {f.reader: to_fullwidth_punct(f.reason) for f in fixes.readers if f.reader in readers}
    return out.model_copy(update={"readers": [
        x.model_copy(update={"reason": new[x.reader]}) if x.reader in new else x for x in out.readers]})


def listed_readers(readers: list) -> list:
    """Readers shown in the review file and used by the newsletter: v1 readers all, v2 score >= 2."""
    return [x for x in readers if (x.get("score") if isinstance(x, dict) else getattr(x, "score", None))
            in (None, 2, 3)]


# ---------- number check (plain code) ----------

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', " ": " "})


_MARKDOWN_RE = re.compile(r"\*\*|__|`")
_DASH_BETWEEN_DIGITS = re.compile(r"(?<=\d)[‐‑‒–—−](?=\d)")


def _normalize(text: str) -> str:
    """Full-width to half-width, curly to straight quotes, Markdown bold / code marks removed,
    whitespace collapsed."""
    text = _MARKDOWN_RE.sub("", unicodedata.normalize("NFKC", text).translate(_QUOTES))
    text = _DASH_BETWEEN_DIGITS.sub("-", text)          # 62443–4–1 (en dash) reads as 62443-4-1
    return " ".join(text.split())


_MONTH_NUMBER = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
                 "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_MONTH_WORD = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
               r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
_EN_DATE_RES = [
    re.compile(r"(?<!\d)\d{1,2}(?:st|nd|rd|th)?\s+" + _MONTH_WORD + r",?\s+\d{4}(?!\d)", re.IGNORECASE),
    re.compile(r"\b" + _MONTH_WORD + r"\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}(?!\d)", re.IGNORECASE),
    re.compile(r"\b" + _MONTH_WORD + r"\s+\d{4}(?!\d)", re.IGNORECASE),
]
_MONTH_IN_DATE = re.compile(r"\b" + _MONTH_WORD + r"(?![a-z])", re.IGNORECASE)


def months_to_numbers(text: str) -> str:
    """English month names inside dates become numbers: '11 December 2027' -> '11 12 2027'."""
    def fix(m: re.Match) -> str:
        return _MONTH_IN_DATE.sub(lambda w: f" {_MONTH_NUMBER[w.group().lower()[:3]]} ", m.group())
    for rx in _EN_DATE_RES:
        text = rx.sub(fix, text)
    return text


# Numbers joined by "-" such as 4-1, 62443-4-1, 2026-2034, 2025-11-15. It starts only where a number starts and never
# gives a digit back, so a page of digits is read once; what it matches is the same as without these two.
_COMPOUND_RE = re.compile(r"(?<!\d)(?<!\d[.,])\d++(?:[.,]\d++)*+(?:-\d++(?:[.,]\d++)*+)++")
MAX_ID_TAIL_PARTS = 40          # no real ID has more parts; the tails of one with thousands would fill the memory
_YEAR_RE = re.compile(r"(?:19|20)\d\d")


def is_identifier(compound: str) -> bool:
    """True for a part / clause ID read as one piece (4-1, 4-2, 3-3, 62443-4-1).
    A range goes up (2026-2034, 3-5) and a date starts with a year (2025-11-15): their
    numbers are read one by one."""
    parts = compound.replace(",", "").split("-")
    if _YEAR_RE.fullmatch(parts[0]):
        return False
    if len(parts) >= 3:
        return True
    try:
        return float(parts[1]) <= float(parts[0])
    except ValueError:
        return True


def _identifier_spans(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in _COMPOUND_RE.finditer(text) if is_identifier(m.group())]


def identifier_pieces(compound: str) -> list[str]:
    """What an ID vouches for: the whole ID, its tail parts ('4-1' of 62443-4-1), the standard
    number when it has 3+ digits (62443, 60802) and a trailing year (60802-2026 -> 2026).
    Never a lone small part: the 1 in 4-1 is not a number of its own."""
    parts = compound.replace(",", "").split("-")
    pieces = ["-".join(parts)] + ["-".join(parts[i:]) for i in range(max(1, len(parts) - MAX_ID_TAIL_PARTS),
                                                                     len(parts) - 1)]
    if len(parts[0]) >= 3:
        pieces.append(parts[0])
    if _YEAR_RE.fullmatch(parts[-1]):
        pieces.append(parts[-1])
    return pieces


def numbers_in(text: str) -> list[str]:
    """Numbers in the text, normalized: '1,234' -> '1234'; order kept, no duplicates.
    A part / clause ID is read as a piece (identifier_pieces): '62443-4-1' gives 62443-4-1,
    4-1 and 62443, never '4' or '1'. So a lone 1 does not match 4-1, and 4-1 matches only
    text that says 4-1 (also as the tail of 62443-4-1). Decimals stay whole: '3.1' is not '1'."""
    text = _normalize(text)
    ids = iter(_identifier_spans(text))
    start, end = next(ids, (len(text), len(text)))          # the first ID that is not behind us
    found: dict[str, None] = {}                             # in the order they were found
    for m in _NUMBER_RE.finditer(text):
        while m.start() >= end:
            start, end = next(ids, (len(text), len(text)))
        if m.start() < start:
            found[m.group().replace(",", "")] = None
        elif m.start() == start:
            found.update(dict.fromkeys(identifier_pieces(text[start:end])))
    return list(found)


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
    skip_spans = sorted(date_spans + _identifier_spans(text))   # part / clause IDs (4-1, 62443-4-1) are not data
    passed, skip_to = 0, -1                     # the spans that started so far reach up to skip_to
    found: dict[str, None] = {}
    for m in _NUMBER_RE.finditer(text):
        start, end = m.span()
        token = m.group().replace(",", "")
        while passed < len(skip_spans) and skip_spans[passed][0] <= start:
            skip_to = max(skip_to, skip_spans[passed][1])
            passed += 1
        if end <= skip_to:
            continue
        before, after = text[max(0, start - 12):start], text[end:end + 16]
        money = _CURRENCY_BEFORE.search(before) is not None
        if not money and (_SKIP_BEFORE.search(before) or _SKIP_AFTER.match(after)):
            continue
        if re.fullmatch(r"0\d+", token):          # zero-padded: 01, 007 (IDs, numbering)
            continue
        is_year = re.fullmatch(r"(?:19|20)\d\d", token) is not None
        is_big = "," in m.group() or (token.isdigit() and (len(token) > 18 or int(token) >= 1000))
        if money or _UNIT_AFTER.match(after) or is_year or is_big:
            found[token] = None
    return list(found)


def unsupported_numbers(written: str, source: str) -> list[str]:
    """Data numbers in `written` that the source text does not have (normalized, without repeats)."""
    source_numbers = set(numbers_in(source)) | set(numbers_in(months_to_numbers(_normalize(source))))
    return [n for n in data_numbers_in(written) if n not in source_numbers]


def check_numbers(output: SummaryOutput, source: str) -> list[str]:
    """Problems found; empty list = every data number and every quote is in the source text."""
    source_norm = _normalize(source)
    written = "\n".join([output.summary, *output.key_points, *(r.reason for r in output.readers)])
    problems = [f"數字「{n}」不在原文中" for n in unsupported_numbers(written, source)]
    for c in output.cited_numbers:
        quote = _normalize(c.quote)
        if quote not in source_norm:
            problems.append(f"引用句不在原文中：「{c.quote[:80]}」")
            continue
        wanted = numbers_in(months_to_numbers(_normalize(c.number)))
        if wanted and not set(wanted) <= set(numbers_in(months_to_numbers(quote))):
            problems.append(f"數字「{c.number}」不在它的引用句裡")
    return problems


# ---------- key numbers (plain code) ----------
# Every cited number is still checked. Only "key data" is shown to readers and used by the
# newsletter: money, percentages, CAGR, market size, counts, fines, deadlines (full dates
# and durations). Bare years, standard numbers (IEC 62443, 802.3, 2024/2847), model names
# (MIC-770, IP30) and "Industry 4.0" are left out.

KEY_TYPES = ("市場規模", "金額", "罰款", "CAGR", "百分比", "數量", "期限")
_FULL_DATE_RES = [
    re.compile(r"(?<!\d)\d{1,2}(?:st|nd|rd|th)?\s+" + _MONTH_WORD + r",?\s+\d{4}(?!\d)", re.IGNORECASE),
    re.compile(r"\b" + _MONTH_WORD + r"\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}(?!\d)", re.IGNORECASE),
    re.compile(r"(?<!\d)\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日"),
    re.compile(r"(?<!\d)\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?!\d)"),
]
_SCALE = r"(?:億|萬|千|百萬|兆|million|billion|trillion|bn|mn)"
_CURRENCY_WORD = r"(?:美元|美金|元|歐元|台幣|新台幣|人民幣|日圓|dollars?|euros?)"
_SCALE_AFTER = re.compile(r"^\s*" + _SCALE + r"(?![A-Za-z])", re.IGNORECASE)
_CURRENCY_AFTER = re.compile(r"^\s*(?:" + _SCALE + r"\s*)?" + _CURRENCY_WORD, re.IGNORECASE)
_LETTER_SCALE_AFTER = re.compile(r"^(?:\s*" + _SCALE + r"|[BMKT])(?![A-Za-z])", re.IGNORECASE)  # after $
_PERCENT_AFTER = re.compile(r"^\s*(?:%|percent|個?百分點)", re.IGNORECASE)
_DURATION_AFTER = re.compile(r"^\s*(?:個)?(?:小時|天|日內|週|星期|個月|年內|hours?|days?|weeks?|months?)"
                             r"(?![A-Za-z])", re.IGNORECASE)
_COUNT_AFTER = re.compile(
    r"^\s*(?:萬|億)?\s*(?:[A-Za-z][A-Za-z-]*\s+){0,2}"          # up to two words: "2,400 ransomware attacks"
    r"(?:家|個|項|台|部|座|名|人|位(?!元)|次|種|款|套|件|筆|處|國|units?|devices?|companies|"
    r"vendors?|nodes?|ports?|sites?|factories|plants?|employees|customers?|countries|organi[sz]ations|"
    r"products?|incidents?|attacks?|vulnerabilit(?:y|ies)|respondents|manufacturers|members)(?![A-Za-z])",
    re.IGNORECASE)
_SPEC_UNIT_AFTER = re.compile(
    r"^\s*(?:m|km|cm|mm|meters?|metres?|feet|ft|ms|µs|us|ns|Mbps|Gbps|kbps|MHz|GHz|Hz|W|kW|V|VDC|A|°C|"
    r"公尺|公里|毫秒|位元|瓦|伏)(?![A-Za-z])", re.IGNORECASE)
_FINE_WORDS = re.compile(r"罰|違規|fine[sd]?\b|penalt|non-compliance", re.IGNORECASE)
_MARKET_WORDS = re.compile(r"市場|規模|產值|營收|market|size|revenue|valued", re.IGNORECASE)
_CAGR_WORDS = re.compile(r"CAGR|年複合|複合成長|compound annual", re.IGNORECASE)
_REG_NUMBER = re.compile(r"\d{4}/\d{2,4}")          # EU regulation numbers such as 2024/2847


def _token_pattern(token: str) -> re.Pattern:
    """A number token, allowing thousands separators in the text: 1250000 matches 1,250,000."""
    body = r",?".join(re.escape(ch) for ch in token).replace(r",?\.,?", r"\.")
    return re.compile(r"(?<!\d)(?<!\d[.,])" + body + r"(?!\d)(?![.,]\d)")


def _money_kind(quote: str) -> str:
    return "罰款" if _FINE_WORDS.search(quote) else "市場規模" if _MARKET_WORDS.search(quote) else "金額"


def _classify(text: str, m: re.Match, quote: str, allow_bare: bool = True) -> tuple[str, str] | None:
    """(type, shown value) for the number matched by m inside text, or None if not key data.
    allow_bare=False: a number without any unit is not judged here (the number field alone
    says nothing; the quote decides)."""
    start, end = m.span()
    before, after = text[max(0, start - 12):start], text[end:end + 24]
    token = m.group().replace(",", "")
    cur = _CURRENCY_BEFORE.search(before)
    if cur:                                           # $3.8 billion, US$12M, NT$300 億, EUR 15 000 000
        groups = re.match(r"^(?: \d{3})+(?!\d)", after)
        number = m.group() + (groups.group() if groups else "")
        after = after[len(groups.group()):] if groups else after
        scale = _LETTER_SCALE_AFTER.match(after)
        word = _CURRENCY_AFTER.match(after)
        tail = (word or scale).group().rstrip() if (word or scale) else ""
        return _money_kind(quote), (cur.group() + number + tail).strip()
    if _SKIP_BEFORE.search(before) or _SKIP_AFTER.match(after):
        return None                                   # IDs, sections, IEC 62443, MIC-770, IP30, Industry 4.0
    if re.match(r"^/\d", after) or re.search(r"\d/$", before):
        return None                                   # regulation numbers such as 2024/2847
    word = _CURRENCY_AFTER.match(after)
    if word:                                          # 5 億歐元, 300 萬美元
        return _money_kind(quote), m.group() + word.group().rstrip()
    pct = _PERCENT_AFTER.match(after)
    if pct:
        near = text[max(0, start - 60):end + 20]      # CAGR must be named next to this number
        if text != quote:                             # judged from the number field: look in the quote
            q = _token_pattern(token).search(quote)
            near = quote[max(0, q.start() - 60):q.end() + 20] if q else quote
        return ("CAGR" if _CAGR_WORDS.search(near) else "百分比"), (m.group() + pct.group().rstrip())
    dur = _DURATION_AFTER.match(after)
    if dur:
        return "期限", f"{m.group()} {dur.group().strip()}"
    if re.fullmatch(r"(?:19|20)\d\d", token):
        return None                                   # a bare year is not key data ("2026 industrial devices")
    count = _COUNT_AFTER.match(after)
    if count:                                         # 120 萬台, 15 家, 450 units
        return "數量", f"{m.group()} {count.group().strip()}"
    scale = _SCALE_AFTER.match(after)
    if scale:                                         # 3.8 billion: money in market / fine context, else a count
        kind = _money_kind(quote) if (_MARKET_WORDS.search(quote) or _FINE_WORDS.search(quote)) else "數量"
        return kind, m.group() + scale.group().rstrip()
    if not allow_bare or re.fullmatch(r"(?:19|20)\d\d", token):
        return None                                   # a bare year is not key data
    if _SPEC_UNIT_AFTER.match(after):
        return None                                   # 1000m, 1,000 meters: a spec, not a statistic
    if token.isdigit() and int(token) >= 1000:
        return "數量", m.group()
    return None


def select_key_numbers(cited: list) -> list[dict]:
    """Key data among cited numbers: [{"type", "value", "quote"}], no duplicates."""
    found: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, value: str, quote: str) -> None:
        if (kind, value) not in seen:
            seen.add((kind, value))
            found.append({"type": kind, "value": value, "quote": quote})

    for c in cited:
        number = _normalize(c["number"] if isinstance(c, dict) else c.number)
        quote_raw = c["quote"] if isinstance(c, dict) else c.quote
        quote = _normalize(quote_raw)
        if _REG_NUMBER.fullmatch(number.strip()):
            continue
        # deadline: a full date in the number field, or the number is part of a full date in the quote
        date = next((m.group() for rx in _FULL_DATE_RES for m in rx.finditer(number)), None)
        if date is None:
            tokens = set(numbers_in(months_to_numbers(number)))
            for rx in _FULL_DATE_RES:
                for m in rx.finditer(quote):
                    if tokens and tokens <= set(numbers_in(months_to_numbers(m.group()))):
                        date = m.group()
                        break
                if date:
                    break
        if date:
            add("期限", date, quote_raw)
            continue
        # otherwise judge by the units next to the number: first in the number field, then in the quote
        result = None
        for m in _NUMBER_RE.finditer(number):
            result = _classify(number, m, quote, allow_bare=False)
            if result:
                break
        if result is None:
            tokens = numbers_in(number)
            if tokens:
                m = _token_pattern(tokens[0]).search(quote)
                if m:
                    result = _classify(quote, m, quote)
        if result:
            add(result[0], result[1], quote_raw)
    return found


# ---------- competitor subject (plain code) ----------

def competitor_aliases(config: KeywordConfig, extra: tuple = ()) -> dict[str, list[str]]:
    """Competitor names and aliases from the workbook's Key Competitor topics:
    'Belden (Hirschmann)' -> Belden, Hirschmann; '思科 Cisco' -> 思科, Cisco.
    Then the competitors added in config (SummarizeSettings.extra_competitors), after the
    workbook ones so a workbook competitor wins when both are named."""
    out: dict[str, list[str]] = {}
    for t in config.topics:
        if t.category != "Key Competitor":
            continue
        names: list[str] = []
        for text in (t.topic_en, t.topic_zh):
            for part in re.split(r"[()（）/、,，]", text or ""):
                part = part.strip()
                if not part:
                    continue
                if re.search(r"[一-鿿]", part):    # Chinese name: split "思科 Cisco"
                    names += [p for p in part.split() if p]
                else:
                    names.append(part)
        out[t.id] = list(dict.fromkeys(n for n in names if len(n) >= 2))
    for c in extra:
        out.setdefault(c.id, list(dict.fromkeys(c.aliases)))
    return out


def competitor_for(texts: list[str], aliases: dict[str, list[str]]) -> str | None:
    """Topic ID of the first competitor named in the texts (title, first summary sentence)."""
    for text in texts:
        if not text:
            continue
        for topic_id, names in aliases.items():
            for name in names:
                if re.search(r"[一-鿿]", name):
                    hit = name in text
                else:
                    hit = re.search(r"(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])", text,
                                    re.IGNORECASE) is not None
                if hit:
                    return topic_id
    return None


def summary_subject_texts(title: str | None, summary: str | None) -> list[str]:
    """Where the subject of a report is named: the title and the first sentence of the summary."""
    first = re.split(r"[。！？!?]", (summary or "").replace(SNIPPET_LABEL, ""), maxsplit=1)[0]
    return [title or "", first]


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


COMPETITOR_CATEGORY = "Key Competitor"


def sharepoint_category(topic_id: str | None, config: KeywordConfig,
                        settings: SummarizeSettings, competitor_id: str | None = None) -> Category:
    """Sub folder from the topic category. If the report's subject is a competitor
    (competitor_id, see competitor_for), it goes to Competitors whatever the search topic was."""
    if competitor_id:
        comp = next((t for t in config.topics if t.id == competitor_id), None)
        extra = next((c for c in settings.extra_competitors if c.id == competitor_id), None)
        label = comp.topic_zh if comp else (extra.label if extra else competitor_id)
        subfolder = settings.subfolder_by_category.get(COMPETITOR_CATEGORY)
        if subfolder:
            return Category(settings.library, subfolder, label,
                            settings.subfolder_notes.get(COMPETITOR_CATEGORY))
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


def report_pdf_text(r: Report) -> str | None:
    """The text of the report's saved PDF, or None when there is none (an empty text does not count)."""
    return r.report_text if r.report_text and r.report_text.strip() else None


def saved_summary_input(r: Report, max_chars: int) -> tuple[str, str] | None:
    """(basis, content) the SAVED summary of a report was written from: the part of the PDF text it read when
    its basis is report_pdf, else what report_input gives. The number re-check (quality.py) and the English
    version (summarize_en.py) read the same text as the Chinese summary did, also when a PDF arrived later.
    None when the summary was written from an earlier PDF: its text is not kept."""
    if r.summary_basis == BASIS_REPORT_PDF and not summary_is_from_saved_pdf(r):
        return None
    if r.summary_basis == BASIS_REPORT_PDF and report_pdf_text(r) is not None:
        used = r.report_text_used_chars
        return BASIS_REPORT_PDF, r.report_text[:used] if used else r.report_text
    return report_input(r, max_chars)


def estimate_input_cost_usd(chars: int, settings: SummarizeSettings) -> float:
    """What sending this many characters to Sonnet costs as input (US$), before it is sent: characters over
    chars_per_token tokens at the input price in llm.PRICES (per million tokens). An estimate, used only to
    decide whether one long PDF is read at all."""
    return chars / settings.chars_per_token * PRICES[SONNET][0] / 1_000_000


OTHER_TOKENS_PER_CHAR = 1.5     # tokens counted for one character that is not ASCII (Chinese, Japanese, symbols)


def estimate_text_cost_usd(text: str, settings: SummarizeSettings) -> float:
    """The estimate the cost cap of one report decides with: like estimate_input_cost_usd, but it looks at the
    text. chars_per_token holds for English; a character that is not ASCII is about one token or more, so each
    is counted as OTHER_TOKENS_PER_CHAR tokens (never less than the plain formula gives it). Without this a long
    Chinese PDF would be estimated at a fraction of its cost and the cap would never stop it.
    The amount is for ONE read of the text. A rewrite sends the text again: before each one the estimate is added
    to what the report has already cost, and above the cap the first answer is kept (REPORT_CAP_NO_REWRITE_NOTE)."""
    ascii_chars = len(text.encode("ascii", "ignore"))
    per_char = 1 / settings.chars_per_token
    tokens = ascii_chars * per_char + (len(text) - ascii_chars) * max(OTHER_TOKENS_PER_CHAR, per_char)
    return max(tokens * PRICES[SONNET][0] / 1_000_000, estimate_input_cost_usd(len(text), settings))


def pdf_not_read_note(estimate: float, limit: float) -> str:
    """The sentence stored in reports.report_error. Both amounts are written with as many decimals as it takes
    for the first to read larger than the second."""
    shown, cap = f"{estimate:.2f}", f"{limit:.2f}"
    for digits in (2, 3, 4, 6, 8):
        shown, cap = f"{estimate:.{digits}f}", f"{limit:.{digits}f}"
        if float(shown) > float(cap):
            break
    return f"預估費用 US${shown} 超過單份上限 US${cap.rstrip('0').rstrip('.')}，{PDF_NOT_READ}"


def build_user_prompt(r: Report, basis: str, content: str, version: str, max_chars: int) -> str:
    if basis == BASIS_REPORT_PDF:
        full_len = len(r.report_text or "")
        label = (f"{PDF_BASIS_LABEL}前 {len(content)} 字（全文共 {full_len} 字）" if full_len > len(content)
                 else PDF_BASIS_LABEL)
    elif basis == BASIS_FULL_TEXT:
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
    reasons_rewritten: bool = False     # v3: a reasons-only rewrite was asked for
    reason_flag: str | None = None      # v3: banned phrase still there after the rewrite
    used_chars: int | None = None       # basis report_pdf: characters of the PDF text that were sent
    pdf_note: str | None = None         # the saved PDF was not sent to the AI (cost cap): why
    pdf_read_usd: float = 0.0           # basis report_pdf: the estimated cost of sending that text once
    pdf_sha256: str | None = None       # basis report_pdf: the saved PDF that text belongs to
    superseded: str | None = None       # not saved: the client uploaded a PDF meanwhile (SummarySuperseded)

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
    stopped_for_budget: bool = False       # the per-run cap or the monthly AI cap stopped the run
    monthly_budget_stop: bool = False      # ... and it was the monthly cap (stopped_for_budget is set too)
    upgraded: list[int] = field(default_factory=list)   # summaries replaced by one from a PDF that arrived later
    full_text_waiting: int = 0             # ... and how many still wait for that (only counted without ids)
    checks: Counter = field(default_factory=Counter)    # downloaded PDFs asked about (identity.py): answer -> number
    check_cost_usd: float = 0.0            # ... and what that cost (in cost_usd too)
    unsettled: set[int] = field(default_factory=set)    # asked in vain: not asked again in this run
    outages_in_a_row: int = 0

    @property
    def cost_usd(self) -> float:
        return round(sum(r.cost_usd for r in self.rows) + self.check_cost_usd, 8)

    @property
    def cache_savings_usd(self) -> float:
        return round(sum(r.cache_savings_usd for r in self.rows), 8)

    @property
    def counts(self) -> Counter:
        c = Counter(r.check for r in self.rows if r.check)
        c["error"] = sum(1 for r in self.rows if r.error)
        return c


def _no_upload_in_progress():
    """SQL: no child process is reading a PDF the client uploaded to the report (db.upload_in_progress)."""
    return func.coalesce(Report.report_upload_status, "") != REPORT_UPLOAD_PROCESSING


def select_for_summary(session: Session, levels: tuple[str, ...], ids: list[int] | None = None,
                       limit: int | None = None) -> list[Report]:
    """Reports that wait for their first summary. One with a PDF the client uploaded is wanted whatever its relevance."""
    stmt = (select(Report)
            .where(Report.status == "new", Report.summary.is_(None), _no_upload_in_progress(),
                   or_(Report.relevance_level.in_(levels), Report.pdf_source == PDF_SOURCE_UPLOAD))
            .order_by(Report.id))
    if ids:
        stmt = stmt.where(Report.id.in_(ids))
    if limit:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def _sample_key(r: Report) -> tuple:
    """Full text (of the page or of a saved PDF) before snippet only; then newest published first (unknown
    date last); then id."""
    full = (r.extract_status == EXTRACT_OK and bool(r.extracted_text and r.extracted_text.strip())
            or report_pdf_text(r) is not None)
    published = r.published_at.toordinal() if r.published_at else 0
    return (0 if full else 1, -published, r.id)


def pick_summary_sample(session: Session, ids: list[int] | None, levels: tuple[str, ...],
                        max_per_topic: int) -> list[int]:
    """Sampled summary run: report ids to summarize, at most max_per_topic per search topic.

    Only reports waiting for a summary with a relevance level in `levels`, not a near
    duplicate and not 內容不足. Run quality.run_quality first so both are up to date.
    """
    stmt = select(Report).where(Report.status == "new", Report.relevance_level.in_(levels),
                                Report.summary.is_(None), Report.duplicate_of.is_(None), _no_upload_in_progress(),
                                or_(Report.content_insufficient.is_(None),
                                    Report.content_insufficient.is_(False)))
    if ids is not None:
        stmt = stmt.where(Report.id.in_(ids))
    by_topic: dict[str, list[Report]] = {}
    for r in session.scalars(stmt):
        by_topic.setdefault(r.keyword_id or "-", []).append(r)
    picked = []
    for topic in sorted(by_topic):
        picked += [r.id for r in sorted(by_topic[topic], key=_sample_key)[:max_per_topic]]
    return sorted(picked)


def mark_summary_pending(ids: list[int] | None, levels: tuple[str, ...] = ("高", "中"), *,
                         engine=None) -> int:
    """Flag 高/中 reports still without a summary as 待摘要 (summary_pending). Returns how many.

    Near duplicates and 內容不足 reports are not flagged: they never reach the newsletter.
    """
    engine = init_db(engine or get_engine())
    count = 0
    with Session(engine) as session, session.begin():
        lock_for_writing(session)
        stmt = select(Report).where(Report.status == "new", Report.relevance_level.in_(levels),
                                    Report.summary.is_(None))
        if ids is not None:
            stmt = stmt.where(Report.id.in_(ids))
        for r in session.scalars(stmt):
            r.summary_pending = r.duplicate_of is None and not r.content_insufficient
            count += bool(r.summary_pending)
    return count


def _call(prompt: str, system: str, settings: SummarizeSettings, r: Report, run_id: str,
          client, engine) -> LLMResult:
    return call_sonnet(prompt, step=STEP_CALL, system=system, max_tokens=settings.max_output_tokens,
                       effort=settings.effort, json_schema=output_spec(settings.prompt_version)[1],
                       cache_system=True,
                       run_id=run_id, keyword_id=r.keyword_id, client=client, engine=engine)


def clear_english(r: Report) -> None:
    """Drop the English version (summarize_en.py) of a report's summary."""
    r.summary_en = r.key_points_en = r.readers_en = None
    r.summary_en_check = r.summary_en_check_note = r.summary_en_prompt_version = r.summary_en_at = None


def _save_error(engine, report_id: int, message: str) -> None:
    with Session(engine) as session, session.begin():
        session.get(Report, report_id).summary_error = message


def _superseded(r: Report, row: SummaryRow, from_upload: bool) -> bool:
    """`r` as it is now: the client uploaded a PDF after the text of `row` was loaded, and the summary of that PDF is
    being written or is there already."""
    if r.pdf_source != PDF_SOURCE_UPLOAD:
        return False
    if r.pdf_sha256 != row.pdf_sha256:
        return upload_in_progress(r) or r.summary is not None
    return upload_in_progress(r) and not from_upload


def _save(engine, row: SummaryRow, version: str, from_upload: bool = False) -> None:
    """One transaction, tried again while another process holds the lock: the answer has been paid for.
    from_upload: called by the process that reads the uploaded PDF. Raises SummarySuperseded, with nothing written."""
    when_not_locked(lambda: _write_row(engine, row, version, from_upload))


def _write_row(engine, row: SummaryRow, version: str, from_upload: bool) -> None:
    out, cat = row.output, row.category
    with Session(engine) as session, session.begin():
        lock_for_writing(session)
        r = session.get(Report, row.report_id)
        if _superseded(r, row, from_upload):
            raise SummarySuperseded("寫摘要的時候，這篇報告有新上傳的 PDF；以那份 PDF 的摘要為準，這份沒有儲存")
        r.summary = row.final_summary
        r.key_points = json.dumps(out.key_points, ensure_ascii=False)
        r.cited_numbers = json.dumps([c.model_dump() for c in out.cited_numbers], ensure_ascii=False)
        r.key_numbers = json.dumps(select_key_numbers(out.cited_numbers), ensure_ascii=False)
        r.readers = json.dumps([x.model_dump() for x in out.readers], ensure_ascii=False)
        r.primary_reader = getattr(out, "primary_reader", None)
        r.reader_reason_flag = row.reason_flag
        r.library, r.category, r.subcategory, r.category_note = (
            INTERNAL_LIBRARY if r.internal_only else cat.library, cat.subfolder,
            cat.subcategory, cat.note)
        r.summary_basis = row.basis
        r.report_text_used_chars = row.used_chars
        r.summary_pdf_sha256 = row.pdf_sha256
        if row.basis == BASIS_REPORT_PDF:
            r.full_text_tries = None
        if row.basis == BASIS_REPORT_PDF:
            if r.pdf_sha256 == row.pdf_sha256:
                r.report_error = None      # the PDF was read: an earlier "not read" note no longer holds
                if r.report_upload_status == REPORT_UPLOAD_FAILED:     # ... nor does "the uploaded PDF failed"
                    r.report_upload_status = REPORT_UPLOAD_DONE
        elif row.pdf_note and r.pdf_source != PDF_SOURCE_UPLOAD:
            r.report_error = row.pdf_note
        r.summary_check = row.check
        r.summary_check_note = "；".join(row.problems) or None
        r.summary_prompt_version = version
        r.summarized_at = datetime.now(UTC)
        r.summary_error = None
        r.summary_pending = False
        r.status = STATUS_SUMMARIZED
        clear_english(r)          # an English version of the old summary no longer matches


class _SummaryWriter:
    """Writes summaries with one set of settings: the AI calls, the checks and the rewrites of one report at a time.
    Nothing is saved before save() is called. per_report_cap: whether max_cost_usd_per_report holds (never for a PDF
    the client uploaded). from_upload: this is the process that reads the PDF the client just uploaded."""

    def __init__(self, config: KeywordConfig, settings: SummarizeSettings, engine, client, run_id: str, echo,
                 per_report_cap: bool = True, from_upload: bool = False):
        self.config, self.settings, self.engine, self.client = config, settings, engine, client
        self.run_id, self.echo, self.per_report_cap = run_id, echo, per_report_cap
        self.from_upload = from_upload
        self.version = settings.prompt_version
        self.model = output_spec(self.version)[0]
        self.is_v3 = issubclass(self.model, SummaryOutputV3)
        self.banned = settings.banned_reason_phrases if self.is_v3 else ()
        self.system = (load_prompt(self.version, banned="、".join(f"「{p}」" for p in self.banned) or "（無）")
                       if self.is_v3 else load_prompt(self.version))

    def review(self, out, source: str):
        """(possibly normalized output, problems) for one answer."""
        if issubclass(self.model, SummaryOutputV2):
            out = normalize_v2(out)
            vague = () if self.is_v3 else VAGUE_PHRASES   # v3: banned phrases get a reasons-only rewrite
            return out, check_numbers(out, source) + check_format(out, vague)
        return out, check_numbers(out, source)

    def capped(self, r: Report) -> bool:
        """max_cost_usd_per_report holds for this report. The client chose an uploaded PDF, so it is always read."""
        return self.per_report_cap and r.pdf_source != PDF_SOURCE_UPLOAD

    def rewrite_too_costly(self, row: SummaryRow, r: Report) -> bool:
        """True when one more read of this report's PDF would go over the cap of one report. The answer so far is
        then kept, the note makes it 需人工確認, and an activity row says so (once per report)."""
        limit = self.settings.max_cost_usd_per_report
        if (not self.capped(r) or row.basis != BASIS_REPORT_PDF
                or row.cost_usd + row.pdf_read_usd <= limit):
            return False
        if REPORT_CAP_NO_REWRITE_NOTE not in row.problems:
            row.problems = row.problems + [REPORT_CAP_NO_REWRITE_NOTE]
            log_activity(STEP_RESULT, run_id=self.run_id, keyword_id=r.keyword_id, source=r.source_domain,
                         result_count=1, kept_count=0,
                         reason=(f"report_id={r.id} | basis={row.basis} | 已花 US${row.cost_usd:.4f}，再讀一次預估 "
                                 f"US${row.pdf_read_usd:.4f}，單份上限 US${limit:g}"),
                         error=REPORT_CAP_NO_REWRITE_NOTE, engine=self.engine)
            self.echo(f"  [不重寫] #{r.id} {REPORT_CAP_NO_REWRITE_NOTE}")
        return True

    def fix_reasons(self, row: SummaryRow, prompt: str, r: Report) -> None:
        """v3: banned phrase in a reader reason -> rewrite only those reasons once; still there -> flag."""
        settings = self.settings
        hits = banned_hits(row.output, self.banned)
        if not hits:
            return
        if self.rewrite_too_costly(row, r):
            row.reason_flag = f"{REPORT_CAP_NO_REWRITE_NOTE}；{format_hits(hits)}"
            return
        row.reasons_rewritten = True
        self.echo(f"  [重寫理由] #{r.id} 命中禁用句：{format_hits(hits)}")
        current = "\n".join(f"- {x.reader}（{x.score} 分）：{x.reason}" for x in row.output.readers
                            if x.reader in hits)
        ask = prompt + "\n\n" + load_prompt(f"{self.version}_reasons", readers=current,
                                            hits=format_hits(hits), banned="、".join(self.banned))
        try:
            result = call_sonnet(ask, step=STEP_CALL, system=self.system, max_tokens=settings.max_output_tokens,
                                 effort=settings.effort, json_schema=REASON_REWRITE_SCHEMA, cache_system=True,
                                 run_id=self.run_id, keyword_id=r.keyword_id, client=self.client, engine=self.engine)
            row.add(result)
            if result.truncated:
                raise OutputError("AI 回答被截斷（max_output_tokens 太小）")
            fixes = parse_output(result.text, ReasonRewrite)
            row.output = apply_reason_fixes(row.output, fixes, set(hits))
        except (LLMError, OutputError) as exc:
            row.reason_flag = f"理由重寫失敗：{exc}；{format_hits(hits)}"
            return
        left = banned_hits(row.output, self.banned)
        if left:
            row.reason_flag = f"重寫後仍有禁用句：{format_hits(left)}"

    def settle_pdf(self, r: Report, summary: SummarizeSummary, meanwhile: str) -> tuple[Report, bool]:
        """Make sure that a downloaded PDF is the report before it is read (identity.py). Returns the report as it is
        afterwards, and whether its PDF (if it still has one) may be used now. False: there was no answer, nothing is
        decided; `meanwhile` says in the activity row what happens instead. Each report is asked about once in a run.
        Raises MonthlyBudgetExceeded."""
        if report_pdf_text(r) is None or identity.is_settled(r):
            return r, True
        if r.id in summary.unsettled:
            return r, False

        def note(answer: str, text: str, cost: float, error: str | None = None) -> None:
            summary.checks[answer] += 1
            summary.check_cost_usd += cost
            log_activity(identity.STEP_RESULT, run_id=self.run_id, keyword_id=r.keyword_id, source=r.source_domain,
                         result_count=1, kept_count=int(answer == identity.SAME),
                         reason=f"report_id={r.id} | {answer} | {text}", error=error, engine=self.engine)
            self.echo(f"  [比對 PDF] #{r.id} {answer}：{error or text}")

        try:
            result, answer = identity.ask(r, self.settings, engine=self.engine, client=self.client, run_id=self.run_id)
        except MonthlyBudgetExceeded:
            raise
        except (LLMError, identity.UnusableAnswer) as exc:
            note(identity.NO_ANSWER, f"無法確認 PDF 是不是這份報告；{meanwhile}，下次再確認",
                 getattr(exc, "cost_usd", 0.0), error=str(exc))
            summary.unsettled.add(r.id)
            if isinstance(exc, LLMUnavailable):
                summary.outages_in_a_row += 1
            else:                           # it would hold a place in front of the others for ever
                _update_report(self.engine, r, full_text_tries=(r.full_text_tries or 0) + 1)
            return r, False
        summary.outages_in_a_row = 0
        if answer.verdict == identity.SAME:
            # tries so far were answers that could not be used: an unchecked PDF is never read
            current = _update_report(self.engine, r, pdf_checked_sha256=r.pdf_sha256, full_text_tries=None)
            note(answer.verdict, answer.reason, result.cost_usd)
            if not current:                     # the client uploaded a PDF while the question was asked
                return _load_report(self.engine, r.id), False
            r.pdf_checked_sha256, r.full_text_tries = r.pdf_sha256, None
            return r, True
        error = reject_pdf(self.engine, r.id, r.pdf_sha256, answer.reason, run_id=self.run_id)
        note(answer.verdict, "PDF 不是這份報告，已移除" if error else "PDF 已經換成另一份，下次再確認", result.cost_usd,
             error=error)
        r = _load_report(self.engine, r.id)
        if error and r.summary and r.summary_basis == BASIS_REPORT_PDF:
            # written from an earlier PDF that this one had replaced: both are gone, so it is written from the page
            reset_summary([r.id], engine=self.engine, run_id=self.run_id)
            r = _load_report(self.engine, r.id)
        return r, error is not None

    def pdf_input(self, r: Report, row: SummaryRow) -> tuple[str, str] | None:
        """(basis, content) from the saved PDF, None when there is none. Raises ReportTooCostly (nothing was sent)
        when reading it is estimated to cost more than one report may."""
        text = report_pdf_text(r)
        if text is None:
            return None
        sent = text[:self.settings.max_report_chars]
        estimate, limit = estimate_text_cost_usd(sent, self.settings), self.settings.max_cost_usd_per_report
        if self.capped(r) and estimate > limit:
            raise ReportTooCostly(pdf_not_read_note(estimate, limit))
        row.used_chars, row.pdf_read_usd, row.pdf_sha256 = len(sent), estimate, r.pdf_sha256
        return BASIS_REPORT_PDF, sent

    def _ask(self, prompt: str, r: Report, row: SummaryRow, source: str) -> None:
        result = _call(prompt, self.system, self.settings, r, self.run_id, self.client, self.engine)
        row.add(result)
        if result.truncated:
            raise OutputError("AI 回答被截斷（max_output_tokens 太小）")
        row.output, row.problems = self.review(parse_output(result.text, self.model), source)

    def write(self, r: Report, row: SummaryRow, prepared: tuple[str, str]) -> None:
        """Fill `row` with a complete, checked summary. Raises MonthlyBudgetExceeded, LLMError or OutputError when
        there is no usable answer."""
        row.basis, content = prepared
        source = f"{r.title or ''}\n{content}"     # what the model saw = what numbers are checked against
        prompt = build_user_prompt(r, row.basis, content, self.version, self.settings.max_input_chars)
        self._ask(prompt, r, row, source)

        if row.problems and not self.rewrite_too_costly(row, r):   # one rewrite with the problems listed
            self.echo(f"  [重寫] #{r.id} 數字檢查沒過：{'；'.join(row.problems)}")
            retry = prompt + "\n\n" + load_prompt(f"{self.version}_retry",
                                                  problems="\n".join(f"- {p}" for p in row.problems))
            try:
                self._ask(retry, r, row, source)
            except MonthlyBudgetExceeded:   # the first call used up the monthly cap: keep its answer
                row.problems = row.problems + [MONTHLY_NO_REWRITE_NOTE]
            except OutputError as exc:   # keep the first answer, flag it for a person
                row.problems = row.problems + [f"重寫失敗：{exc}"]
        if self.is_v3:
            self.fix_reasons(row, prompt, r)

        row.check = CHECK_NEEDS_REVIEW if row.problems else CHECK_OK
        competitor = competitor_for(summary_subject_texts(r.title, row.output.summary),
                                    competitor_aliases(self.config, self.settings.extra_competitors))
        row.category = sharepoint_category(main_topic_id(r), self.config, self.settings, competitor)
        row.final_summary = with_snippet_label(row.output.summary, row.basis)

    def save(self, r: Report, row: SummaryRow) -> None:
        """Store the summary (one transaction) and its activity row. Raises SummarySuperseded."""
        _save(self.engine, row, self.version, self.from_upload)
        cat = row.category
        log_activity(STEP_RESULT, run_id=self.run_id, keyword_id=r.keyword_id, source=r.source_domain,
                     result_count=1, kept_count=1,
                     reason=(f"{CHECK_LABEL[row.check]} | basis={row.basis} | attempts={row.attempts} | "
                             f"{cat.library} / {cat.subfolder or '-'}{' (' + cat.note + ')' if cat.note else ''} | "
                             f"readers={','.join(x.reader + (f':{x.score}' if hasattr(x, 'score') else '') for x in row.output.readers)} | "
                             + (f"primary={row.output.primary_reader} | " if self.is_v3 else "")
                             + f"{len(row.output.summary)} chars | report_id={r.id}"
                             + (" | replaces an earlier summary" if r.summary else "")
                             + (" | reasons_rewritten" if row.reasons_rewritten else "")
                             + (f" | reason_flag: {row.reason_flag}" if row.reason_flag else "")
                             + (f" | problems: {'；'.join(row.problems)}" if row.problems else "")),
                     reason_code="activity.summarize_result",
                     reason_params={"report_id": r.id, "check": row.check, "basis": row.basis,
                                    "attempts": row.attempts, "library": cat.library,
                                    "subfolder": cat.subfolder or "", "chars": len(row.output.summary),
                                    "problems": len(row.problems)},
                     engine=self.engine)
        self.echo(f"  [{CHECK_LABEL[row.check]}] #{r.id} {cat.subfolder or '-'} {row.final_summary[:40]}…")

    def from_pdf(self, r: Report, row: SummaryRow, accept_needs_review: bool) -> None:
        """Write a summary from the saved PDF and put it in the place of the one that is there. Until the new one is
        complete nothing is changed; every way to fail raises."""
        prepared = self.pdf_input(r, row)
        if prepared is None:
            raise OutputError("這篇報告沒有已保存的 PDF 全文")
        if not identity.is_settled(r):
            raise PdfNotChecked("還沒有確認下載的 PDF 是不是這份報告")
        self.write(r, row, prepared)
        if (row.check == CHECK_NEEDS_REVIEW and not accept_needs_review
                and r.summary and r.summary_check != CHECK_NEEDS_REVIEW):
            raise SummaryNotReplaced("新的摘要沒有通過檢查：" + "；".join(row.problems))
        self.save(r, row)


def write_summary_from_pdf(report_id: int, *, config: KeywordConfig | None = None,
                           settings: SummarizeSettings | None = None, engine=None, client=None,
                           run_id: str | None = None, echo=None, per_report_cap: bool = True,
                           accept_needs_review: bool = False, from_upload: bool = False) -> SummaryRow:
    """Write the summary of ONE report from its saved PDF (reports.report_text) and replace the one it has, if any.
    Relevance, duplicates and earlier refusals are not asked: that is the caller's choice. A downloaded PDF must have
    been found to be the report (identity.is_settled); for one the client uploaded there is no question.

    Replace only on success: the old summary, its key points, numbers, readers, flags and English version stay as
    they are until the new summary is complete; then everything is replaced in one transaction. What the client chose
    by hand (report_curation) is never touched.

    per_report_cap=False: max_cost_usd_per_report does not hold (the monthly cap always does).
    accept_needs_review=True: an answer that still fails the checks after its rewrite is saved as 需人工確認 like any
    other summary; otherwise it does not replace a summary that passed them.
    from_upload=True: the caller is the process of the PDF the client uploaded (process_report_pdf.py). Anyone else
    leaves a report alone while that process works on it.

    Returns the row that was saved (check, cost_usd, problems). Raises, with nothing changed in the report:
    MonthlyBudgetExceeded; PdfNotChecked and ReportTooCostly (nothing was sent); SummaryNotReplaced (the new one
    failed its checks); SummarySuperseded (the client uploaded another PDF meanwhile); another OutputError (no such
    report, no PDF text, unusable answer) or LLMError. The caller
    records the failure."""
    engine = init_db(engine or get_engine())
    writer = _SummaryWriter(config or load_keyword_config(), settings or load_summarize_settings(), engine, client,
                            run_id or new_run_id(), echo or (lambda *_: None), per_report_cap, from_upload)
    r = _load_report(engine, report_id)
    if r is None:
        raise OutputError("找不到這篇報告")
    row = SummaryRow(report_id=r.id, title=r.title or "")
    writer.from_pdf(r, row, accept_needs_review)
    return row


def _load_report(engine, report_id: int) -> Report | None:
    with Session(engine, expire_on_commit=False) as session:
        return session.get(Report, report_id)


def select_for_full_text(session: Session, settings: SummarizeSettings) -> list[int]:
    """Reports whose summary was not written from the PDF that is saved for them (it arrived later, or another one
    took its place), and that are worth writing again: relevant, not excluded, no near duplicate, the PDF was not
    refused for its cost, and not tried max_full_text_tries times in vain. In the order of curation.in_order_of_use():
    adopted and not sent yet, adopted, the rest; in each of these the least often tried first, then the newest. A PDF
    the client uploaded is one of them when its own process failed, not while that process is at work."""
    group, *newest = in_order_of_use()
    return list(session.scalars(
        select(Report.id)
        .outerjoin(ReportCuration, ReportCuration.report_id == Report.id)
        .outerjoin(NewsletterUse, NewsletterUse.report_id == Report.id)
        .where(Report.status == STATUS_SUMMARIZED, Report.summary.is_not(None),
               Report.relevance_level.in_(settings.relevance_levels), Report.duplicate_of.is_(None),
               _no_upload_in_progress(),
               Report.pdf_sha256.is_not(None), func.trim(func.coalesce(Report.report_text, "")) != "",
               or_(func.coalesce(Report.summary_basis, "") != BASIS_REPORT_PDF,
                   and_(Report.summary_pdf_sha256.is_not(None), Report.summary_pdf_sha256 != Report.pdf_sha256)),
               func.coalesce(Report.report_error, "").not_like(f"%{PDF_NOT_READ}%"),
               func.coalesce(Report.full_text_tries, 0) < settings.max_full_text_tries)
        .order_by(group, func.coalesce(Report.full_text_tries, 0), *newest)))


MAX_OUTAGES_IN_A_ROW = 3            # then the service is down: no use in asking about the others in this run


def select_unchecked_pdfs(session: Session) -> list[int]:
    """Every report with a downloaded PDF nobody has asked about (identity.py), whatever else holds for it: its page
    offers that file as the report. First those that wait for their summary, then the least often tried, then in the
    order of curation.in_order_of_use()."""
    return list(session.scalars(
        select(Report.id)
        .outerjoin(ReportCuration, ReportCuration.report_id == Report.id)
        .outerjoin(NewsletterUse, NewsletterUse.report_id == Report.id)
        .where(Report.pdf_source == identity.PDF_SOURCE_DOWNLOAD, Report.pdf_sha256.is_not(None),
               func.coalesce(Report.pdf_checked_sha256, "") != Report.pdf_sha256,
               func.trim(func.coalesce(Report.report_text, "")) != "")
        .order_by(Report.summary.is_not(None), func.coalesce(Report.full_text_tries, 0), *in_order_of_use())))


def _settle_all(writer: _SummaryWriter, summary: SummarizeSummary, limit: int | None) -> None:
    """Ask about the PDFs that were not checked yet, before any summary is written and apart from the rewrites, inside
    the cost caps of the run. Raises MonthlyBudgetExceeded."""
    settings = writer.settings
    with Session(writer.engine) as session:
        unchecked = select_unchecked_pdfs(session)
    most = settings.max_identity_checks_per_run
    for report_id in unchecked[:min(most, limit) if limit else most]:
        if summary.cost_usd >= settings.max_cost_usd_per_run or summary.outages_in_a_row >= MAX_OUTAGES_IN_A_ROW:
            break
        r = _load_report(writer.engine, report_id)
        writer.settle_pdf(r, summary, "保留原本的摘要" if r.summary else "先用網頁內容摘要")


def _upgrade_to_full_text(writer: _SummaryWriter, summary: SummarizeSummary, limit: int | None) -> None:
    """After the reports without a summary: write some summaries again from a PDF that arrived after them, inside the
    cost caps of the run. Reaching the cap of the run here is no error: the rest is simply left for the next run."""
    settings, engine = writer.settings, writer.engine
    with Session(engine) as session:
        waiting = select_for_full_text(session, settings)
    left = settings.max_full_text_upgrades_per_run
    if limit:
        left = min(left, limit - len(summary.rows))
    for report_id in waiting:
        if left <= 0 or summary.cost_usd >= settings.max_cost_usd_per_run:
            break
        r = _load_report(engine, report_id)
        if not identity.is_settled(r):      # no answer yet, or beyond the number of questions: its turn comes later
            continue
        row = SummaryRow(report_id=r.id, title=r.title or "")
        summary.rows.append(row)
        try:
            writer.from_pdf(r, row, accept_needs_review=r.pdf_source == PDF_SOURCE_UPLOAD)    # as its own process does
            summary.upgraded.append(r.id)
        except SummarySuperseded as exc:
            _leave_to_the_upload(writer, r, row, exc)
        except MonthlyBudgetExceeded as exc:
            summary.rows.pop()
            _stop_for_month(writer, summary, exc, len(waiting) - len(summary.upgraded))
            break
        except ReportTooCostly as exc:      # costs nothing: the next one takes its turn
            summary.rows.pop()
            _update_report(engine, r, report_error=str(exc))
            log_activity(STEP_RESULT, run_id=writer.run_id, keyword_id=r.keyword_id, source=r.source_domain,
                         result_count=1, kept_count=0, reason=f"report_id={r.id} | 已存的 PDF 沒有送給 AI，保留原本的摘要",
                         error=str(exc), engine=engine)
            writer.echo(f"  [不讀全文] #{r.id} {exc}")
            continue
        except (LLMError, OutputError) as exc:
            row.error, row.check = f"改用 PDF 全文重寫失敗，保留原本的摘要：{exc}", None
            # an outage, or the month that ran out half-way, is not the report's fault
            if not isinstance(exc, LLMUnavailable) and MONTHLY_NO_REWRITE_NOTE not in row.problems:
                _update_report(engine, r, full_text_tries=(r.full_text_tries or 0) + 1)
            log_activity(STEP_RESULT, run_id=writer.run_id, keyword_id=r.keyword_id, source=r.source_domain,
                         result_count=1, kept_count=0, reason=f"report_id={r.id} | basis={BASIS_REPORT_PDF}",
                         reason_code="activity.summarize_error",
                         reason_params={"report_id": r.id, "basis": BASIS_REPORT_PDF}, error=row.error, engine=engine)
            writer.echo(f"  [錯誤] #{r.id} {row.error}")
        left -= 1


def _update_report(engine, report: Report, **fields) -> bool:
    """Write what was found out about the saved PDF of `report` (as it was loaded), unless another PDF has taken its
    place since: it would be said of the wrong one. Returns whether it was written."""
    with Session(engine) as session, session.begin():
        lock_for_writing(session)
        r = session.get(Report, report.id)
        if r.pdf_sha256 != report.pdf_sha256 or upload_in_progress(r):
            return False
        for name, value in fields.items():
            setattr(r, name, value)
        return True


def _leave_to_the_upload(writer: _SummaryWriter, r: Report, row: SummaryRow, exc: SummarySuperseded) -> None:
    """The summary was paid for and is not used: said in the log, not an error of the report."""
    row.check, row.superseded = None, str(exc)
    log_activity(STEP_RESULT, run_id=writer.run_id, keyword_id=r.keyword_id, source=r.source_domain,
                 result_count=1, kept_count=0, reason=f"report_id={r.id} | {exc}", engine=writer.engine)
    writer.echo(f"  [不儲存] #{r.id} {exc}")


def _stop_for_month(writer: _SummaryWriter, summary: SummarizeSummary, exc: MonthlyBudgetExceeded,
                    remaining: int) -> None:
    """Not a problem with one report: stop here, once, and leave the rest waiting (no summary_error)."""
    summary.stopped_for_budget = summary.monthly_budget_stop = True
    log_activity(STEP_RUN, run_id=writer.run_id,
                 reason=f"已花 US${summary.cost_usd:.4f}；{exc}；尚有 {remaining} 篇未摘要",
                 reason_code="activity.summarize_monthly_stop",
                 reason_params={"spent": round(summary.cost_usd, 4), "remaining": remaining},
                 error=str(exc), engine=writer.engine)
    writer.echo(f"  {exc}。尚有 {remaining} 篇未摘要。")


def summarize_reports(config: KeywordConfig | None = None, settings: SummarizeSettings | None = None, *,
                      ids: list[int] | None = None, limit: int | None = None, engine=None, client=None,
                      run_id: str | None = None, echo=None) -> SummarizeSummary:
    """Summarize the relevant reports that have no summary yet. Without `ids` (everything that waits) also write some
    summaries again whose PDF arrived after them (_upgrade_to_full_text)."""
    engine = init_db(engine or get_engine())
    settings = settings or load_summarize_settings()
    echo = echo or (lambda *_: None)
    summary = SummarizeSummary(run_id=run_id or new_run_id())
    version = settings.prompt_version
    writer = _SummaryWriter(config or load_keyword_config(), settings, engine, client, summary.run_id, echo)

    if ids is None:
        try:
            _settle_all(writer, summary, limit)
        except MonthlyBudgetExceeded as exc:
            with Session(engine) as session:
                left = len(select_for_summary(session, settings.relevance_levels, ids, limit))
            _stop_for_month(writer, summary, exc, left)
    reports: list[Report] = []
    if not summary.monthly_budget_stop:
        with Session(engine, expire_on_commit=False) as session:
            reports = select_for_summary(session, settings.relevance_levels, ids, limit)

    for r in reports:
        if summary.cost_usd >= settings.max_cost_usd_per_run:
            summary.stopped_for_budget = True
            remaining = len(reports) - len(summary.rows)
            log_activity(STEP_RUN, run_id=summary.run_id,
                         reason=f"已花 US${summary.cost_usd:.4f}，達到單次上限 "
                                f"US${settings.max_cost_usd_per_run:g}；尚有 {remaining} 篇未摘要",
                         reason_code="activity.summarize_cost_limit",
                         reason_params={"spent": round(summary.cost_usd, 4),
                                        "limit": settings.max_cost_usd_per_run, "remaining": remaining},
                         error="cost limit reached; waiting for a person to decide", engine=engine)
            echo(f"  已達單次花費上限 US${settings.max_cost_usd_per_run:g}，停止。尚有 {remaining} 篇未摘要。")
            break

        row = SummaryRow(report_id=r.id, title=r.title or "")
        summary.rows.append(row)
        try:
            try:
                r, may_read = writer.settle_pdf(r, summary, "先用網頁內容摘要")
                if upload_in_progress(r) or r.pdf_source == PDF_SOURCE_UPLOAD and r.summary is not None:
                    summary.rows.pop()      # the client uploaded a PDF while the question was asked: its summary counts
                    continue
                prepared = writer.pdf_input(r, row) if may_read else None
            except ReportTooCostly as exc:          # too expensive: the page is summarized instead
                prepared, row.pdf_note = None, str(exc)
                echo(f"  [不讀全文] #{r.id} {row.pdf_note}")
            prepared = prepared or report_input(r, settings.max_input_chars)
            if prepared is None:
                raise OutputError("沒有全文也沒有搜尋摘要，無法摘要")
            writer.write(r, row, prepared)
        except MonthlyBudgetExceeded as exc:
            summary.rows.pop()
            _stop_for_month(writer, summary, exc, len(reports) - len(summary.rows))
            break
        except (LLMError, OutputError) as exc:
            row.error = str(exc)
            _save_error(engine, r.id, row.error)
            log_activity(STEP_RESULT, run_id=summary.run_id, keyword_id=r.keyword_id,
                         source=r.source_domain, result_count=1, kept_count=0,
                         reason=f"report_id={r.id} | basis={row.basis}", reason_code="activity.summarize_error",
                         reason_params={"report_id": r.id, "basis": row.basis}, error=row.error, engine=engine)
            echo(f"  [錯誤] #{r.id} {row.error}")
            continue

        try:
            writer.save(r, row)
        except SummarySuperseded as exc:
            _leave_to_the_upload(writer, r, row, exc)
            continue
        if row.pdf_note:       # shown on the dashboard: the saved PDF was not read, the summary is from the page
            log_activity(STEP_RESULT, run_id=summary.run_id, keyword_id=r.keyword_id, source=r.source_domain,
                         result_count=1, kept_count=0,
                         reason=f"report_id={r.id} | basis={row.basis} | 已存的 PDF 沒有送給 AI，改用網頁內容摘要",
                         error=row.pdf_note, engine=engine)

    if ids is None:
        if not summary.stopped_for_budget:
            _upgrade_to_full_text(writer, summary, limit)
        with Session(engine) as session:
            summary.full_text_waiting = len(select_for_full_text(session, settings))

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
                 reason_code="activity.summarize_run",
                 reason_params={"ok": c[CHECK_OK], "needs_review": c[CHECK_NEEDS_REVIEW], "error": c["error"],
                                "snippet_only": sum(1 for r in summary.rows if r.basis == BASIS_SNIPPET_ONLY),
                                "cache_saved": round(summary.cache_savings_usd, 6), "prompt": version},
                 engine=engine)
    return summary


def clear_summary(r: Report) -> None:
    """Take the summary of a report away, so the next summary run writes it again. The saved PDF and its text stay;
    only "how much of it was read" goes."""
    r.status = "new"
    r.summary = r.key_points = r.cited_numbers = r.key_numbers = r.readers = None
    r.primary_reader = r.reader_reason_flag = None
    r.category = r.subcategory = r.category_note = None
    if not r.internal_only:
        r.library = None
    r.summary_basis = r.summary_check = r.summary_check_note = None
    r.report_text_used_chars = r.summary_pdf_sha256 = r.full_text_tries = None
    r.summary_prompt_version = r.summarized_at = r.summary_error = None
    clear_english(r)


def reset_summary(ids: list[int], *, engine=None, run_id: str | None = None) -> int:
    """Clear earlier summaries for these reports so they are summarized again. A report whose uploaded PDF is being read
    keeps its summary: it gets a new one anyway, and the old one is needed if that fails."""
    engine = init_db(engine or get_engine())
    cleared, notes = 0, []
    with Session(engine) as session, session.begin():
        lock_for_writing(session)
        for r in session.scalars(select(Report).where(Report.id.in_(ids))):
            if r.status not in ("new", STATUS_SUMMARIZED):
                continue
            if upload_in_progress(r):
                notes.append((r.keyword_id, r.source_domain, f"report_id={r.id} | 上傳的 PDF 正在處理，沒有清除摘要"))
                continue
            clear_summary(r)
            cleared += 1
            notes.append((r.keyword_id, r.source_domain, f"report_id={r.id}"))
    for keyword_id, source, reason in notes:        # after the transaction: it held the write lock
        log_activity(STEP_RESET, run_id=run_id, keyword_id=keyword_id, source=source, result_count=1, reason=reason,
                     engine=engine)
    return cleared


# ---------- command line ----------

def print_summaries(s: SummarizeSummary) -> None:
    basis_label = {BASIS_FULL_TEXT: "全文", BASIS_SNIPPET_ONLY: "只有摘要", BASIS_REPORT_PDF: "完整報告 PDF", None: "-"}
    for row in s.rows:
        print(f"\n#{row.report_id}  {row.title[:80]}")
        if row.pdf_note:
            print(f"  注意：{row.pdf_note}")
        print(f"  依據：{basis_label[row.basis]}　呼叫 {row.attempts} 次　tokens：輸入 {row.input_tokens}"
              f"（快取讀 {row.cache_read_tokens}）、輸出 {row.output_tokens}　花費：US${row.cost_usd:.4f}")
        if row.error:
            print(f"  錯誤：{row.error}")
            continue
        if row.superseded:
            print(f"  沒有儲存：{row.superseded}")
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
            score = getattr(x, "score", None)
            shown = "" if score is None else f"（{score} 分{'' if score >= LIST_MIN_SCORE else '，不列出'}）"
            print(f"    - {x.reader}{shown}：{x.reason}")
        if getattr(out, "primary_reader", None):
            print(f"  主要讀者：{out.primary_reader}")
        if row.reasons_rewritten:
            print(f"  讀者理由命中禁用句，已重寫一次" + (f"；{row.reason_flag}" if row.reason_flag else "，重寫後通過"))
    c = s.counts
    print(f"\nrun_id：{s.run_id}")
    print(f"本次：{len(s.rows)} 篇｜通過 {c[CHECK_OK]}、需人工確認 {c[CHECK_NEEDS_REVIEW]}、錯誤 {c['error']}")
    print(f"本次花費：US${s.cost_usd:.4f}｜快取節省：US${s.cache_savings_usd:.4f}")
    if s.upgraded or s.full_text_waiting:
        print(f"依後來存到的 PDF 全文重寫：{len(s.upgraded)} 篇"
              + "".join(f" #{rid}" for rid in s.upgraded) + f"；還有 {s.full_text_waiting} 篇等下次")
    if s.checks:
        print("確認下載的 PDF 是不是這份報告："
              + "、".join(f"{label} {s.checks[key]}" for key, label in CHECK_ANSWER_LABELS.items())
              + f"；花費 US${s.check_cost_usd:.4f}")
    if s.monthly_budget_stop:
        print("已達本月 AI 花費上限，停止。到設定頁調整上限或等下個月。")
    elif s.stopped_for_budget:
        print("已達單次花費上限，停止。要繼續請確認後再執行。")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Sonnet 摘要與分類（會花錢）")
    parser.add_argument("--ids", help="只處理這些報告 id，用逗號分隔，例如 4,18,85")
    parser.add_argument("--limit", type=int, help="最多處理幾篇")
    parser.add_argument("--redo", action="store_true", help="清掉 --ids 這些報告之前的摘要再重做")
    parser.add_argument("--prompt-version", help="這次改用的 prompt 版本，例如 summarize_v2（不改 config）")
    args = parser.parse_args(argv)
    if args.redo and not args.ids:
        parser.error("--redo 必須搭配 --ids")
    ids = [int(x) for x in args.ids.split(",") if x.strip()] if args.ids else None
    run_id = new_run_id()
    if args.redo:
        print(f"清除 {reset_summary(ids, run_id=run_id)} 篇之前的摘要，重新摘要")
    settings = load_summarize_settings()
    if args.prompt_version:
        output_spec(args.prompt_version)          # unknown versions stop here
        settings = dataclasses.replace(settings, prompt_version=args.prompt_version)
    s = summarize_reports(settings=settings, ids=ids, limit=args.limit, run_id=run_id, echo=print)
    print_summaries(s)
    return 1 if s.counts["error"] or s.stopped_for_budget else 0


if __name__ == "__main__":
    raise SystemExit(main())
