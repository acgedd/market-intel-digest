"""SQLite storage: reports and activity_log.

activity_log follows the project rule: every pipeline step writes one row
with time, step, keyword ID, source, result count, reason, tokens, error.
It also stores kept_count and cost_usd because the dashboard (roadmap
section 7) shows "found vs kept" and spending.

All timestamps are stored in UTC.

Usage from other modules:

    from mir.db import init_db, log_activity, new_run_id

    init_db()
    run_id = new_run_id()
    log_activity("search", run_id=run_id, keyword_id="MT-01",
                 source="tavily", result_count=12)
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    create_engine,
    event,
    insert,
    inspect,
    select,
    text,
)
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

PROJECT_ROOT = Path(__file__).resolve().parents[2]
INTERNAL_LIBRARY = "Internal Insight"   # the only library an internal_only report (s20 upload) may be filed in
DEFAULT_DB_URL = f"sqlite:///{(PROJECT_ROOT / 'mir.db').as_posix()}"

STATUS_OK = "ok"
STATUS_ERROR = "error"

# Report lifecycle. "excluded" = dropped by a rule (reason in status_reason);
# the row is kept for the record but hidden from the dashboard by default.
REPORT_STATUSES = ("new", "excluded", "filtered_out", "summarized", "selected", "rejected")
STATUS_EXCLUDED = "excluded"

# Result of the extract step (reports.extract_status)
EXTRACT_OK = "ok"                  # full text stored
EXTRACT_RESTRICTED = "restricted"  # paid / restricted site, or HTTP 401/402: link + snippet only
EXTRACT_BLOCKED = "blocked"        # robots.txt disallows, or HTTP 403
EXTRACT_FAILED = "failed"          # anything else; reason in extract_error
EXTRACT_STATUSES = (EXTRACT_OK, EXTRACT_RESTRICTED, EXTRACT_BLOCKED, EXTRACT_FAILED)

# Result of the date check (reports.date_status)
DATE_OK = "ok"
DATE_UNKNOWN = "unknown"   # 日期不明: kept, later steps and the client decide
DATE_TOO_OLD = "too_old"
DATE_STATUSES = (DATE_OK, DATE_UNKNOWN, DATE_TOO_OLD)

# Relevance filter (reports.relevance_level, reports.filter_basis)
RELEVANCE_LEVELS = ("高", "中", "低", "無關")
# Full report A: what kind of page it is (the AI's call, the client may change it) and, for a Full Report only,
# how the full report can be obtained (written by parts B and C; part A only lets the client set it)
CONTENT_TYPES = ("full_report", "news", "short_article")
CONTENT_FULL_REPORT = "full_report"
REPORT_ACCESS_VALUES = ("free", "form_required", "paid", "failed", "unknown")
ACCESS_UNKNOWN = "unknown"
ACCESS_FORM_REQUIRED = "form_required"
BASIS_FULL_TEXT = "full_text"        # first N chars of the extracted text
BASIS_SNIPPET_ONLY = "snippet_only"  # 只有摘要: search snippet only (paid, blocked or failed page)
BASIS_REPORT_PDF = "report_pdf"      # full report B: the text of the saved PDF (reports.report_text)
STATUS_FILTERED_OUT = "filtered_out"
# Full report C: where the saved PDF came from (reports.pdf_source), and how far the PDF the client uploaded to a
# report has been read (reports.report_upload_status; NULL = never uploaded one)
PDF_SOURCE_DOWNLOAD = "download"     # the full-report step (fullreport.py)
PDF_SOURCE_UPLOAD = "upload"         # the client got it by registering and uploaded it: no automatic step replaces it
REPORT_UPLOAD_PROCESSING = "processing"
REPORT_UPLOAD_DONE = "done"
REPORT_UPLOAD_FAILED = "failed"      # the reason is in reports.report_error

# Summary step (reports.summary_check)
STATUS_SUMMARIZED = "summarized"
CHECK_OK = "ok"
CHECK_NEEDS_REVIEW = "needs_review"   # 需人工確認: numbers still not found after one rewrite

# The client's choice on the 挑選與歸類 page (s21). Stored in report_curation, never in
# reports.status: the quality check, summary step and newsletter rule rely on status.
DECISION_ADOPTED = "adopted"       # 採用
DECISION_REJECTED = "rejected"     # 不採用
DECISION_UNDECIDED = "undecided"   # 未決定: stored as NULL
DECISIONS = (DECISION_ADOPTED, DECISION_REJECTED, DECISION_UNDECIDED)

# Strings that look like API keys are masked before they reach the log.
_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"tvly-[A-Za-z0-9_\-]+"),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)\S+"),
    re.compile(r"(?i)(authorization:\s*bearer\s+)\S+"),
]


# Full report B: a saved PDF is named by the sha256 of its bytes. Only this shape ever becomes a file name.
_PDF_SHA256 = re.compile(r"[0-9a-f]{64}")


def is_pdf_sha256(value: object) -> bool:
    """True for exactly 64 characters of 0-9a-f (the whole string: no upper case, no newline, no path)."""
    return isinstance(value, str) and _PDF_SHA256.fullmatch(value) is not None


def _utcnow() -> datetime:
    return datetime.now(UTC)


def redact(text: str | None) -> str | None:
    """Mask anything that looks like an API key."""
    if text is None:
        return None
    for pattern in _SECRET_PATTERNS:
        if pattern.groups:
            text = pattern.sub(lambda m: m.group(1) + "***", text)
        else:
            text = pattern.sub("***", text)
    return text


def params_json(params: dict | None) -> str | None:
    """reason_params as JSON text with key-like strings masked (None stays None)."""
    if not params:
        return None
    return json.dumps(mask_json_values(params), ensure_ascii=False, default=str)


def mask_json_values(value):
    """Key-like text is masked in each string value, before the JSON text is made (a mask over the dumped text
    could cut across a quote or an escape and break the JSON)."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {redact(str(k)): mask_json_values(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_json_values(v) for v in value]
    return value


class Base(DeclarativeBase):
    pass


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(String(2048), unique=True, index=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    title: Mapped[str | None] = mapped_column(String(1024))
    publisher: Mapped[str | None] = mapped_column(String(256))
    published_at: Mapped[date | None] = mapped_column(Date)
    source_domain: Mapped[str | None] = mapped_column(String(256), index=True)
    source_type: Mapped[str | None] = mapped_column(String(32))  # tavily / rss / upload
    keyword_id: Mapped[str | None] = mapped_column(String(32), index=True)

    snippet: Mapped[str | None] = mapped_column(Text)            # short excerpt from the search API
    # Null for paid / restricted content: only link + summary are kept.
    extracted_text: Mapped[str | None] = mapped_column(Text)

    relevance_score: Mapped[float | None] = mapped_column(Float)
    relevance_reason: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(64))      # Market Trend / Competitors / Technology
    subcategory: Mapped[str | None] = mapped_column(String(128))
    library: Mapped[str | None] = mapped_column(String(64))       # Public source / Internal Insight
    internal_only: Mapped[bool] = mapped_column(Boolean, default=False)

    # Extract step
    final_url: Mapped[str | None] = mapped_column(String(2048))      # after redirects
    extract_status: Mapped[str | None] = mapped_column(String(16), index=True)
    extract_error: Mapped[str | None] = mapped_column(Text)          # reason when not "ok"
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime)  # UTC, when attempted
    extract_retries: Mapped[int | None] = mapped_column(Integer)     # s23: retries made after the first failure
    extract_gave_up: Mapped[bool | None] = mapped_column(Boolean)    # s23: true = permanent failure, no more retries

    date_status: Mapped[str | None] = mapped_column(String(16))      # ok / unknown / too_old

    # Relevance filter (Haiku). relevance_reason / relevance_score above hold the reason and 0-1 score.
    relevance_level: Mapped[str | None] = mapped_column(String(8), index=True)  # 高 / 中 / 低 / 無關
    topic_ids: Mapped[str | None] = mapped_column(String(256))       # comma separated, e.g. MT-01,TE-02
    product_lines: Mapped[str | None] = mapped_column(String(128))   # comma separated codes, e.g. SW,RT
    report_type: Mapped[str | None] = mapped_column(String(16))      # 研究報告 / 新聞稿 / 產品頁
    # Full report A: the AI's content type (full_report / news / short_article; NULL = not judged) and how
    # the full report can be obtained (free / form_required / paid / failed / unknown; part A never writes it)
    content_type: Mapped[str | None] = mapped_column(String(16))
    report_access: Mapped[str | None] = mapped_column(String(16))
    filter_basis: Mapped[str | None] = mapped_column(String(16))     # full_text / snippet_only
    # Full report B: what the extract step saw on the page, and what the full-report step (fullreport.py) got.
    # report_links: JSON list of {"url", "text", "kind": "pdf" | "page"}, "[]" = looked at and none, NULL = never
    # looked at. form_fields: JSON {"signals", "fields", "cta"} of a form on the page, or NULL.
    report_links: Mapped[str | None] = mapped_column(Text)
    form_fields: Mapped[str | None] = mapped_column(Text)
    access_evidence: Mapped[str | None] = mapped_column(Text)        # one sentence: why report_access has its value
    report_error: Mapped[str | None] = mapped_column(Text)           # why the full report was not obtained or not read
    report_retries: Mapped[int | None] = mapped_column(Integer)      # further tries after a failure worth another one
    pdf_url: Mapped[str | None] = mapped_column(Text)                # where the saved PDF came from (final URL)
    pdf_sha256: Mapped[str | None] = mapped_column(String(64))       # the file is <MIR_PDF_DIR>/<pdf_sha256>.pdf
    pdf_bytes: Mapped[int | None] = mapped_column(Integer)
    pdf_pages: Mapped[int | None] = mapped_column(Integer)
    pdf_source: Mapped[str | None] = mapped_column(String(16))       # download / upload
    pdf_fetched_at: Mapped[datetime | None] = mapped_column(DateTime)   # UTC
    report_text: Mapped[str | None] = mapped_column(Text)            # text of the whole PDF; never cut, not in the API
    report_text_used_chars: Mapped[int | None] = mapped_column(Integer)   # characters of it the saved summary read
    # pdf_sha256 of the PDF a report_pdf summary was written from. NULL: not recorded (a web summary, or one written
    # before this column existed); a report_pdf summary without it counts as written from the saved PDF
    summary_pdf_sha256: Mapped[str | None] = mapped_column(String(64))
    pdf_title: Mapped[str | None] = mapped_column(Text)              # the title stored inside the PDF
    pdf_link_text: Mapped[str | None] = mapped_column(Text)          # text of the link it was downloaded with
    # pdf_sha256 of the downloaded PDF that was found to be the report itself (identity.py, or the report's own
    # address). NULL or another value: not checked yet
    pdf_checked_sha256: Mapped[str | None] = mapped_column(String(64))
    # downloads that turned out not to be the report: JSON {"files": [{"sha256", "url", "reason"}], "search_again"}
    pdf_refused: Mapped[str | None] = mapped_column(Text)
    full_text_tries: Mapped[int | None] = mapped_column(Integer)     # failed tries to write the summary again from this PDF
    # Full report C: the page the form is on (written with access form_required), and the last PDF the client uploaded
    form_page_url: Mapped[str | None] = mapped_column(Text)
    report_upload_status: Mapped[str | None] = mapped_column(String(16))   # processing / done / failed
    report_processing_started_at: Mapped[datetime | None] = mapped_column(DateTime)    # UTC; when it last became "processing"
    filter_prompt_version: Mapped[str | None] = mapped_column(String(32))
    filtered_at: Mapped[datetime | None] = mapped_column(DateTime)   # UTC
    filter_error: Mapped[str | None] = mapped_column(Text)           # last failure; cleared on success

    # Summary (Sonnet). summary / category / subcategory / library above hold the main results.
    key_points: Mapped[str | None] = mapped_column(Text)        # JSON list of strings
    cited_numbers: Mapped[str | None] = mapped_column(Text)     # JSON list of {"number", "quote"}
    readers: Mapped[str | None] = mapped_column(Text)           # JSON list of {"reader", "reason"}
    category_note: Mapped[str | None] = mapped_column(String(64))       # e.g. 待確認 Q3
    summary_basis: Mapped[str | None] = mapped_column(String(16))       # full_text / snippet_only / report_pdf
    summary_check: Mapped[str | None] = mapped_column(String(16), index=True)  # ok / needs_review
    summary_check_note: Mapped[str | None] = mapped_column(Text)        # numbers not found in the source
    summary_prompt_version: Mapped[str | None] = mapped_column(String(32))
    summarized_at: Mapped[datetime | None] = mapped_column(DateTime)    # UTC
    summary_error: Mapped[str | None] = mapped_column(Text)             # last failure; cleared on success
    key_numbers: Mapped[str | None] = mapped_column(Text)   # JSON list of {"type", "value", "quote"}; newsletter uses this

    # Quality checks (plain code, quality.py). Reports are never deleted.
    duplicate_of: Mapped[int | None] = mapped_column(Integer, index=True)  # kept report of a near-duplicate group
    duplicate_reason: Mapped[str | None] = mapped_column(Text)
    content_insufficient: Mapped[bool | None] = mapped_column(Boolean)    # 內容不足: snippet only, no key data, short
    primary_reader: Mapped[str | None] = mapped_column(Text)        # summarize_v3: the one reader scored 3 to lead with
    reader_reason_flag: Mapped[str | None] = mapped_column(Text)    # banned phrase left in a reader reason after rewrite
    summary_pending: Mapped[bool | None] = mapped_column(Boolean)   # 待摘要: 高/中 left out of a sampled summary run
    # s20 upload (internal purchase). All nullable; only source_type == "upload" reports use them.
    license_scope: Mapped[str | None] = mapped_column(Text)
    sharepoint_url: Mapped[str | None] = mapped_column(String(2048))
    upload_status: Mapped[str | None] = mapped_column(String(16), index=True)   # processing / done / failed
    upload_error: Mapped[str | None] = mapped_column(Text)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)  # UTC
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime)    # UTC; last time upload_status became "processing"

    # English version (summarize_en.py), written on demand from the report page. Cleared when the
    # Chinese summary is redone. readers_en: JSON list of {"reader", "reason"} (same readers as readers).
    summary_en: Mapped[str | None] = mapped_column(Text)
    key_points_en: Mapped[str | None] = mapped_column(Text)        # JSON list of strings
    readers_en: Mapped[str | None] = mapped_column(Text)
    summary_en_check: Mapped[str | None] = mapped_column(String(16))   # ok / needs_review
    summary_en_check_note: Mapped[str | None] = mapped_column(Text)    # numbers not found in the source
    summary_en_prompt_version: Mapped[str | None] = mapped_column(String(32))
    summary_en_at: Mapped[datetime | None] = mapped_column(DateTime)   # UTC

    status: Mapped[str] = mapped_column(String(32), default="new", index=True)
    status_reason: Mapped[str | None] = mapped_column(Text)          # why excluded / filtered out
    run_id: Mapped[str | None] = mapped_column(String(32), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)


def has_pdf(report: Report) -> bool:
    """A PDF of this report is saved (its stored name has the right shape; anything else counts as no PDF)."""
    return is_pdf_sha256(report.pdf_sha256)


def summary_is_from_saved_pdf(report: Report) -> bool:
    """The saved summary was written from the PDF that is saved now. False for a summary from the web page, and for
    one written from an earlier PDF that has been replaced since."""
    return (report.summary_basis == BASIS_REPORT_PDF
            and report.summary_pdf_sha256 in (None, report.pdf_sha256))


def upload_in_progress(report: Report) -> bool:
    """A child process is reading the PDF the client uploaded to this report: no other step writes its summary."""
    return report.report_upload_status == REPORT_UPLOAD_PROCESSING


class ActivityLog(Base):
    __tablename__ = "activity_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)  # 時間
    run_id: Mapped[str | None] = mapped_column(String(32), index=True)
    step: Mapped[str] = mapped_column(String(64))                     # 步驟
    keyword_id: Mapped[str | None] = mapped_column(String(32))        # 關鍵字 ID
    source: Mapped[str | None] = mapped_column(String(256))           # 來源
    result_count: Mapped[int | None] = mapped_column(Integer)         # 結果數量（找到）
    kept_count: Mapped[int | None] = mapped_column(Integer)           # 留下
    reason: Mapped[str | None] = mapped_column(Text)                  # 原因
    input_tokens: Mapped[int | None] = mapped_column(Integer)         # tokens
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cache_read_tokens: Mapped[int | None] = mapped_column(Integer)    # prompt-cache hits (part of input_tokens)
    cache_write_tokens: Mapped[int | None] = mapped_column(Integer)   # written to the cache (part of input_tokens)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), default=STATUS_OK, index=True)
    error: Mapped[str | None] = mapped_column(Text)                   # 錯誤
    # i18n: a code for `reason` and its display values (JSON text, an object), so the dashboard can translate it
    reason_code: Mapped[str | None] = mapped_column(String(64))
    reason_params: Mapped[str | None] = mapped_column(Text)


# ---------- curation (s21) ----------
# Separate tables, so the pipeline (which only writes `reports`) can never overwrite
# what the client chose, and the automatic classification is always kept.
# Columns added later must be nullable (see _add_missing_columns).

class ReportCuration(Base):
    """At most one row per report. No row = undecided, no user classification."""
    __tablename__ = "report_curation"

    report_id: Mapped[int] = mapped_column(Integer, ForeignKey("reports.id"), primary_key=True)
    decision: Mapped[str | None] = mapped_column(String(16))        # adopted / rejected; NULL = undecided
    user_library: Mapped[str | None] = mapped_column(String(64))    # NULL = use reports.library
    user_category: Mapped[str | None] = mapped_column(String(64))   # NULL = use reports.category
    user_content_type: Mapped[str | None] = mapped_column(String(16))   # NULL = use reports.content_type
    user_report_access: Mapped[str | None] = mapped_column(String(16))  # NULL = use reports.report_access
    skip_download: Mapped[bool | None] = mapped_column(Boolean)      # true = 不下載; NULL or false = not marked
    decided_by: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)   # UTC
    updated_at: Mapped[datetime | None] = mapped_column(DateTime)   # UTC


class CurationHistory(Base):
    """Audit trail: rows are only added, never changed or deleted."""
    __tablename__ = "curation_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(Integer, ForeignKey("reports.id"), index=True)
    field: Mapped[str] = mapped_column(String(16))                  # decision / library / category / content_type / report_access / skip_download
    old_value: Mapped[str | None] = mapped_column(String(64))       # user value; NULL = undecided / automatic
    new_value: Mapped[str | None] = mapped_column(String(64))
    changed_by: Mapped[str] = mapped_column(String(200))
    changed_at: Mapped[datetime] = mapped_column(DateTime)          # UTC


# ---------- newsletter (s22) ----------
# One row per reader (業務 / 研發 / PM / 主管): the newsletter written for that reader and the client's edit.

class NewsletterDraft(Base):
    __tablename__ = "newsletter_drafts"

    reader: Mapped[str] = mapped_column(String(16), primary_key=True)
    report_ids: Mapped[list] = mapped_column(JSON)                 # report ids the newsletter was written for, in order
    ai_markdown: Mapped[str] = mapped_column(Text)                 # what the AI (and code) produced
    markdown: Mapped[str] = mapped_column(Text)                    # what the client sees; differs after an edit
    check: Mapped[str] = mapped_column(String(16))                 # ok / needs_review
    check_note: Mapped[str | None] = mapped_column(Text)           # why needs_review
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    cost_usd: Mapped[float | None] = mapped_column(Float)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime)   # UTC
    generated_by: Mapped[str | None] = mapped_column(String(200))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime)     # UTC, with milliseconds (conflict check)
    updated_by: Mapped[str | None] = mapped_column(String(200))


class NewsletterUse(Base):
    """One row per report that went into a saved newsletter ("已用於電子報"). docs/planning/newsletter_used_plan.md.
    used_on / week_start are Taiwan dates (week_start = the Monday of that week); used_at and returned_at are UTC.
    returned_at set = the client added the report back; a later generate clears it again."""
    __tablename__ = "newsletter_use"

    report_id: Mapped[int] = mapped_column(Integer, ForeignKey("reports.id"), primary_key=True)
    used_on: Mapped[date] = mapped_column(Date)
    week_start: Mapped[date] = mapped_column(Date)
    used_at: Mapped[datetime] = mapped_column(DateTime)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime)
    returned_by: Mapped[str | None] = mapped_column(String(200))


# ---------- settings and schedule (s23) ----------

RUN_SETTINGS_KEY = "run"      # the one app_settings row today


class AppSetting(Base):
    """Settings the settings page saves. Only one row today: key "run" (schedule, limits, topic switches).
    No row = the defaults in config/schedule.toml."""
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)   # UTC, milliseconds (conflict check)
    updated_by: Mapped[str | None] = mapped_column(String(200))


class ScheduledRun(Base):
    """One collection run started by the schedule or by the 立即執行一次 button."""
    __tablename__ = "scheduled_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trigger: Mapped[str] = mapped_column(String(16))                 # schedule / manual
    slot: Mapped[datetime | None] = mapped_column(DateTime, index=True)   # scheduled time (UTC); NULL for manual
    status: Mapped[str] = mapped_column(String(16), index=True)      # running / ok / error / interrupted / skipped (slot not run: busy or monthly cap)
    run_id: Mapped[str | None] = mapped_column(String(32))           # the pipeline run_id used in activity_log
    pid: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    message: Mapped[str | None] = mapped_column(Text)                # summary or the error
    requested_by: Mapped[str | None] = mapped_column(String(200))


# ---------- engine ----------

_engines: dict[str, Engine] = {}


def _resolve_url(url: str | None) -> str:
    if url is None:
        load_dotenv(PROJECT_ROOT / ".env")
        url = os.getenv("DATABASE_URL") or DEFAULT_DB_URL
    parsed = make_url(url)
    if not parsed.drivername.startswith("sqlite"):
        return url
    if parsed.database in (None, "", ":memory:"):
        return url
    # Relative SQLite paths are relative to the project root, not the cwd.
    # Build the string by hand: render_as_string() would encode "C:" as "C%3A".
    db_path = Path(parsed.database)
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path
    return f"{parsed.drivername}:///{db_path.as_posix()}"


def get_engine(url: str | None = None) -> Engine:
    """Return a cached engine. Default: DATABASE_URL in .env, else <project>/mir.db."""
    resolved = _resolve_url(url)
    if resolved not in _engines:
        engine = create_engine(resolved)
        if engine.dialect.name == "sqlite":
            @event.listens_for(engine, "connect")
            def _sqlite_pragmas(dbapi_conn, _record):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")  # dashboard can read while pipeline writes
                cur.execute("PRAGMA foreign_keys=ON")
                cur.close()
        _engines[resolved] = engine
    return _engines[resolved]


def init_db(engine: Engine | None = None) -> Engine:
    """Create tables if they do not exist, and add columns added since. Safe to call many times.
    If this run creates newsletter_use (an older database), the reports of the saved newsletters are marked as used
    in the same transaction, so the table is never left empty for a migrate that would then skip it."""
    engine = engine or get_engine()
    with engine.begin() as conn:
        tables = set(inspect(conn).get_table_names())
        Base.metadata.create_all(conn)
        add_missing_columns(conn)
        notes = backfill_newsletter_use_if_new(conn, tables)
    for note in notes:
        print(f"[db] {note}", file=sys.stderr)       # never silent (hard rule 8)
    return engine


TAIWAN = timezone(timedelta(hours=8))      # Taiwan dates (no DST); stored times stay UTC
MAX_INT64 = 2**63 - 1


def backfill_newsletter_use_if_new(conn: Connection, tables_before: set[str]) -> list[str]:
    """Run backfill_newsletter_use only when newsletter_use did not exist before this run's create_all.
    Returns notes about what was skipped (empty = nothing to say)."""
    if NewsletterUse.__tablename__ in tables_before or NewsletterDraft.__tablename__ not in tables_before:
        return []
    return backfill_newsletter_use(conn)


def backfill_newsletter_use(conn: Connection) -> list[str]:
    """Newsletter-used (NU-20): every report in a saved newsletter counts as used. used_on is the Taiwan date of that
    newsletter's generated_at (the newest one wins when a report is in several); a report that no longer exists and a
    newsletter never generated add nothing. Reports that already have a row are left alone (safe to run twice).
    A newsletter whose report_ids is not a list, and an id that is not an integer from 1 to 2**63-1, are skipped
    and counted in the returned notes: the upgrade does not fail, and says so."""
    drafts, uses, reports = NewsletterDraft.__table__, NewsletterUse.__table__, Report.__table__
    newest: dict[int, datetime] = {}
    bad_drafts = bad_ids = 0
    for report_ids, generated_at in conn.execute(select(drafts.c.report_ids, drafts.c.generated_at)):
        if not isinstance(report_ids, list):
            bad_drafts += 1
            continue
        if generated_at is None:
            continue
        for rid in report_ids:
            if not isinstance(rid, int) or isinstance(rid, bool) or not 1 <= rid <= MAX_INT64:
                bad_ids += 1
            elif rid not in newest or generated_at > newest[rid]:
                newest[rid] = generated_at
    notes = []
    if bad_drafts:
        notes.append(f"已用於電子報的補標記：略過 {bad_drafts} 份格式不對的電子報（report_ids 不是清單）")
    if bad_ids:
        notes.append(f"已用於電子報的補標記：略過 {bad_ids} 個不合格的報告編號")
    if newest:
        ids = list(newest)
        existing = set(conn.scalars(select(reports.c.id).where(reports.c.id.in_(ids))))
        marked = set(conn.scalars(select(uses.c.report_id).where(uses.c.report_id.in_(ids))))
        rows = []
        for rid, generated_at in sorted(newest.items()):
            if rid not in existing or rid in marked:
                continue
            used_on = generated_at.replace(tzinfo=UTC).astimezone(TAIWAN).date()
            rows.append({"report_id": rid, "used_on": used_on,
                         "week_start": used_on - timedelta(days=used_on.weekday()), "used_at": generated_at,
                         "returned_at": None, "returned_by": None})
        if rows:
            conn.execute(insert(uses), rows)
    return notes


def add_missing_columns(conn: Connection) -> None:
    """create_all() never alters existing tables; add new nullable columns by hand."""
    insp = inspect(conn)
    for table in Base.metadata.sorted_tables:
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in existing:
                continue
            if not col.nullable:
                raise RuntimeError(f"{table.name}.{col.name} 是必填欄位，無法自動新增，需要手動遷移")
            col_type = col.type.compile(conn.dialect)
            conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type}'))


def lock_for_writing(session: Session) -> None:
    """Take SQLite's write lock now, before anything is read. A plain session locks only at its first UPDATE, so what
    it read before that may be out of date by the time it writes. Call it first in a short read-then-write transaction,
    and do not call log_activity inside (its own connection would wait for this lock)."""
    conn = session.connection()
    if conn.dialect.name == "sqlite" and not conn.connection.dbapi_connection.in_transaction:
        conn.exec_driver_sql("BEGIN IMMEDIATE")        # constant SQL, no input


LOCK_TRIES = 6
LOCK_WAIT_SECONDS = 1.0


def when_not_locked(work):
    """Run work() (one whole transaction) and return its result; try again a few times while another process holds the
    write lock longer than the busy timeout. For results that cost money or must be recorded."""
    for attempt in range(1, LOCK_TRIES + 1):
        try:
            return work()
        except OperationalError as exc:
            message = str(exc.orig)
            if attempt == LOCK_TRIES or not ("locked" in message or "busy" in message):
                raise
            time.sleep(LOCK_WAIT_SECONDS)


def new_run_id() -> str:
    return uuid.uuid4().hex


# ---------- activity log ----------

def _check_count(name: str, value: int | None) -> None:
    if value is not None and (not isinstance(value, int) or value < 0):
        raise ValueError(f"{name} 必須是 0 以上的整數，目前是 {value!r}")


def log_activity(
    step: str,
    *,
    run_id: str | None = None,
    keyword_id: str | None = None,
    source: str | None = None,
    result_count: int | None = None,
    kept_count: int | None = None,
    reason: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cache_read_tokens: int | None = None,
    cache_write_tokens: int | None = None,
    cost_usd: float | None = None,
    error: str | BaseException | None = None,
    reason_code: str | None = None,
    reason_params: dict | None = None,
    engine: Engine | None = None,
) -> int:
    """Write one activity_log row and return its id.

    Pass `error` (a message or the exception itself) when the step failed;
    status becomes "error". Key-like strings in reason/error are masked.
    `reason_code` / `reason_params` (i18n): a dotted code for `reason` and a flat object of display
    values (numbers, limits, counts; never a path, a URL or an error text). Stored next to `reason`;
    key-like strings in the params are masked too.
    If the write itself fails, the exception is printed to stderr and
    re-raised so the failure is never silent.
    """
    if not step or not step.strip():
        raise ValueError("step 不能是空的")
    for name, value in (("result_count", result_count), ("kept_count", kept_count),
                        ("input_tokens", input_tokens), ("output_tokens", output_tokens),
                        ("cache_read_tokens", cache_read_tokens), ("cache_write_tokens", cache_write_tokens)):
        _check_count(name, value)
    if cost_usd is not None and cost_usd < 0:
        raise ValueError(f"cost_usd 不能是負數，目前是 {cost_usd!r}")

    if isinstance(error, BaseException):
        error = f"{type(error).__name__}: {error}"

    row = ActivityLog(
        run_id=run_id,
        step=step.strip(),
        keyword_id=keyword_id,
        source=source,
        result_count=result_count,
        kept_count=kept_count,
        reason=redact(reason),
        reason_code=reason_code,
        reason_params=params_json(reason_params),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
        cost_usd=cost_usd,
        status=STATUS_ERROR if error else STATUS_OK,
        error=redact(error),
    )
    engine = engine or get_engine()
    try:
        with Session(engine) as session, session.begin():
            session.add(row)
            session.flush()
            return row.id
    except Exception as exc:
        print(f"[activity_log] 寫入失敗（step={step}）：{type(exc).__name__}: {redact(str(exc))}",
              file=sys.stderr)
        raise


def list_reports(*, include_excluded: bool = False, status: str | None = None,
                 limit: int | None = None, engine: Engine | None = None) -> list[Report]:
    """Newest first. Excluded reports are hidden unless include_excluded=True
    (the dashboard default); they stay in the table for the record."""
    engine = engine or get_engine()
    stmt = select(Report).order_by(Report.id.desc())
    if status:
        stmt = stmt.where(Report.status == status)
    elif not include_excluded:
        stmt = stmt.where(Report.status != STATUS_EXCLUDED)
    if limit:
        stmt = stmt.limit(limit)
    with Session(engine, expire_on_commit=False) as session:
        return list(session.scalars(stmt))


def recent_activity(limit: int = 100, run_id: str | None = None,
                    engine: Engine | None = None) -> list[ActivityLog]:
    """Newest first. Used by tests now and by the dashboard later."""
    engine = engine or get_engine()
    stmt = select(ActivityLog).order_by(ActivityLog.id.desc()).limit(limit)
    if run_id:
        stmt = stmt.where(ActivityLog.run_id == run_id)
    with Session(engine, expire_on_commit=False) as session:
        return list(session.scalars(stmt))
