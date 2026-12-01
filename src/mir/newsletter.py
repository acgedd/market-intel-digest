"""Newsletter suggestions for four readers (s22). The system never sends mail; it only writes content.

This part (Task B1) has no AI: which adopted reports go to which reader, the Markdown layout,
and the state of a saved newsletter. Plan: docs/planning/s22_newsletter_plan.md.

Rules (plain code, not the AI):
- Only reports the client adopted (curation.adopted_report_ids), that pass quality.newsletter_eligible()
  and whose summary check is not needs_review.
- A reader gets a report when that reader scored it 3 or 2 (no score = old format = 2).
- Order: the reader's primary reader report, other 3s, then 2s; newer first, then lower id.
  At most max_reports_per_reader per reader; the rest are listed as not included.
- Titles, publisher, dates, links and labels come from the database, never from the AI.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from mir.api.timefmt import iso_utc
from mir.curation import adopted_report_ids
from mir.db import BASIS_SNIPPET_ONLY, CHECK_NEEDS_REVIEW, STATUS_SUMMARIZED, NewsletterDraft, Report
from mir.quality import NEWSLETTER_LEVELS, newsletter_eligible
from mir.settings import NEWSLETTER_SETTINGS_PATH, NewsletterSettings  # noqa: F401  (path re-exported for tests)
from mir.summarize import listed_readers

STEP_CALL = "newsletter"             # one row per AI call (written by llm.py)
STEP_RESULT = "newsletter_result"    # one row per generate request, refusals too
STEP_EDIT = "newsletter_edit"        # one row per saved edit

READER_KEYS = {"sales": "業務", "rd": "研發", "pm": "PM", "ceo": "主管"}
READER_TITLES = {"業務": "業務", "研發": "研發（R&D）", "PM": "產品經理（PM）", "主管": "高階主管"}
KEY_OF_READER = {name: key for key, name in READER_KEYS.items()}
SNIPPET_LABEL = "僅依搜尋摘要"
INTERNAL_LABEL = "僅限內部使用"
EMPTY_NOTE = "本期沒有適合這類讀者的採用報告。"
NOT_MARKED = "未標示"
NO_LINK_NOTE = "原文連結：網址不是 http/https，未附連結"

# reasons a report is left out (fixed strings; the web page shows them as they are)
NOT_SUMMARIZED = "還沒有摘要"
LOW_RELEVANCE = "相關度不是高或中"
INSUFFICIENT = "內容不足"
NEEDS_REVIEW = "摘要需人工確認"
NO_READER = "沒有讀者給 2 分以上"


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


def _left_out_reason(report: Report) -> str | None:
    """Why an adopted report cannot be in any newsletter; None if it can.

    Relevance is named first when the level is known (a report judged 低 or 無關 was never summarized,
    so 「還沒有摘要」 would be the wrong reason); a missing level counts as not summarized yet."""
    if report.relevance_level is not None and report.relevance_level not in NEWSLETTER_LEVELS:
        return LOW_RELEVANCE
    if report.status != STATUS_SUMMARIZED:
        return NOT_SUMMARIZED
    if report.relevance_level not in NEWSLETTER_LEVELS:
        return LOW_RELEVANCE
    if report.duplicate_of is not None:
        return duplicate_reason(report.duplicate_of)
    if report.content_insufficient:
        return INSUFFICIENT
    # Unreachable while the checks above cover quality.newsletter_eligible(). It must stay in step with
    # that function: if eligibility gains a new condition, add its own reason above, never rely on this.
    if not newsletter_eligible(report):
        return NOT_SUMMARIZED
    if report.summary_check == CHECK_NEEDS_REVIEW:
        return NEEDS_REVIEW
    if not _reader_scores(report):
        return NO_READER
    return None


def _rank(report: Report, reader: str, score: int) -> tuple:
    lead = 0 if score == 3 and report.primary_reader == reader else (1 if score == 3 else 2)
    dated = report.published_at
    return (lead, dated is None, -dated.toordinal() if dated else 0, report.id)


def _title(report: Report) -> str:
    return report.title or report.url


def plan_newsletters(session: Session, settings: NewsletterSettings) -> Plan:
    ids = adopted_report_ids(session)
    reports = {}
    if ids:
        rows = session.scalars(select(Report).where(Report.id.in_(ids)).options(defer(Report.extracted_text)))
        reports = {r.id: r for r in rows}
    excluded: list[Excluded] = []
    candidates: dict[str, list[tuple[tuple, Report, int]]] = {name: [] for name in READER_TITLES}
    for rid in ids:
        report = reports.get(rid)
        if report is None:
            continue
        reason = _left_out_reason(report)
        if reason is not None:
            excluded.append(Excluded(rid, _title(report), reason, None))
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
        excluded += [Excluded(report.id, _title(report), over_cap_reason(settings.max_reports_per_reader), name)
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


def safe_link(url: str | None) -> str | None:
    """The link target if it is an http or https address with a host; otherwise None."""
    url = (url or "").strip()
    if not url or any(ord(c) < 32 or ord(c) == 127 or (c.isspace() and c != " ") for c in url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host:
        return None
    for char, code in ((" ", "%20"), ("(", "%28"), (")", "%29"), ("[", "%5B"), ("]", "%5D"),
                       ("<", "%3C"), (">", "%3E")):
        url = url.replace(char, code)
    return url


def report_link(report: Report) -> str | None:
    """The link written for a report: final_url if it is a safe address, else url, else None."""
    return safe_link(report.final_url) or safe_link(report.url)


def reports_without_link(items: list[tuple[Report, str, str]]) -> list[int]:
    """Ids of reports whose address is not http/https, so the newsletter has no link for them
    (the generate step adds a warning for each)."""
    return [report.id for report, _, _ in items if report_link(report) is None]


def _labels(report: Report) -> str:
    labels = []
    if report.summary_basis == BASIS_SNIPPET_ONLY:
        labels.append(SNIPPET_LABEL)
    if report.internal_only:
        labels.append(INTERNAL_LABEL)
    return "、".join(labels)


def render_markdown(reader: str, issue_date: date, highlights: list[str],
                    items: list[tuple[Report, str, str]]) -> str:
    """The newsletter as Markdown (headings, - lists, **bold**, [text](url), blank lines only).
    items are (report, why, summary) in newsletter order."""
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
        labels = _labels(report)
        if labels:
            blocks.append(f"標示：{labels}")
        link = report_link(report)
        blocks += [f"**為什麼要看：**{_line(why)}", _line(summary),
                   f"[原文連結]({link})" if link else NO_LINK_NOTE]
    return "\n\n".join(blocks) + "\n"


# ---------- state for the page ----------

def reader_state(session: Session, reader: str, plan: Plan) -> dict:
    """ReaderState JSON (docs/planning/s22_newsletter_plan.md, 共用介面)."""
    ids = plan.by_reader[reader]
    titles = {}
    if ids:
        titles = {r.id: _title(r) for r in session.scalars(select(Report).where(Report.id.in_(ids))
                                                           .options(defer(Report.extracted_text)))}
    row = session.get(NewsletterDraft, reader)
    draft = None
    if row is not None:
        draft = {"markdown": row.markdown, "edited": row.markdown != row.ai_markdown, "check": row.check,
                 "check_note": row.check_note, "generated_at": iso_utc(row.generated_at),
                 "updated_at": iso_utc(row.updated_at, timespec="milliseconds"),
                 "stale": list(row.report_ids or []) != ids}
    return {"key": KEY_OF_READER[reader], "reader": reader, "title": READER_TITLES[reader],
            "planned": [{"id": rid, "title": titles.get(rid, ""), "score": plan.scores[(reader, rid)]}
                        for rid in ids],
            "draft": draft}
