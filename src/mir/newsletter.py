"""Newsletter suggestions for four readers (s22). The system never sends mail; it only writes content.

Task B1 (no AI): which adopted reports go to which reader, the Markdown layout, the state of a saved
newsletter. Task B2 (AI): generate() has Sonnet write only the highlights and, per report, 為什麼要看 and a
short summary; save_edit() stores the client's changes. Plan: docs/planning/s22_newsletter_plan.md.

Rules (plain code, not the AI):
- Only reports the client adopted (curation.adopted_report_ids), that pass quality.newsletter_eligible()
  and whose summary check is not needs_review.
- A reader gets a report when that reader scored it 3 or 2 (no score = old format = 2).
- Order: the reader's primary reader report, other 3s, then 2s; newer first, then lower id.
  At most max_reports_per_reader per reader; the rest are listed as not included.
- Titles, publisher, dates, links and labels come from the database, never from the AI.
- Numbers the AI writes must be in that report's key_numbers (summarize.unsupported_numbers). One rewrite with
  the problems listed; still wrong -> saved with check "needs_review" and the problems in check_note.
- One newsletter is written at a time in this process. The cost limit (last 24 hours, step newsletter) is
  checked before the first call and again before a rewrite. Every request ends with one newsletter_result row.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from urllib.parse import quote, urlsplit

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from mir.api.timefmt import iso_utc
from mir.curation import SOURCE_WEB_INTRO, SUMMARY_SOURCE_LABELS, adopted_report_ids, summary_source
from mir.budget import BUDGET_CODE, DAILY_CODE, budget_status, exceeded_message, exceeded_params
from mir.coded import CodedError
from mir.db import (BASIS_SNIPPET_ONLY, CHECK_NEEDS_REVIEW, CHECK_OK, STATUS_ERROR, STATUS_OK, STATUS_SUMMARIZED,
                    ActivityLog, NewsletterDraft, NewsletterUse, Report, ReportCuration, log_activity, redact)
from mir.llm import LLMError, LLMResult, MonthlyBudgetExceeded, call_sonnet, has_api_key
from mir.prompts import load_prompt, neutralize_tags
from mir.quality import NEWSLETTER_LEVELS, newsletter_eligible
from mir.settings import NEWSLETTER_SETTINGS_PATH, NewsletterSettings  # noqa: F401  (path re-exported for tests)
from mir.summarize import OutputError, listed_readers, parse_output, unsupported_numbers
from mir.text_codes import newsletter_note_code
from mir.warning_list import WarningList

STEP_CALL = "newsletter"             # one row per AI call (written by llm.py)
STEP_RESULT = "newsletter_result"    # one row per generate request, refusals too
STEP_EDIT = "newsletter_edit"        # one row per saved edit
STEP_RETURN = "newsletter_return"    # one row per 加回 (a used report counted as unused again)

READER_KEYS = {"sales": "業務", "rd": "研發", "pm": "PM", "ceo": "主管"}
READER_TITLES = {"業務": "業務", "研發": "研發（R&D）", "PM": "產品經理（PM）", "主管": "高階主管"}
KEY_OF_READER = {name: key for key, name in READER_KEYS.items()}
SNIPPET_LABEL = "僅依搜尋摘要"
INTERNAL_LABEL = "內部購買，僅限內部使用"
WEB_INTRO_LABEL = SUMMARY_SOURCE_LABELS[SOURCE_WEB_INTRO]     # 僅網頁介紹: a Full Report not read in full
UPLOAD_NO_LINK = "內部購買（無公開連結）"
EMPTY_NOTE = "本期沒有適合這類讀者的採用報告。"
NOT_MARKED = "未標示"
NO_LINK_NOTE = "原文連結：網址不是 http/https，未附連結"

# reasons a report is left out (fixed strings; the web page shows them as they are)
NOT_SUMMARIZED = "還沒有摘要"
LOW_RELEVANCE = "相關度不是高或中"
INSUFFICIENT = "內容不足"
NEEDS_REVIEW = "摘要需人工確認"
NO_READER = "沒有讀者給 2 分以上"
USED_CODE = "newsletter.excluded.used"      # used in an earlier issue (reason text: used_reason)


def duplicate_reason(kept_id: int) -> str:
    return f"近似重複（和 #{kept_id} 重複）"


def over_cap_reason(cap: int) -> str:
    return f"超過每份 {cap} 篇上限"


@dataclass(frozen=True)
class Excluded:
    report_id: int
    title: str
    reason: str
    reader: str | None        # only the over-the-cap reason names a reader
    code: str = ""            # i18n: the reason as a code (newsletter.excluded.*) ...
    params: dict = field(default_factory=dict)      # ... and its display values (kept_id, cap)


@dataclass(frozen=True)
class Plan:
    by_reader: dict[str, list[int]]               # reader name -> report ids in newsletter order
    scores: dict[tuple[str, int], int]            # (reader name, report id) -> 3 or 2
    excluded: list[Excluded]


# ---------- planning ----------

def _reader_scores(report: Report) -> dict[str, int]:
    """reader name -> 3 or 2 for the readers this report is listed for. A missing score counts as 2."""
    try:
        rows = json.loads(report.readers) if report.readers else []
    except ValueError:
        return {}
    if not isinstance(rows, list):
        return {}
    rows = [x for x in rows if isinstance(x, dict)]
    scores: dict[str, int] = {}
    for row in listed_readers(rows):
        name = row.get("reader")
        if name in READER_TITLES:
            scores[name] = 3 if row.get("score") == 3 else 2
    return scores


def _left_out(report: Report) -> tuple[str, str, dict] | None:
    """(reason, code, params) of why an adopted report cannot be in any newsletter; None if it can.
    The codes (i18n) are newsletter.excluded.*; the reason text is what the page showed before codes.

    Relevance is named first when the level is known (a report judged 低 or 無關 was never summarized,
    so 「還沒有摘要」 would be the wrong reason); a missing level counts as not summarized yet."""
    if report.relevance_level is not None and report.relevance_level not in NEWSLETTER_LEVELS:
        return LOW_RELEVANCE, "newsletter.excluded.low_relevance", {}
    if report.status != STATUS_SUMMARIZED:
        return NOT_SUMMARIZED, "newsletter.excluded.not_summarized", {}
    if report.relevance_level not in NEWSLETTER_LEVELS:
        return LOW_RELEVANCE, "newsletter.excluded.low_relevance", {}
    if report.duplicate_of is not None:
        return duplicate_reason(report.duplicate_of), "newsletter.excluded.duplicate", {"kept_id": report.duplicate_of}
    if report.content_insufficient:
        return INSUFFICIENT, "newsletter.excluded.insufficient", {}
    # Unreachable while the checks above cover quality.newsletter_eligible(). It must stay in step with
    # that function: if eligibility gains a new condition, add its own reason above, never rely on this.
    if not newsletter_eligible(report):
        return NOT_SUMMARIZED, "newsletter.excluded.not_summarized", {}
    if report.summary_check == CHECK_NEEDS_REVIEW:
        return NEEDS_REVIEW, "newsletter.excluded.needs_review", {}
    if not _reader_scores(report):
        return NO_READER, "newsletter.excluded.no_reader", {}
    return None


def _left_out_reason(report: Report) -> str | None:
    """Why an adopted report cannot be in any newsletter (the text only); None if it can."""
    left = _left_out(report)
    return None if left is None else left[0]


def _rank(report: Report, reader: str, score: int) -> tuple:
    lead = 0 if score == 3 and report.primary_reader == reader else (1 if score == 3 else 2)
    dated = report.published_at
    return (lead, dated is None, -dated.toordinal() if dated else 0, report.id)


def _title(report: Report) -> str:
    return report.title or report.url


def week_start_of(day: date) -> date:
    """The Monday of the week `day` is in (an issue is one Taiwan week, Monday 00:00 on)."""
    return day - timedelta(days=day.weekday())


def used_reason(used_on: date) -> str:
    return f"已用於 {used_on:%m/%d} 電子報"


def _used_before_this_week(session: Session, ids: list[int], monday: date) -> dict[int, date]:
    """report id -> used_on, for the reports used in an earlier week and not added back since (這期不放)."""
    if not ids:
        return {}
    rows = session.execute(select(NewsletterUse.report_id, NewsletterUse.used_on)
                           .where(NewsletterUse.report_id.in_(ids), NewsletterUse.returned_at.is_(None),
                                  NewsletterUse.week_start < monday))
    return {rid: used_on for rid, used_on in rows}


def mark_used(session: Session, ids: list[int], moment: datetime) -> None:
    """These reports went into a newsletter that was just saved: used on today's (Taiwan) date, not returned.
    Part of the save transaction of generate (_save); editing a saved newsletter never calls this."""
    used_on = moment.astimezone(TAIWAN).date()
    used_at = moment.astimezone(UTC).replace(tzinfo=None)
    for rid in ids:
        row = session.get(NewsletterUse, rid)
        if row is None:
            row = NewsletterUse(report_id=rid)
            session.add(row)
        row.used_on, row.week_start, row.used_at = used_on, week_start_of(used_on), used_at
        row.returned_at = row.returned_by = None


def plan_newsletters(session: Session, settings: NewsletterSettings, now: datetime | None = None) -> Plan:
    """`now` (default: the current UTC time) decides which Taiwan week this issue is: a report used in an
    earlier week (and not added back) is left out, with the reason 已用於 MM/DD 電子報."""
    ids = adopted_report_ids(session)
    reports = {}
    if ids:
        rows = session.scalars(select(Report).where(Report.id.in_(ids))
                               .options(defer(Report.extracted_text), defer(Report.report_text)))
        reports = {r.id: r for r in rows}
    moment = now if now is not None else datetime.now(UTC)
    used = _used_before_this_week(session, ids, week_start_of(moment.astimezone(TAIWAN).date()))
    excluded: list[Excluded] = []
    candidates: dict[str, list[tuple[tuple, Report, int]]] = {name: [] for name in READER_TITLES}
    for rid in ids:
        report = reports.get(rid)
        if report is None:
            continue
        left = _left_out(report)
        if left is None and rid in used:      # could be planned, but went into an earlier issue
            left = (used_reason(used[rid]), USED_CODE, {"date": used[rid].isoformat()})
        if left is not None:
            excluded.append(Excluded(rid, _title(report), left[0], None, left[1], left[2]))
            continue
        for name, score in _reader_scores(report).items():
            candidates[name].append((_rank(report, name, score), report, score))
    by_reader: dict[str, list[int]] = {}
    scores: dict[tuple[str, int], int] = {}
    for name in READER_TITLES:
        ranked = sorted(candidates[name], key=lambda item: item[0])
        keep, cut = ranked[:settings.max_reports_per_reader], ranked[settings.max_reports_per_reader:]
        by_reader[name] = [report.id for _, report, _ in keep]
        for _, report, score in keep:
            scores[(name, report.id)] = score
        excluded += [Excluded(report.id, _title(report), over_cap_reason(settings.max_reports_per_reader), name,
                              "newsletter.excluded.over_cap", {"cap": settings.max_reports_per_reader})
                     for _, report, _ in cut]
    return Plan(by_reader, scores, excluded)


# ---------- Markdown ----------

_TEXT_MARKS = str.maketrans({"[": "［", "]": "］", "*": "＊", "<": "＜", ">": "＞"})


def _line(text: str) -> str:
    """One safe line of text for any field that comes from the web or the AI. It must not add lines,
    headings, list items, bold, links or HTML of its own: the program-made 原文連結 is the only link.
    Brackets, asterisks and angle brackets become full-width; a leading # or - becomes full-width.
    Digits, %, $, . and , are left alone, so numbers are unchanged."""
    text = " ".join((text or "").split()).translate(_TEXT_MARKS)
    if text.startswith("#"):
        text = "＃" + text[1:]
    elif text.startswith("- "):
        text = "－" + text[1:]
    return text


MAX_URL_CHARS = 2000
_URL_SAFE_CHARS = ":/?#@!$&'*+,;=%~-._"     # kept as they are; every other character is percent-encoded


def safe_link(url: str | None) -> str | None:
    """The link target if it is an http or https address with an ASCII host and at most MAX_URL_CHARS
    characters; otherwise None. Other characters (spaces, brackets, quotes, non-ASCII such as U+FEFF)
    are percent-encoded, so the link cannot break out of the Markdown or HTML around it."""
    url = (url or "").strip()
    if not url or len(url) > MAX_URL_CHARS:
        return None
    if any(ord(c) < 32 or ord(c) == 127 or (c.isspace() and c != " ") for c in url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host or not host.isascii():
        return None
    return quote(url, safe=_URL_SAFE_CHARS)


def report_link(report: Report) -> str | None:
    """The link written for a report: final_url if it is a safe address, else url, else None."""
    return safe_link(report.final_url) or safe_link(report.url)


def reports_without_link(items: list[tuple[Report, str, str]]) -> list[int]:
    """Ids of reports whose address is not http/https, so the newsletter has no link for them
    (the generate step adds a warning for each). An upload is left out: it shows its SharePoint link or
    「內部購買（無公開連結）」 on purpose."""
    return [report.id for report, _, _ in items
            if report.source_type != "upload" and report_link(report) is None]


def _labels(report: Report, row: ReportCuration | None = None) -> str:
    """The 標示 line. `row` is the report's curation row: a Full Report by the client's choice counts too."""
    labels = []
    if report.summary_basis == BASIS_SNIPPET_ONLY:
        labels.append(SNIPPET_LABEL)
    if summary_source(report, row) == SOURCE_WEB_INTRO:
        labels.append(WEB_INTRO_LABEL)
    if report.internal_only:
        labels.append(INTERNAL_LABEL)
    return "、".join(labels)


def render_markdown(reader: str, issue_date: date, highlights: list[str],
                    items: list[tuple[Report, str, str]],
                    curation_rows: Mapping[int, ReportCuration] | None = None) -> str:
    """The newsletter as Markdown (headings, - lists, **bold**, [text](url), blank lines only).
    items are (report, why, summary) in newsletter order. curation_rows: report id -> its curation row, so the
    labels use the type the client chose (without it, the automatic type). A saved PDF is never linked."""
    curation_rows = curation_rows or {}
    title = READER_TITLES[reader]
    head = [f"# {title}電子報（{issue_date.isoformat()}）", f"給誰：{title}"]
    if not items:
        return "\n\n".join(head + [EMPTY_NOTE]) + "\n"
    blocks = head + ["## 本期重點", "\n".join(f"- {_line(h)}" for h in highlights), "## 推薦報告"]
    for report, why, summary in items:
        published = report.published_at.isoformat() if report.published_at else NOT_MARKED
        blocks += [f"### {_line(report.title or report.url)}",
                   f"發布單位：{_line(report.publisher or report.source_domain or '') or NOT_MARKED}"
                   f"｜發布日期：{published}"]
        labels = _labels(report, curation_rows.get(report.id))
        if labels:
            blocks.append(f"標示：{labels}")
        if report.source_type == "upload":                # internal purchase: only a SharePoint link, never upload://
            link = safe_link(report.sharepoint_url)
            tail = f"[原文連結]({link})" if link else UPLOAD_NO_LINK
        else:
            link = report_link(report)
            tail = f"[原文連結]({link})" if link else NO_LINK_NOTE
        blocks += [f"**為什麼要看：**{_line(why)}", _line(summary), tail]
    return "\n\n".join(blocks) + "\n"


# ---------- state for the page ----------

def reader_state(session: Session, reader: str, plan: Plan) -> dict:
    """ReaderState JSON (docs/planning/s22_newsletter_plan.md, 共用介面)."""
    ids = plan.by_reader[reader]
    titles = {}
    if ids:
        titles = {r.id: _title(r) for r in session.scalars(
            select(Report).where(Report.id.in_(ids))
            .options(defer(Report.extracted_text), defer(Report.report_text)))}
    row = session.get(NewsletterDraft, reader)
    draft = None
    if row is not None:
        draft = {"markdown": row.markdown, "edited": row.markdown != row.ai_markdown, "check": row.check,
                 "check_note": row.check_note, "check_note_code": newsletter_note_code(row.check_note)[0],
                 "check_note_params": newsletter_note_code(row.check_note)[1], "generated_at": iso_utc(row.generated_at),
                 "updated_at": iso_utc(row.updated_at, timespec="milliseconds"),
                 "stale": list(row.report_ids or []) != ids}
    return {"key": KEY_OF_READER[reader], "reader": reader, "title": READER_TITLES[reader],
            "planned": [{"id": rid, "title": titles.get(rid, ""), "score": plan.scores[(reader, rid)]}
                        for rid in ids],
            "draft": draft}


# ---------- AI output (Task B2) ----------

MAX_MARKDOWN_CHARS = 50_000
# One call must not hold the one-at-a-time lock for the SDK's default 10 minutes, and SDK retries
# are not seen by the cost cap: a short timeout and one retry at most.
CALL_TIMEOUT_SECONDS = 120
CALL_MAX_RETRIES = 1                   # the first call: at most 2 attempts x 120 s = 240 s
REWRITE_MAX_RETRIES = 0                # the rewrite: 1 attempt x 120 s
# The page waits 5 minutes (GENERATE_TIMEOUT_MS) but one call may take 2 attempts x 120 s. If the first answer
# took longer than this, there is no time for a rewrite: save it flagged for a person instead.
REWRITE_TIME_LIMIT_SECONDS = 150
NO_TIME_NOTE = "時間不夠，沒有重寫"
# Worst case for one request: the first call alone is 2 x 120 = 240 s; a rewrite only starts if the first
# answer took <= 150 s, and then takes 120 s at most, so 150 + 120 = 270 s. max(240, 270) = 270 s must stay
# under the page's GENERATE_TIMEOUT_MS (300 s, web/src/pages/NewsletterPage.tsx). Change one, check the other.
NO_ANSWER_WHY = "（AI 沒有為這篇回答，請人工補寫）"
NO_ANSWER_SUMMARY = "（AI 沒有為這篇寫摘要，請人工補寫）"
TAIWAN = timezone(timedelta(hours=8))      # the issue date is the date in Taiwan (no DST); stored times stay UTC


class ItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report_id: int
    why: str
    summary: str


class NewsletterOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    highlights: list[str]
    items: list[ItemOut]


NEWSLETTER_SCHEMA = {
    "type": "object",
    "properties": {
        "highlights": {"type": "array", "items": {"type": "string"}},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {"report_id": {"type": "integer"}, "why": {"type": "string"},
                           "summary": {"type": "string"}},
            "required": ["report_id", "why", "summary"], "additionalProperties": False}},
    },
    "required": ["highlights", "items"],
    "additionalProperties": False,
}


# ---------- errors (the API turns each into an HTTP status) ----------

class NewsletterError(CodedError):
    """The newsletter was not written or saved. The message is shown to the user.
    `code` / `params` (i18n) say the same for the dashboard's own language."""
    status = 502
    code = "newsletter.failed"


class UnknownReader(NewsletterError):
    status = 404
    code = "newsletter.unknown_reader"


class Busy(NewsletterError):
    status = 409
    code = "newsletter.busy"


class OverBudget(NewsletterError):
    status = 429
    code = BUDGET_CODE


class NoApiKey(NewsletterError):
    status = 501      # not 503: the front end shows a fixed busy text for 503
    code = "newsletter.no_ai_key"


class Conflict(NewsletterError):
    status = 409
    code = "newsletter.conflict_edited"


class TooLong(NewsletterError):
    status = 422
    code = "newsletter.too_long"


class NoDraft(NewsletterError):
    status = 404
    code = "newsletter.no_draft"


class ReportMissing(NewsletterError):
    status = 404
    code = "report.not_found"


_one_at_a_time = threading.Lock()


# ---------- checks ----------

def key_number_source(report: Report) -> str:
    """The text a number in this report's newsletter text is checked against: the value and the quote
    of each of its key_numbers (and nothing else)."""
    try:
        rows = json.loads(report.key_numbers or "[]")
    except ValueError:
        return ""
    if not isinstance(rows, list):
        return ""
    parts: list[str] = []
    for row in rows:
        if isinstance(row, dict):
            parts += [str(row.get("value") or ""), str(row.get("quote") or "")]
    return "\n".join(p for p in parts if p)


def _id_list(ids: list[int]) -> str:
    return "、".join(str(i) for i in ids) or "（空）"


def check_output(out: NewsletterOutput, planned: list[Report], settings: NewsletterSettings,
                 banned: tuple[str, ...]) -> list[str]:
    """Problems found; empty list = the answer keeps every rule the program can check."""
    problems: list[str] = []
    expected, got = [r.id for r in planned], [item.report_id for item in out.items]
    if got != expected:
        problems.append(f"報告編號應該是 {_id_list(expected)}，回答的是 {_id_list(got)}")
    n = len(out.highlights)
    if not settings.highlights_min <= n <= settings.highlights_max or any(not h.strip() for h in out.highlights):
        problems.append(f"本期重點要 {settings.highlights_min}–{settings.highlights_max} 點，回答 {n} 點")
    by_id = {r.id: r for r in planned}
    seen: set[int] = set()
    for item in out.items:
        report = by_id.get(item.report_id)
        if report is None or item.report_id in seen:
            continue                       # extra or repeated ids are already named above
        seen.add(item.report_id)
        rid = item.report_id
        if not item.why.strip():
            problems.append(f"#{rid} 為什麼要看是空的")
        if len(item.why) > settings.why_max_chars:
            problems.append(f"#{rid} 為什麼要看超過 {settings.why_max_chars} 字")
        if not item.summary.strip():
            problems.append(f"#{rid} 摘要是空的")
        if len(item.summary) > settings.summary_max_chars:
            problems.append(f"#{rid} 摘要超過 {settings.summary_max_chars} 字")
        problems += [f"#{rid} 為什麼要看用了禁用說法「{p}」" for p in banned if p and p in item.why]
        problems += [f"#{rid} 數字「{num}」不在這篇的關鍵數據中"
                     for num in unsupported_numbers(f"{item.why}\n{item.summary}", key_number_source(report))]
    all_sources = "\n".join(key_number_source(r) for r in planned)
    problems += [f"本期重點的數字「{num}」不在任何一篇的關鍵數據中"
                 for num in unsupported_numbers("\n".join(out.highlights), all_sources)]
    return problems


# ---------- prompt ----------

_REPORT_TAG_RE = re.compile(r"<\s*/?\s*reports?(?![A-Za-z0-9_])[^>]*>", re.IGNORECASE)


def _fence(text: str) -> str:
    """Text from the web or the AI placed inside <report>: it cannot open or close the tags around it."""
    text = neutralize_tags(text or "")
    return _REPORT_TAG_RE.sub(lambda m: "[" + m.group(0).strip("<>").strip() + "]", text)


def _json_list(text: str | None) -> list:
    try:
        value = json.loads(text or "[]")
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _report_block(report: Report, reader: str, score: int) -> str:
    published = report.published_at.isoformat() if report.published_at else NOT_MARKED
    lines = [f'<report id="{report.id}">', f"標題：{_fence(report.title or report.url)}",
             f"發布單位：{_fence(report.publisher or report.source_domain or NOT_MARKED)}",
             f"發布日期：{published}", f"摘要：{_fence(report.summary or '')}"]
    points = [str(p) for p in _json_list(report.key_points) if isinstance(p, str)]
    lines += ["重點："] + [f"- {_fence(p)}" for p in points] if points else ["重點：（無）"]
    numbers = [row for row in _json_list(report.key_numbers) if isinstance(row, dict)]
    if numbers:
        lines.append("關鍵數據（這篇的數字只能用這裡的）：")
        lines += [f"- {_fence(str(row.get('type') or ''))}｜{_fence(str(row.get('value') or ''))}"
                  f"：「{_fence(str(row.get('quote') or ''))}」" for row in numbers]
    else:
        lines.append("關鍵數據：（沒有關鍵數據，這篇不要寫數字）")
    lead = "（主要讀者）" if score == 3 and report.primary_reader == reader else ""
    lines.append(f"{reader} 的分數：{score}{lead}")
    reason = next((str(row.get("reason") or "") for row in _json_list(report.readers)
                   if isinstance(row, dict) and row.get("reader") == reader), "")
    lines.append(f"{reader} 的理由：{_fence(reason)}" if reason else f"{reader} 的理由：（無）")
    lines.append("</report>")
    return "\n".join(lines)


def build_prompt(reader: str, planned: list[Report], plan: Plan, settings: NewsletterSettings,
                 banned: tuple[str, ...]) -> str:
    return load_prompt(
        settings.input_prompt, reader=READER_TITLES[reader], count=str(len(planned)),
        reports="\n\n".join(_report_block(r, reader, plan.scores[(reader, r.id)]) for r in planned),
        title_list=_id_list([r.id for r in planned]),
        highlights_min=str(settings.highlights_min), highlights_max=str(settings.highlights_max),
        # the prompt gets the target; check_output uses the (wider) max
        why_max=str(settings.why_target_chars), summary_max=str(settings.summary_target_chars),
        banned="、".join(f"「{p}」" for p in banned))


# ---------- helpers ----------

def spent_last_day(engine, now: datetime) -> float:
    """US$ spent on newsletters (step newsletter) in the 24 hours before `now`."""
    since = (now - timedelta(hours=24)).astimezone(UTC).replace(tzinfo=None)
    with Session(engine) as session:
        total = session.scalar(select(func.sum(ActivityLog.cost_usd))
                               .where(ActivityLog.step == STEP_CALL, ActivityLog.created_at >= since))
    return float(total or 0.0)


def over_budget(engine, settings: NewsletterSettings, now: datetime) -> OverBudget | None:
    spent = spent_last_day(engine, now)
    if spent < settings.max_cost_usd_per_day:
        return None
    return OverBudget(f"過去 24 小時電子報已花 US${spent:.2f}，達到上限 US${settings.max_cost_usd_per_day:g}，"
                      "請明天再試（上限在 config/newsletter.toml）", code=DAILY_CODE,
                      params={"spent_usd": f"{spent:.2f}", "limit_usd": f"{settings.max_cost_usd_per_day:g}"})


def monthly_over_budget(engine, now: datetime) -> NewsletterError | None:
    """The monthly AI limit (all AI calls, config/schedule.toml or the settings page) has been reached
    (OverBudget, 429), or the saved limit is damaged (NewsletterError, 502)."""
    try:
        status = budget_status(engine, now)
    except ValueError as exc:
        return NewsletterError(f"無法確認本月 AI 花費上限：{exc}", code="budget.limit_unreadable")
    if not status["exceeded"]:
        return None
    return OverBudget(exceeded_message(status), code=BUDGET_CODE, params=exceeded_params(status))


def _log_row(step: str, *, reason: str, cost_usd: float | None = None, kept: int = 1,
             error: str | None = None) -> ActivityLog:
    """An activity_log row to add inside a write transaction (same shape as db.log_activity)."""
    return ActivityLog(step=step, result_count=1, kept_count=0 if error else kept, reason=redact(reason),
                       cost_usd=None if cost_usd is None else round(cost_usd, 8),
                       status=STATUS_ERROR if error else STATUS_OK, error=redact(error))


def _refuse(reader: str, by: str, write_engine, exc: NewsletterError):
    """Never silent (hard rule 8): a refusal is in activity_log too, then raised."""
    log_activity(STEP_RESULT, result_count=1, kept_count=0, reason=f"reader={reader} | by {by} | refused "
                 f"({type(exc).__name__})", error=str(exc), engine=write_engine)
    exc.logged = True
    raise exc


def _ms(moment: datetime) -> datetime:
    """Naive UTC, cut to whole milliseconds (the precision of the updated_at the page sends back)."""
    moment = moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment
    return moment.replace(microsecond=moment.microsecond // 1000 * 1000)


def _next_stamp(moment: datetime, previous: datetime | None) -> datetime:
    """updated_at for a save: the clock reading, but always at least 1 ms after the previous one,
    so two saves never share a stamp (the conflict check compares stamps)."""
    stamp = _ms(moment)
    if previous is not None and stamp <= _ms(previous):
        stamp = _ms(previous) + timedelta(milliseconds=1)
    return stamp


def _load_reports(engine, ids: list[int]) -> list[Report]:
    """The planned reports, detached, in newsletter order (without the full text)."""
    if not ids:
        return []
    with Session(engine, expire_on_commit=False) as session:
        rows = {r.id: r for r in session.scalars(
            select(Report).where(Report.id.in_(ids))
            .options(defer(Report.extracted_text), defer(Report.report_text)))}
        session.expunge_all()
    return [rows[i] for i in ids if i in rows]


def _load_curation_rows(engine, ids: list[int]) -> dict[int, ReportCuration]:
    """The curation rows of these reports, detached, by report id."""
    if not ids:
        return {}
    with Session(engine, expire_on_commit=False) as session:
        rows = {row.report_id: row for row in session.scalars(
            select(ReportCuration).where(ReportCuration.report_id.in_(ids)))}
        session.expunge_all()
    return rows


def _state(engine, settings: NewsletterSettings, reader: str, now: datetime | None = None) -> dict:
    with Session(engine) as session:
        return reader_state(session, reader, plan_newsletters(session, settings, now))


# ---------- generate ----------

def generate(reader_key: str, *, settings: NewsletterSettings, banned: tuple[str, ...], engine, write_engine,
             write_session: Callable[[], AbstractContextManager[Session]], by: str, client=None,
             now: datetime | None = None, monotonic: Callable[[], float] = time.monotonic) -> dict:
    """Write (or rewrite) one reader's newsletter and save it. Returns {"reader": ReaderState, "warnings": [...]}.

    engine: read engine; write_engine: for activity_log rows outside the save; write_session(): one write
    transaction. `now` (default: the current UTC time) sets the issue date (the date in Taiwan, UTC+8)
    and the saved time (UTC). `monotonic` measures how long the first AI call took (swapped in tests).
    Raises a NewsletterError subclass when nothing was saved; any other failure (missing prompt file,
    database error) is logged with the cost spent so far and raised as NewsletterError (502).
    A new version replaces the old one, including the client's edits (the page asks first); but if the
    saved newsletter changed while the AI was working, nothing is overwritten (Conflict)."""
    spent = [0.0]
    reader = READER_KEYS.get(reader_key)
    try:
        return _generate(reader_key, reader, settings, banned, engine, write_engine, write_session, by, client,
                         now, spent, monotonic)
    except NewsletterError as exc:
        if not getattr(exc, "logged", False):
            _log_failure(reader or str(reader_key), by, write_engine, spent[0], str(exc))
        raise
    except Exception as exc:
        _log_failure(reader or str(reader_key), by, write_engine, spent[0], f"{type(exc).__name__}: {exc}")
        raise NewsletterError(f"電子報產生失敗：{type(exc).__name__}（詳細原因在動態紀錄）") from exc


def _log_failure(reader: str, by: str, write_engine, cost: float, error: str) -> None:
    """Hard rule 8: a failed request is in activity_log, with what it already cost. If even that write fails,
    log_activity has printed the reason to stderr; the original error is still the one raised."""
    try:
        log_activity(STEP_RESULT, result_count=1, kept_count=0, cost_usd=round(cost, 8) if cost else None,
                     reason=f"reader={reader} | by {by}", error=error, engine=write_engine)
    except Exception:  # noqa: BLE001
        pass


def _generate(reader_key, reader, settings, banned, engine, write_engine, write_session, by, client, now, spent,
              monotonic):
    def clock() -> datetime:
        return now if now is not None else datetime.now(UTC)

    if reader is None:
        _refuse(str(reader_key), by, write_engine, UnknownReader("找不到這類讀者的電子報"))
    with Session(engine) as session:
        plan = plan_newsletters(session, settings, clock())
        before = session.scalar(select(NewsletterDraft.updated_at).where(NewsletterDraft.reader == reader))
    planned = _load_reports(engine, plan.by_reader[reader])
    issue_date = clock().astimezone(TAIWAN).date()

    if not planned:       # nothing to write about: no AI call, no key, no cost
        markdown = render_markdown(reader, issue_date, [], [])
        _save(write_session, reader, [], markdown, CHECK_OK, None, settings, 0.0, by, clock(), "no reports", before)
        return {"reader": _state(engine, settings, reader, clock()), "warnings": [], "warning_codes": []}

    if client is None and not has_api_key():
        _refuse(reader, by, write_engine, NoApiKey("伺服器沒有設定 AI 的 API key，無法產生電子報"))
    refused = over_budget(engine, settings, clock()) or monthly_over_budget(engine, clock())
    if refused:
        _refuse(reader, by, write_engine, refused)
    if not _one_at_a_time.acquire(blocking=False):
        _refuse(reader, by, write_engine, Busy("另一份電子報正在產生，請稍候再按一次"))
    try:
        markdown, check, note, warnings, warning_codes = _write(reader, planned, plan, issue_date, settings, banned, engine,
                                                 write_engine, client, clock, spent, monotonic)
        _save(write_session, reader, [r.id for r in planned], markdown, check, note, settings, spent[0], by,
              clock(), check, before)
    finally:
        _one_at_a_time.release()
    return {"reader": _state(engine, settings, reader, clock()), "warnings": warnings, "warning_codes": warning_codes}


def _write(reader, planned, plan, issue_date, settings, banned, engine, write_engine, client, clock, cost,
           monotonic=time.monotonic):
    """Ask the AI (one rewrite at most), check, and build the Markdown.
    `cost` is a one-item list the US$ spent is added to (the caller logs it if anything fails).
    Returns (markdown, check, check_note, warnings, warning_codes)."""
    system = load_prompt(settings.prompts[reader])
    prompt = build_prompt(reader, planned, plan, settings, banned)

    def ask(text: str, retries: int = CALL_MAX_RETRIES) -> NewsletterOutput:
        answer: LLMResult = call_sonnet(text, step=STEP_CALL, system=system, max_tokens=settings.max_output_tokens,
                                        effort=settings.effort, json_schema=NEWSLETTER_SCHEMA, cache_system=True,
                                        client=client, engine=write_engine, timeout=CALL_TIMEOUT_SECONDS,
                                        max_retries=retries)
        cost[0] += answer.cost_usd
        if answer.truncated:
            raise OutputError("AI 回答被截斷（max_output_tokens 太小）")
        return parse_output(answer.text, NewsletterOutput)

    try:
        started = monotonic()
        out = ask(prompt)
        problems = check_output(out, planned, settings, banned)
        if problems and monotonic() - started > REWRITE_TIME_LIMIT_SECONDS:     # too slow to wait for a rewrite
            problems = [NO_TIME_NOTE] + problems
        elif problems and over_budget(engine, settings, clock()):      # the first call reached the cap
            problems = problems + ["已達每日花費上限，沒有重寫"]
        elif problems and monthly_over_budget(engine, clock()):      # the first call reached the monthly cap
            problems = problems + ["已達本月 AI 花費上限，沒有重寫"]
        elif problems:       # one rewrite with the problems listed
            retry = prompt + "\n\n" + load_prompt(settings.retry_prompt,
                                                  problems="\n".join(f"- {p}" for p in problems))
            try:
                out = ask(retry, REWRITE_MAX_RETRIES)
                problems = check_output(out, planned, settings, banned)
            except (LLMError, OutputError) as exc:       # keep the first answer, flag it for a person
                problems = problems + [f"重寫失敗：{exc}"]
    except MonthlyBudgetExceeded as exc:     # the cap was reached before the first call went out
        raise OverBudget(str(exc), code=BUDGET_CODE, params=exc.params) from exc
    except (LLMError, OutputError) as exc:
        raise NewsletterError(f"電子報產生失敗：{exc}") from exc

    answers: dict[int, ItemOut] = {}
    for item in out.items:
        answers.setdefault(item.report_id, item)
    items = []
    for report in planned:
        item = answers.get(report.id)
        # no answer: placeholders, never the stored summary (its numbers were not checked against key_numbers)
        items.append((report, item.why if item else NO_ANSWER_WHY, item.summary if item else NO_ANSWER_SUMMARY))
    highlights = [h for h in out.highlights if h.strip()]
    markdown = render_markdown(reader, issue_date, highlights, items,
                               _load_curation_rows(engine, [report.id for report in planned]))
    warnings = WarningList()
    for rid in reports_without_link(items):
        warnings.add("warning.no_source_link", report_id=rid)
    return (markdown, CHECK_NEEDS_REVIEW if problems else CHECK_OK, "；".join(problems) or None, list(warnings),
            warnings.codes)


def _save(write_session, reader, ids, markdown, check, note, settings, cost, by, moment, outcome, before) -> None:
    """Replace the reader's saved newsletter (edits included) and write the result row, in one transaction.
    `before` is the saved updated_at when the request began; if it is different now, someone saved meanwhile
    and nothing is overwritten."""
    with write_session() as session:
        row = session.get(NewsletterDraft, reader)
        if (row.updated_at if row is not None else None) != before:
            raise Conflict("產生期間這份已在別處修改，沒有覆蓋；請重新整理後再決定是否重新產生",
                       code="newsletter.conflict_generate")
        stamp = _next_stamp(moment, row.updated_at if row is not None else None)
        if row is None:
            row = NewsletterDraft(reader=reader)
            session.add(row)
        row.report_ids, row.ai_markdown, row.markdown = list(ids), markdown, markdown
        row.check, row.check_note, row.prompt_version = check, note, settings.prompts[reader]
        row.cost_usd, row.generated_at, row.generated_by = round(cost, 8), stamp, by
        row.updated_at, row.updated_by = stamp, by
        mark_used(session, list(ids), moment)            # same transaction: all of it or none of it
        session.add(_log_row(STEP_RESULT, cost_usd=cost,
                             reason=f"reader={reader} | reports={len(ids)} | by {by} | {outcome}"
                                    + (f" | problems: {note}" if note else "")))


# ---------- add back (加回) ----------

def return_to_newsletter(session: Session, report_id: int, by: str, moment: datetime) -> bool:
    """「加回」: the report counts as unused again (the row stays, with returned_at and returned_by). Call it
    inside one write transaction: the activity row is part of it. A report that is not marked (no row, or already
    returned) changes nothing and writes nothing: False. Raises ReportMissing when there is no such report."""
    if session.get(Report, report_id, options=[defer(Report.extracted_text), defer(Report.report_text)]) is None:
        raise ReportMissing("找不到這篇報告")
    row = session.get(NewsletterUse, report_id)
    if row is None or row.returned_at is not None:
        return False
    row.returned_at, row.returned_by = moment.astimezone(UTC).replace(tzinfo=None), by
    session.add(_log_row(STEP_RETURN, reason=f"report=#{report_id} | by {by}"))
    return True


# ---------- save an edit ----------

def save_edit(reader_key: str, markdown: str, updated_at: str, *, engine,
              write_session: Callable[[], AbstractContextManager[Session]], by: str,
              settings: NewsletterSettings, now: datetime | None = None) -> dict:
    """Store the client's edited Markdown. `updated_at` is the stamp the page was showing; if the saved one
    differs (another tab or a new generation saved meanwhile) nothing is written (Conflict).
    The check and the write are one transaction. Returns {"reader": ReaderState}."""
    reader = READER_KEYS.get(reader_key)
    if reader is None:
        raise UnknownReader("找不到這類讀者的電子報")
    if len(markdown) > MAX_MARKDOWN_CHARS:
        raise TooLong(f"內容太長（超過 {MAX_MARKDOWN_CHARS} 字），沒有儲存", params={"max": MAX_MARKDOWN_CHARS})
    moment = now if now is not None else datetime.now(UTC)
    with write_session() as session:
        row = session.get(NewsletterDraft, reader)
        if row is None:
            raise NoDraft("這份電子報還沒有產生，不能儲存修改")
        if iso_utc(row.updated_at, timespec="milliseconds") != updated_at:
            raise Conflict("這份已在別處更新，請重新整理後再改")
        row.markdown = markdown
        row.updated_at, row.updated_by = _next_stamp(moment, row.updated_at), by
        session.add(_log_row(STEP_EDIT, reason=f"reader={reader} | by {by} | {len(markdown)} chars"))
    return {"reader": _state(engine, settings, reader, moment)}
