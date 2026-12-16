"""Reports: list with filters, filter options, detail, and the saved PDF of a report. Read only.

The full text (extracted_text, and report_text: the text of a saved PDF) never leaves the API, and neither does
the name of a saved PDF on the server (pdf_sha256). The detail does return,
for every data number in the summary, key points and reader reasons, the one
source sentence that holds it (decision 6, for the s28 evidence view), using the
same functions as the stage 1 manual spot-check list (review.py).
"""

from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Annotated, BinaryIO, Literal
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, literal, or_, select, true
from sqlalchemy.orm import Session, defer

from mir.api.config import read_topic_names
from mir.api.errors import INVALID, ApiError
from mir.api.ids import BoundedId
from mir.api.security import require_session
from mir.api.timefmt import iso_date, iso_utc
from mir import curation
from mir.curation import visible_condition
from mir.db import (BASIS_REPORT_PDF, BASIS_SNIPPET_ONLY, CHECK_NEEDS_REVIEW, PDF_SOURCE_UPLOAD, RELEVANCE_LEVELS,
                    REPORT_UPLOAD_FAILED, STATUS_SUMMARIZED, Report, ReportCuration, has_pdf, is_pdf_sha256,
                    log_activity, redact, summary_is_from_saved_pdf)
from mir.export import clip_quote, join_note, note_parts, short_value
from mir.fullreport import PDF_START, pdf_path
from mir.keywords import DEFAULT_PATH as KEYWORDS_PATH
from mir.keywords import KeywordConfig, load_keyword_config, load_keyword_json
from mir.quality import newsletter_eligible
from mir.review import find_source_sentence, number_places, source_sentence, uncited_numbers
from mir.settings import (SHAREPOINT_SUBFOLDERS, SettingsError, SummarizeSettings, load_extract_settings,
                          load_summarize_settings)
from mir.summarize import READERS, SNIPPET_LABEL
from mir.text_codes import (duplicate_reason_code, english_note_code, reader_reason_flag_code,
                            status_reason_code)
from mir.upload import load_upload_settings
from mir.warning_list import WarningList

PREVIEW_CHARS = 120
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
TOPIC_PATTERN = r"^[A-Za-z]{1,4}-\d{1,3}$"
DOMAIN_PATTERN = r"^[A-Za-z0-9.-]{1,253}$"

RelevanceLevel = Literal["高", "中", "低", "無關"]
ReaderName = Literal["業務", "研發", "PM", "主管"]
CategoryName = Literal["Market Trend", "Competitors", "Technology", "Exhibition"]
ContentTypeName = Literal["full_report", "news", "short_article"]
AccessName = Literal["free", "form_required", "paid", "failed", "unknown"]
ContentTypeFilter = Literal["full_report", "news", "short_article", "none"]    # none = not judged
AccessFilter = AccessName
DownloadFilter = Literal["pending"]          # full report C: 待下載


# ---------- helpers ----------

def json_list(value: str | None, field: str, warnings: WarningList) -> list:
    if not value:
        return []
    try:
        data = json.loads(value)
    except ValueError:
        warnings.add("warning.field_unreadable", field=field)
        return []
    if not isinstance(data, list):
        warnings.add("warning.field_not_list", field=field)
        return []
    return data


def _topics(r: Report) -> list[str]:
    return [t.strip() for t in (r.topic_ids or "").split(",") if t.strip()]


def _preview(text: str | None) -> str | None:
    if not text:
        return None
    return text if len(text) <= PREVIEW_CHARS else text[:PREVIEW_CHARS] + "…"


MIN_FILTER_YEAR, MAX_FILTER_YEAR = 1970, 9998


def _parse_date(value: str | None, name: str) -> date | None:
    if value is None:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ApiError(422, f"參數錯誤：{name} 不是有效日期（要 YYYY-MM-DD）", code="request.invalid_date",
                       params={"field": name}) from None
    # Years the database could never hold; also keeps the Taipei-day conversion inside datetime's range.
    if not MIN_FILTER_YEAR <= parsed.year <= MAX_FILTER_YEAR:
        raise ApiError(422, f"參數錯誤：{name} 的年份要在 {MIN_FILTER_YEAR} 到 {MAX_FILTER_YEAR} 之間",
                       code="request.date_year_range",
                       params={"field": name, "min": MIN_FILTER_YEAR, "max": MAX_FILTER_YEAR})
    return parsed


def list_item(r: Report, row: ReportCuration | None = None) -> dict:
    """One list entry. `row` is the report's curation row (if any): the type and access are the effective values."""
    return {
        "id": r.id,
        "title": r.title,
        "url": r.url,
        "source_domain": r.source_domain,
        "published_at": iso_date(r.published_at),
        "found_at": iso_utc(r.created_at),
        "keyword_id": r.keyword_id,
        "topic_ids": _topics(r),
        "relevance_level": r.relevance_level,
        "report_type": r.report_type,
        "content_type": curation.effective_content_type(r, row),
        "report_access": curation.effective_access(r, row),
        "primary_reader": r.primary_reader,
        "library": r.library,
        "source_type": r.source_type,
        "license_scope": r.license_scope,
        "sharepoint_url": r.sharepoint_url,
        "category": r.category,
        "subcategory": r.subcategory,
        "summary_preview": _preview(r.summary),
        "snippet_only": (r.summary_basis or r.filter_basis) == BASIS_SNIPPET_ONLY,
        "has_pdf": has_pdf(r),                                    # a PDF of the report is saved (full report B)
        "summary_source": curation.summary_source(r, row),        # report_pdf / web_intro / None
        # full report C: the client still has to get the PDF; 不下載; how far the PDF the client uploaded is
        "download_pending": curation.download_pending(r, row),
        "skip_download": curation.skip_download(row),
        "report_upload_status": r.report_upload_status,
        "needs_review": r.summary_check == CHECK_NEEDS_REVIEW,
        "summary_pending": bool(r.summary_pending),
        "duplicate_of": r.duplicate_of,
        "content_insufficient": bool(r.content_insufficient),
        "status": r.status,
        "newsletter_eligible": newsletter_eligible(r),
    }


def _clipped(text: str | None, value: str) -> str | None:
    """A source sentence or a quote as the detail shows it (display only)."""
    return None if text is None else clip_quote(text, value, always_cut=True)


def _evidence(number: str, cited_by_ai: bool, ai_quote: str | None, sentence: str | None, fields) -> dict:
    return {"number": number, "cited_by_ai": cited_by_ai, "ai_quote": _clipped(ai_quote, number),
            "source_sentence": _clipped(sentence, number),
            "found": sentence is not None, "omitted": False, "omitted_reason": None, "omitted_code": None,
            "places": [{"field": f, "text": t, **dict(zip(("field_code", "field_params"), field_code(f)))}
                       for f, t in number_places(number, fields)]}


# All source sentences and AI quotes in one detail together: at most this share of the stored full
# text, and at most this many characters. A report with only a search snippet has no full text:
# the second limit.
EVIDENCE_PERCENT = 30
EVIDENCE_MAX_CHARS = 2000
EVIDENCE_OMITTED = "對照省略：請看原文連結"
EVIDENCE_OMITTED_SHAREPOINT = "對照省略：請看 SharePoint 上的原檔"
EVIDENCE_OMITTED_NO_PUBLIC = "對照省略：內部購買報告，沒有公開原文"


def omitted_reason_code(r: Report) -> tuple[str, str]:
    """(text, code) of why a source sentence or quote was left out, with the right pointer for where the report
    came from: an uploaded report has no public original (its link is the SharePoint one, if any). The one place
    this is chosen, for the evidence table, cited_numbers, key_numbers and the check-note quotes. The code
    (i18n) is what the dashboard translates; the text is the Chinese sentence as before."""
    if r.source_type != "upload":
        return EVIDENCE_OMITTED, "omitted.see_source"
    if (r.sharepoint_url or "").strip():
        return EVIDENCE_OMITTED_SHAREPOINT, "omitted.see_sharepoint"
    return EVIDENCE_OMITTED_NO_PUBLIC, "omitted.internal_no_public"


def omitted_reason(r: Report) -> str:
    return omitted_reason_code(r)[0]


def _max_report_chars() -> int:
    """How much of a PDF text the summary step reads at most. Only asked for when a report does not say how much
    was read; a settings file that cannot be read never breaks the page of a report."""
    try:
        return load_summarize_settings().max_report_chars
    except SettingsError as exc:
        print(f"[api] config/summarize.toml 讀取失敗，用預設的字數上限：{exc}", file=sys.stderr)
        return SummarizeSettings.max_report_chars


def _from_earlier_pdf(r: Report) -> bool:
    """The summary was written from a PDF that has been replaced since (the summary step will write it again)."""
    return r.summary_basis == BASIS_REPORT_PDF and not summary_is_from_saved_pdf(r)


def _summary_full_text(r: Report) -> str | None:
    """The stored full text the saved summary was written from: for a report_pdf summary the part of the PDF text
    that was read (the rest can be millions of characters and is not looked at), else the text of the web page
    (also when a PDF arrived after the summary was written). None when the summary was written from an earlier PDF:
    that text is not kept."""
    if _from_earlier_pdf(r):
        return None
    if r.summary_basis == BASIS_REPORT_PDF and r.report_text:
        return r.report_text[:r.report_text_used_chars or _max_report_chars()]
    return r.extracted_text


def _shown_evidence(r: Report, row: ReportCuration | None) -> str | None:
    """Why the automatic access has its value; not next to a different value the client chose by hand."""
    chosen = row.user_report_access if row is not None else None
    return None if chosen is not None and chosen != r.report_access else r.access_evidence


def form_lists(raw: str | None) -> tuple[list[str], list[str]]:
    """(fields, signals) of the stored reports.form_fields. Both empty when it cannot be read: what a page asks for is
    a help for the client, never a reason to fail."""
    try:
        data = json.loads(raw) if raw else None
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        return [], []

    def texts(key: str) -> list[str]:
        value = data.get(key)
        return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []
    return texts("fields"), texts("signals")


def web_address(url: str | None) -> str | None:
    """The stored address when it is http:// or https:// with a host, else None (it becomes a link on the page)."""
    try:
        parts = urlsplit(url or "")
        return url if parts.scheme in ("http", "https") and parts.netloc else None
    except ValueError:
        return None


def _quote_items(items: list, field: str, value_key: str, warnings: WarningList) -> list[dict]:
    """cited_numbers / key_numbers with each quote clipped like a source sentence."""
    readable = [x for x in items if isinstance(x, dict) and short_value(x, value_key)]
    if len(readable) != len(items):                    # text that cannot be limited is not returned
        warnings.add("warning.items_unreadable", field=field)
    out = []
    for x in readable:
        quote = x.get("quote")
        out.append({**x, "quote": _clipped(None if quote is None else str(quote), str(x.get(value_key, ""))),
                    "omitted": False, "omitted_reason": None, "omitted_code": None})
    return out


def _limit_original_text(r: Report, evidence: list[dict], sentences: list[str | None],
                         quote_items: list[dict]) -> None:
    """One limit for the whole detail. Filled in this order: source sentences as they come in the
    article, then the AI's quotes of those numbers, then quote_items: cited_numbers, key_numbers
    and the quotes in summary_check_note. The same string counts once. What no longer fits
    becomes null and says so."""
    reason, reason_code = omitted_reason_code(r)
    limit = EVIDENCE_MAX_CHARS
    full_text = _summary_full_text(r)
    if full_text:
        limit = min(limit, len(full_text) * EVIDENCE_PERCENT // 100)
    document = f"{r.title or ''}\n{full_text or r.snippet or ''}"
    order = sorted(range(len(evidence)), key=lambda i: (
        sentences[i] is None, 0 if sentences[i] is None else document.find(sentences[i])))
    slots = [(evidence[i], key) for key in ("source_sentence", "ai_quote") for i in order]
    slots += [(item, "quote") for item in quote_items]
    shown: set[str] = set()
    used = 0
    for entry, key in slots:
        text = entry[key]
        if text is None or text in shown:
            continue
        if used + len(text) > limit:
            entry.update({key: None, "omitted": True, "omitted_reason": reason, "omitted_code": reason_code})
            continue
        shown.add(text)
        used += len(text)


_KEY_POINT_LABEL = re.compile(r"重點 (\d{1,6})")


def field_code(label: str) -> tuple[str | None, dict | None]:
    """(code, params) of a checked field's label (i18n): 摘要 = field.summary, 重點 N = field.key_point {n},
    <reader>理由 = field.reader_reason {reader}. Anything else has no code (the dashboard shows the label)."""
    if label == "摘要":
        return "field.summary", None
    if (m := _KEY_POINT_LABEL.fullmatch(label)):
        return "field.key_point", {"n": int(m.group(1))}
    if label.endswith("理由") and len(label) > 2:
        return "field.reader_reason", {"reader": label[:-2]}
    return None, None


_NOTE_NUMBER = re.compile(r"數字「([^」]{1,50})」不在原文中")
_NOTE_NUMBER_NO_QUOTE = re.compile(r"數字「([^」]{1,50})」不在它的引用句裡")
_NOTE_QUOTE = re.compile(r"引用句不在原文中：「.*」", re.S)
NOTE_OTHER = "quality.note.other"


def note_code(note: str | None) -> tuple[str | None, dict | None]:
    """(code, params) of a quality-check note (i18n). Only a note made entirely of the checker's fixed sentences
    gets a specific code; the quoted text of the source is never put in params. Every other note (a rewrite
    failure, a format problem, several kinds at once) is `quality.note.other`: the dashboard then shows the
    Chinese note as it is. No note, no code."""
    if note is None:
        return None, None
    pieces = note.split("；")
    numbers = [m.group(1) for m in map(_NOTE_NUMBER.fullmatch, pieces) if m]
    if len(numbers) == len(pieces):
        if len(numbers) == 1:
            return "quality.note.number_not_in_source", {"number": numbers[0]}
        return "quality.note.numbers_not_in_source", {"numbers": "、".join(numbers), "count": len(numbers)}
    if len(pieces) == 1:
        if (m := _NOTE_NUMBER_NO_QUOTE.fullmatch(note)):
            return "quality.note.number_not_in_quote", {"number": m.group(1)}
        if _NOTE_QUOTE.fullmatch(note):
            return "quality.note.quote_not_in_source", None
    return NOTE_OTHER, None


def checked_fields(r: Report, key_points: list, readers: list) -> list[tuple[str, str]]:
    """Same (label, text) list as review.field_texts, built from lists already parsed safely."""
    fields = [("摘要", (r.summary or "").removeprefix(SNIPPET_LABEL))]
    fields += [(f"重點 {i}", str(p)) for i, p in enumerate(key_points, 1)]
    fields += [(f"{x.get('reader')}理由", str(x.get("reason", ""))) for x in readers if isinstance(x, dict)]
    return fields


def number_evidence(r: Report, cited: list,
                    fields: list[tuple[str, str]]) -> tuple[list[dict], list[str | None]]:
    """Every data number in the checked fields with its source sentence, and those sentences as
    they are in the article. The caller applies _limit_original_text before returning them."""
    source = _summary_full_text(r) or r.snippet or ""
    earlier_pdf = _from_earlier_pdf(r)      # its text is gone: nothing can be looked up, which says nothing about a number
    valid = [c for c in cited if isinstance(c, dict) and "number" in c and short_value(c, "number")]
    out, sentences = [], []
    for c in valid:
        number, quote = str(c["number"]), str(c.get("quote") or "")
        sentence = source_sentence(quote, source) if source and quote else None
        if sentence is None and source:
            # The AI copied its quote wrong, or gave none. found=false is shown as "the number is
            # not in the source", so look for the number itself.
            sentence = find_source_sentence(number, source, r.title)
        out.append(_evidence(number, True, quote or None, sentence, fields))
        sentences.append(sentence)
    for number in uncited_numbers(fields, valid):
        sentence = find_source_sentence(number, source, r.title) if source else None
        out.append(_evidence(number, False, None, sentence, fields))
        sentences.append(sentence)
    if earlier_pdf:
        reason, reason_code = omitted_reason_code(r)
        for entry in out:
            entry.update(found=True, source_sentence=None, omitted=True, omitted_reason=reason, omitted_code=reason_code)
        sentences = [None] * len(out)
    return out, sentences


ENGLISH_NOTE_MAX_CHARS = 500


def english_item(r: Report, warnings: WarningList) -> dict | None:
    """The saved English version, or None when there is none yet."""
    if not r.summary_en:
        return None
    readers = [x for x in json_list(r.readers_en, "readers_en", warnings) if isinstance(x, dict)]
    note = r.summary_en_check_note
    return {
        "summary": r.summary_en,
        "key_points": [str(p) for p in json_list(r.key_points_en, "key_points_en", warnings)],
        "readers": [{"reader": x.get("reader"), "reason": x.get("reason")} for x in readers],
        "check": r.summary_en_check,
        "check_note": None if note is None else note[:ENGLISH_NOTE_MAX_CHARS],
        "check_note_code": english_note_code(note)[0],
        "check_note_params": english_note_code(note)[1],
        "generated_at": iso_utc(r.summary_en_at),
        "prompt_version": r.summary_en_prompt_version,
    }


def detail_item(r: Report, row: ReportCuration | None = None) -> dict:
    warnings = WarningList()
    cited = json_list(r.cited_numbers, "cited_numbers", warnings)
    key_points = json_list(r.key_points, "key_points", warnings)
    readers = json_list(r.readers, "readers", warnings)
    evidence, sentences = number_evidence(r, cited, checked_fields(r, key_points, readers))
    cited_shown = _quote_items(cited, "cited_numbers", "number", warnings)
    keys_shown = _quote_items(json_list(r.key_numbers, "key_numbers", warnings), "key_numbers", "value",
                              warnings)
    note_texts, note_quotes = note_parts(r.summary_check_note or "", cited)
    _limit_original_text(r, evidence, sentences, cited_shown + keys_shown + note_quotes)
    item = list_item(r, row)
    asked, signals = form_lists(r.form_fields)
    item.update({
        "publisher": r.publisher,
        "summary": r.summary,
        "key_points": key_points,
        "key_numbers": keys_shown,
        "cited_numbers": cited_shown,
        "readers": readers,
        "reader_reason_flag": r.reader_reason_flag,
        "reader_reason_flag_code": reader_reason_flag_code(r.reader_reason_flag)[0],
        "reader_reason_flag_params": reader_reason_flag_code(r.reader_reason_flag)[1],
        "relevance_reason": r.relevance_reason,
        "filter_basis": r.filter_basis,
        "summary_basis": r.summary_basis,
        "summary_check": r.summary_check,
        "summary_check_note": None if r.summary_check_note is None else join_note(note_texts, note_quotes),
        "summary_check_note_code": note_code(r.summary_check_note)[0],
        "summary_check_note_params": note_code(r.summary_check_note)[1],
        "category_note": r.category_note,
        "duplicate_reason": r.duplicate_reason,
        "duplicate_reason_code": duplicate_reason_code(r.duplicate_reason)[0],
        "duplicate_reason_params": duplicate_reason_code(r.duplicate_reason)[1],
        "date_status": r.date_status,
        "extract_status": r.extract_status,
        "extract_error": r.extract_error,
        "final_url": r.final_url,
        "status_reason": r.status_reason,
        "status_reason_code": status_reason_code(r.status_reason)[0],
        "status_reason_params": status_reason_code(r.status_reason)[1],
        "summarized_at": iso_utc(r.summarized_at),
        "summary_prompt_version": r.summary_prompt_version,
        "filter_prompt_version": r.filter_prompt_version,
        # full report B: the saved PDF (never its text, never its file name) and why the access has its value
        "pdf_pages": r.pdf_pages,
        "pdf_bytes": r.pdf_bytes,
        "pdf_source": r.pdf_source,
        "pdf_url": r.pdf_url,
        "access_evidence": _shown_evidence(r, row),
        "report_error": r.report_error,
        "report_text_used_chars": r.report_text_used_chars,
        "report_text_cut": (r.report_text_used_chars is not None and not _from_earlier_pdf(r)
                            and r.report_text_used_chars < len(r.report_text or "")),
        # full report C: where the form is and what it asks for; the PDF the client got by registering
        "form_page_url": web_address(r.form_page_url),
        "form_fields": asked,
        "form_signals": signals,
        "report_upload_error": r.report_error if r.report_upload_status == REPORT_UPLOAD_FAILED else None,
        "registration_obtained": r.pdf_source == PDF_SOURCE_UPLOAD,
    })
    item["number_evidence"] = evidence
    item["english"] = english_item(r, warnings)      # saved English version (routes_english), or None
    item["english_available"] = r.status == STATUS_SUMMARIZED and bool(r.summary)
    item["warnings"] = list(warnings)
    item["warning_codes"] = warnings.codes
    return item


def type_conditions(content_type: str | None, access: str | None, download: str | None = None) -> list:
    """Type and access filters (full report A) and 待下載 (full report C). They compare the effective values, so the
    client's choice wins; an access only ever matches a Full Report. Needs report_curation outer joined to reports."""
    conds = []
    type_column = curation.effective_column(curation.FIELD_CONTENT_TYPE)
    if content_type == "none":
        conds.append(type_column.is_(None))
    elif content_type:
        conds.append(type_column == content_type)
    if access:
        conds.append(curation.effective_access_column() == access)
    if download:
        conds.append(curation.download_pending_condition())
    return conds


TAIPEI = ZoneInfo("Asia/Taipei")


def _taipei_midnight_as_utc(day: date) -> datetime:
    """00:00 of a Taipei day as a naive UTC time (what `Report.created_at` holds): UTC+8 with no daylight
    saving, so it is 16:00 UTC of the day before."""
    return datetime.combine(day, time.min, tzinfo=TAIPEI).astimezone(UTC).replace(tzinfo=None)


def filter_conditions(*, topic: str | None, source: str | None, relevance: list[str] | None,
                      primary_reader: str | None, date_from: str | None, date_to: str | None,
                      date_field: str, summarized: bool | None) -> list:
    """The filters both report lists share. Visibility and category are added by each list,
    because the curation list compares the effective category."""
    d_from, d_to = _parse_date(date_from, "date_from"), _parse_date(date_to, "date_to")
    if d_from and d_to and d_from > d_to:
        raise ApiError(422, "參數錯誤：date_from 不能晚於 date_to", code="request.date_order")

    conds = []
    if topic:
        padded = literal(",") + func.replace(func.coalesce(Report.topic_ids, ""), " ", "") + literal(",")
        conds.append(or_(Report.keyword_id == topic, padded.like(f"%,{topic},%")))
    if source:
        domain = source.lower().removeprefix("www.")
        col = func.lower(Report.source_domain)
        conds.append(or_(col == domain, col == "www." + domain, col.like("%." + domain)))
    if relevance:
        conds.append(Report.relevance_level.in_(relevance))
    if primary_reader:
        conds.append(Report.primary_reader == primary_reader)
    if date_field == "published":
        if d_from:
            conds.append(Report.published_at >= d_from)
        if d_to:
            conds.append(Report.published_at <= d_to)
    else:                                          # found: Taipei days (the dates the dashboard shows), both ends included
        if d_from:
            conds.append(Report.created_at >= _taipei_midnight_as_utc(d_from))
        if d_to:
            conds.append(Report.created_at < _taipei_midnight_as_utc(d_to + timedelta(days=1)))
    if summarized is True:
        conds.append(Report.summary.is_not(None))
    elif summarized is False:
        conds.append(Report.summary.is_(None))
    return conds


# ---------- routes ----------

def list_reports(
    request: Request,
    topic: Annotated[str | None, Query(pattern=TOPIC_PATTERN, description="主題 ID，例如 MT-08")] = None,
    source: Annotated[str | None, Query(pattern=DOMAIN_PATTERN, description="來源網域（含子網域）")] = None,
    relevance: Annotated[list[RelevanceLevel] | None, Query(description="可重複")] = None,
    primary_reader: ReaderName | None = None,
    category: CategoryName | None = None,
    content_type: Annotated[ContentTypeFilter | None, Query(description="比對生效值；none = 未判斷")] = None,
    access: Annotated[AccessFilter | None, Query(description="比對生效值；只有 Full Report 有取得方式")] = None,
    download: Annotated[DownloadFilter | None, Query(description="pending：只列待下載的報告")] = None,
    date_from: Annotated[str | None, Query(pattern=DATE_PATTERN)] = None,
    date_to: Annotated[str | None, Query(pattern=DATE_PATTERN)] = None,
    date_field: Literal["published", "found"] = "published",
    summarized: bool | None = None,
    include_hidden: Annotated[bool, Query(description="true：也顯示排除、近似重複、內容不足")] = False,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    """Newest found first. Hidden by default: excluded, near duplicates, 內容不足 (include_hidden=true shows them)."""
    conds = filter_conditions(topic=topic, source=source, relevance=relevance, primary_reader=primary_reader,
                              date_from=date_from, date_to=date_to, date_field=date_field,
                              summarized=summarized)
    if not include_hidden:
        conds.append(visible_condition())
    if category:
        conds.append(Report.category == category)
    conds += type_conditions(content_type, access, download)

    where = and_(*conds) if conds else true()
    joined = ReportCuration.report_id == Report.id
    with Session(request.app.state.engine) as session:
        total = session.scalar(select(func.count(Report.id)).outerjoin(ReportCuration, joined).where(where))
        rows = session.execute(
            select(Report, ReportCuration).outerjoin(ReportCuration, joined)
            .options(defer(Report.extracted_text), defer(Report.report_text)).where(where)
            .order_by(curation.full_report_first(), Report.created_at.desc(), Report.id.desc())
            .offset((page - 1) * page_size).limit(page_size)).all()
        items = [list_item(r, row) for r, row in rows]
    return {"items": items, "page": page, "page_size": page_size, "total": total}


def report_filters(request: Request) -> dict:
    """Options for the dashboard drop-downs."""
    warning = None
    names: dict[str, str | None] = {}
    if request.app.state.topic_names is not None:       # MIR_TOPIC_NAMES: the workbook is not read
        names = dict(request.app.state.topic_names)
    else:
        try:
            config: KeywordConfig = request.app.state.keyword_loader()
            names = {t.id: t.topic_zh for t in config.topics}
        except Exception as exc:
            print(f"[api] 讀不到關鍵字清單：{type(exc).__name__}: {exc}", file=sys.stderr)
            warning = "讀不到關鍵字清單（data/ 的 Excel），主題只列出 ID、沒有中文名稱"
    with Session(request.app.state.engine) as session:
        ids = set()
        for kw, topic_ids in session.execute(select(Report.keyword_id, Report.topic_ids).distinct()):
            if kw:
                ids.add(kw)
            ids.update(t.strip() for t in (topic_ids or "").split(",") if t.strip())
        sources = session.execute(
            select(Report.source_domain, func.count(Report.id)).where(Report.source_domain.is_not(None))
            .group_by(Report.source_domain).order_by(func.count(Report.id).desc(), Report.source_domain)).all()
    topics = [{"id": t, "name_zh": names.get(t)} for t in sorted(set(names) | ids)]
    return {"topics": topics,
            "sources": [{"domain": d, "count": n} for d, n in sources],
            "categories": list(SHAREPOINT_SUBFOLDERS),
            "readers": list(READERS),
            "relevance_levels": list(RELEVANCE_LEVELS),
            "warning": warning}


def report_detail(report_id: BoundedId, request: Request) -> dict:
    """Everything about one report except its full text; number_evidence pairs each number with its source sentence."""
    with Session(request.app.state.engine) as session:
        # below 1 there is no report; not asking also keeps huge negative numbers away from SQLite
        r = session.get(Report, report_id) if report_id >= 1 else None
        if r is None:
            raise ApiError(404, "找不到這篇報告", code="report.not_found")
        return detail_item(r, session.get(ReportCuration, report_id))


# ---------- the saved PDF of a report (full report B) ----------

PDF_NOT_FOUND = "這篇報告沒有已保存的 PDF"
STEP_PDF = "report_pdf"
MAX_PDF_TITLE_CHARS = 150


def pdf_file_title(title: str | None, report_id: int) -> str:
    """The report's title as a file name: no path separators, no double quotes, no control or other invisible
    characters (Unicode categories C*), at most MAX_PDF_TITLE_CHARS; empty -> report-<id>."""
    cleaned = "".join(c for c in (title or "") if c not in '/\\"' and not unicodedata.category(c).startswith("C"))
    return cleaned.strip()[:MAX_PDF_TITLE_CHARS].strip() or f"report-{report_id}"


def pdf_disposition(report_id: int, title: str | None, download: bool) -> str:
    """Content-Disposition of a saved PDF, ASCII only: a plain fallback name made of the report number, and the
    title percent-encoded in filename* (RFC 5987), so nothing in a title can end or add a header."""
    encoded = quote(pdf_file_title(title, report_id), safe="")
    return (f"{'attachment' if download else 'inline'}; filename=\"report-{report_id}.pdf\"; "
            f"filename*=UTF-8''{encoded}.pdf")


def _pdf_max_bytes(app: FastAPI) -> int:
    """No saved PDF is larger than what the system downloads or what the client may upload (read once, on first use)."""
    if getattr(app.state, "pdf_max_bytes", None) is None:
        app.state.pdf_max_bytes = max(int(load_extract_settings().max_download_mb * 1024 * 1024),
                                      load_upload_settings().max_file_bytes)
    return app.state.pdf_max_bytes


PDF_CHUNK_BYTES = 256 * 1024


def _open_saved_pdf(path: Path, max_bytes: int) -> tuple[BinaryIO, int]:
    """The file opened at its first byte, and its size. Only the first bytes are read here. Raises OSError when it
    is not there or is not a file, ValueError when it is larger than any PDF the system keeps or is not a PDF."""
    handle = open(path, "rb")
    try:
        size = os.fstat(handle.fileno()).st_size
        if size > max_bytes:
            raise ValueError("larger than the size limit")
        if handle.read(len(PDF_START)) != PDF_START:
            raise ValueError("not a PDF")
        handle.seek(0)
    except BaseException:
        handle.close()
        raise
    return handle, size


def _pdf_chunks(handle: BinaryIO, size: int) -> Iterator[bytes]:
    """The first `size` bytes of the file in pieces (the length already promised in Content-Length)."""
    while size > 0 and (piece := handle.read(min(PDF_CHUNK_BYTES, size))):
        size -= len(piece)
        yield piece


class SavedPdfResponse(StreamingResponse):
    """Sends an open file piece by piece, so a large PDF is never held in memory, and closes it at the end, also
    when the browser goes away. Not a FileResponse: that one adds ETag, Last-Modified and partial answers."""

    def __init__(self, handle: BinaryIO, size: int, headers: dict[str, str]):
        super().__init__(_pdf_chunks(handle, size), media_type="application/pdf",
                         headers={**headers, "Content-Length": str(size)})
        self._handle = handle

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._handle.close()


def _log_missing_pdf(request: Request, report_id: int, why: str) -> None:
    """A report says it has a PDF and the file cannot be served: never silent. The folder is not written down."""
    try:
        log_activity(STEP_PDF, result_count=1, kept_count=0,
                     reason=f"report_id={report_id} | by {request.state.session.username}",
                     error=f"資料庫記錄這篇報告有已保存的 PDF，但檔案無法提供（{why}）",
                     engine=request.app.state.auth_log_engine)
    except Exception as exc:
        print(f"[api] PDF 的動態紀錄寫入失敗：{redact(f'{type(exc).__name__}: {exc}')}（report_id={report_id}）",
              file=sys.stderr)


def report_pdf(report_id: BoundedId, request: Request,
               download: Annotated[str | None, Query(description="1：下載（attachment）；不給：在瀏覽器開啟")] = None,
               ) -> Response:
    """The saved PDF of a report (login required). The file is found only through the sha256 stored for the
    report: nothing in the request names a file."""
    if request.query_params.getlist("download") not in ([], ["1"]):
        raise ApiError(422, "參數錯誤：download 只能是 1", code=INVALID)
    with Session(request.app.state.engine) as session:
        # below 1 there is no report; not asking also keeps huge negative numbers away from SQLite
        found = (session.execute(select(Report.title, Report.pdf_sha256).where(Report.id == report_id)).first()
                 if report_id >= 1 else None)
    if found is None:
        raise ApiError(404, "找不到這篇報告", code="report.not_found")
    title, sha256 = found
    if not is_pdf_sha256(sha256):
        raise ApiError(404, PDF_NOT_FOUND, code="report.pdf_not_found")
    try:
        handle, size = _open_saved_pdf(pdf_path(sha256), _pdf_max_bytes(request.app))
    except (OSError, ValueError) as exc:
        _log_missing_pdf(request, report_id, type(exc).__name__)
        raise ApiError(404, PDF_NOT_FOUND, code="report.pdf_not_found") from None
    return SavedPdfResponse(handle, size, {"Content-Disposition": pdf_disposition(report_id, title, download == "1"),
                                           "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


def default_keyword_loader(path=None):
    """Read the keyword workbook (or, for a .json path, the keywords.json of the server), re-reading only
    when the file changes."""
    path = path or KEYWORDS_PATH
    cache: dict = {}

    def load() -> KeywordConfig:
        mtime = os.stat(path).st_mtime
        if cache.get("mtime") != mtime:
            load = load_keyword_json if str(path).lower().endswith(".json") else load_keyword_config
            cache["config"], cache["mtime"] = load(path), mtime
        return cache["config"]
    return load


def register(app: FastAPI) -> None:
    app.state.keyword_loader = default_keyword_loader(app.state.settings.keywords_path)
    names_file = app.state.settings.topic_names_path       # read once, at start: a wrong file stops the app
    app.state.topic_names = None if names_file is None else read_topic_names(names_file)
    login = [Depends(require_session)]
    app.add_api_route("/api/reports", list_reports, methods=["GET"], tags=["reports"], dependencies=login)
    app.add_api_route("/api/reports/filters", report_filters, methods=["GET"], tags=["reports"],
                      dependencies=login)
    app.add_api_route("/api/reports/{report_id}", report_detail, methods=["GET"], tags=["reports"],
                      dependencies=login)
    app.state.pdf_max_bytes = None                         # read on first use
    app.add_api_route("/api/reports/{report_id}/pdf", report_pdf, methods=["GET"], tags=["reports"],
                      dependencies=login, response_class=Response)
