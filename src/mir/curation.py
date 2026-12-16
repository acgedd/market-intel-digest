"""The client's choices about reports (s21 挑選與歸類): adopt or reject, and classification.

Automatic classification lives in reports.library / reports.category and is never
changed here. What the client chose lives in report_curation; the effective value
is the client's if set, else the automatic one (an internal-only report is always
in Internal Insight). Every change also adds a curation_history row in the same
transaction.

No web framework here, so the newsletter step (s22) can use it too. The caller
owns the session and its transaction.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session, defer

from mir.coded import CodedError
from mir.db import (ACCESS_FORM_REQUIRED, ACCESS_UNKNOWN, BASIS_REPORT_PDF, CONTENT_FULL_REPORT, CONTENT_TYPES,
                    DECISION_ADOPTED, DECISION_REJECTED, DECISION_UNDECIDED, DECISIONS, INTERNAL_LIBRARY,
                    REPORT_ACCESS_VALUES, REPORT_UPLOAD_PROCESSING, STATUS_EXCLUDED, CurationHistory, NewsletterUse,
                    Report, ReportCuration, summary_is_from_saved_pdf, upload_in_progress)
from mir.settings import LIBRARIES, SHAREPOINT_SUBFOLDERS

FIELD_DECISION = "decision"
FIELD_LIBRARY = "library"
FIELD_CATEGORY = "category"
FIELD_CONTENT_TYPE = "content_type"          # full report A
FIELD_REPORT_ACCESS = "report_access"
FIELD_SKIP_DOWNLOAD = "skip_download"        # full report C: 不下載, yes or no; there is no automatic value
SKIP_TRUE = "true"                           # ... as curation_history writes it (not marked = NULL)
# what the client can classify, with the only values accepted
ALLOWED_VALUES = {FIELD_LIBRARY: LIBRARIES, FIELD_CATEGORY: SHAREPOINT_SUBFOLDERS,
                  FIELD_CONTENT_TYPE: CONTENT_TYPES, FIELD_REPORT_ACCESS: REPORT_ACCESS_VALUES}
PUBLIC_LIBRARY = "Public source"
HISTORY_LIMIT = 100


class ReportNotFound(LookupError):
    pass


class NotAllowed(CodedError, ValueError):
    """The report's state does not allow this change. The message is shown to the user."""


class AccessNeedsFullReport(CodedError, ValueError):
    """An access (取得方式) was asked for while the effective type is not Full Report. The API answers 422."""


@dataclass(frozen=True)
class FieldChange:
    field: str
    old: str | None           # stored user value; None = undecided / automatic
    new: str | None


@dataclass(frozen=True)
class Result:
    report: Report
    row: ReportCuration | None
    changes: tuple[FieldChange, ...]


def effective(user_value: str | None, auto_value: str | None) -> str | None:
    return user_value or auto_value


def effective_value(report: Report, field: str, user_value: str | None) -> str | None:
    """The library or category in use. An internal-only report is always in Internal Insight,
    whatever was stored before; the stored values are left as they are."""
    if field == FIELD_LIBRARY and report.internal_only:
        return INTERNAL_LIBRARY
    return effective(user_value, getattr(report, field))


def effective_column(field: str):
    """effective_value as SQL, for filtering. Needs report_curation outer joined to reports."""
    if field == FIELD_REPORT_ACCESS:
        return effective_access_column()
    value = func.coalesce(getattr(ReportCuration, f"user_{field}"), getattr(Report, field))
    if field == FIELD_LIBRARY:
        return case((Report.internal_only.is_(True), INTERNAL_LIBRARY), else_=value)
    return value


def effective_content_type(report: Report, row: ReportCuration | None) -> str | None:
    """The client's type, else the AI's; None = not judged."""
    return effective(row.user_content_type if row else None, report.content_type)


def effective_access(report: Report, row: ReportCuration | None) -> str | None:
    """How a Full Report can be obtained: the client's value, else the stored automatic one, else unknown.
    Only a Full Report has one; for any other type it is None (a stored client value is kept, not shown)."""
    if effective_content_type(report, row) != CONTENT_FULL_REPORT:
        return None
    return effective(row.user_report_access if row else None, report.report_access) or ACCESS_UNKNOWN


def effective_access_column():
    """effective_access as SQL (NULL unless the effective type is Full Report)."""
    return case((effective_column(FIELD_CONTENT_TYPE) == CONTENT_FULL_REPORT,
                 func.coalesce(ReportCuration.user_report_access, Report.report_access, ACCESS_UNKNOWN)),
                else_=None)


# What the saved summary of a report was written from, as the client is told (full report B)
SOURCE_REPORT_PDF = "report_pdf"      # the text of the saved PDF
SOURCE_WEB_INTRO = "web_intro"        # a Full Report whose summary was written from the web page or the snippet
SUMMARY_SOURCE_LABELS = {SOURCE_REPORT_PDF: "全文", SOURCE_WEB_INTRO: "僅網頁介紹"}


def summary_source(report: Report, row: ReportCuration | None) -> str | None:
    """"report_pdf": the saved summary was written from the PDF that is saved now. "web_intro": the type in use is
    Full Report, it has a summary, and that summary was not written from a PDF. None: everything else (News, Short
    Article, not judged, no summary yet; an internal upload: its summary is written from the uploaded file, there is
    no web page; a summary from an earlier PDF, until it is written again), shown as before. The one place this is
    decided, for the API, the export and the newsletter."""
    if report.source_type == "upload":
        return None
    if report.summary_basis == BASIS_REPORT_PDF:
        return SOURCE_REPORT_PDF if summary_is_from_saved_pdf(report) else None
    if report.summary and effective_content_type(report, row) == CONTENT_FULL_REPORT:
        return SOURCE_WEB_INTRO
    return None


def skip_download(row: ReportCuration | None) -> bool:
    """The client marked the report 不下載."""
    return bool(row is not None and row.skip_download)


def is_hidden(report: Report) -> bool:
    """Not on the dashboard by default (stage 2 decision 5): excluded, a near duplicate, or 內容不足."""
    return (report.status == STATUS_EXCLUDED or report.duplicate_of is not None
            or bool(report.content_insufficient))


def visible_condition():
    """not is_hidden, as SQL."""
    return and_(Report.status != STATUS_EXCLUDED, Report.duplicate_of.is_(None),
                or_(Report.content_insufficient.is_(None), Report.content_insufficient.is_(False)))


def download_pending(report: Report, row: ReportCuration | None) -> bool:
    """待下載 (full report C): a Full Report that asks for personal data, and the client still has to get the PDF. Not
    when there is a PDF already, one is being read, the client said 不下載 or 不採用, or the report is hidden."""
    return (effective_access(report, row) == ACCESS_FORM_REQUIRED
            and report.pdf_sha256 is None
            and not upload_in_progress(report)
            and not skip_download(row)
            and (row is None or row.decision != DECISION_REJECTED)
            and not is_hidden(report))


def download_pending_condition():
    """download_pending as SQL, for the filter and the count. Needs report_curation outer joined to reports."""
    return and_(effective_access_column() == ACCESS_FORM_REQUIRED,
                Report.pdf_sha256.is_(None),
                func.coalesce(Report.report_upload_status, "") != REPORT_UPLOAD_PROCESSING,
                func.coalesce(ReportCuration.skip_download, False).is_(False),
                func.coalesce(ReportCuration.decision, "") != DECISION_REJECTED,
                visible_condition())


def in_order_of_use():
    """Sort keys for work on old reports that cannot all be done at once: what the client adopted and has not sent in
    a newsletter yet, then the other adopted ones, then the rest; the newest first in each group. The query must
    outer-join ReportCuration and NewsletterUse."""
    adopted = ReportCuration.decision == DECISION_ADOPTED
    used = NewsletterUse.report_id.is_not(None) & NewsletterUse.returned_at.is_(None)
    return case((adopted & ~used, 0), (adopted, 1), else_=2), Report.created_at.desc(), Report.id.desc()


def full_report_first():
    """Sort key: effective Full Reports first (0), everything else after (1)."""
    return case((effective_column(FIELD_CONTENT_TYPE) == CONTENT_FULL_REPORT, 0), else_=1)


def load(session: Session, report_id: int) -> tuple[Report, ReportCuration | None]:
    """One report (without its full text) and its curation row, if any."""
    report = session.get(Report, report_id, options=[defer(Report.extracted_text), defer(Report.report_text)])
    if report is None:
        raise ReportNotFound(report_id)
    return report, session.get(ReportCuration, report_id)


def history(session: Session, report_id: int, limit: int = HISTORY_LIMIT) -> list[CurationHistory]:
    """Newest first."""
    return list(session.scalars(select(CurationHistory).where(CurationHistory.report_id == report_id)
                                .order_by(CurationHistory.id.desc()).limit(limit)))


def _record(session: Session, report_id: int, changes: list[FieldChange], user: str, now: datetime) -> None:
    session.add_all(CurationHistory(report_id=report_id, field=c.field, old_value=c.old, new_value=c.new,
                                    changed_by=user, changed_at=now) for c in changes)


def _row_for_change(session: Session, report_id: int, row: ReportCuration | None) -> ReportCuration:
    if row is None:
        row = ReportCuration(report_id=report_id)
        session.add(row)
    return row


def set_decision(session: Session, report_id: int, decision: str, user: str, now: datetime) -> Result:
    """adopted / rejected / undecided. The same value again changes nothing. reports is not touched."""
    if decision not in DECISIONS:
        raise ValueError(f"decision 只能是 {' / '.join(DECISIONS)}")
    report, row = load(session, report_id)
    if decision == DECISION_ADOPTED and report.status == STATUS_EXCLUDED:
        raise NotAllowed("這篇已被系統排除，不能採用", code="curate.excluded_cannot_adopt")
    old = row.decision if row else None
    new = None if decision == DECISION_UNDECIDED else decision
    if old == new:
        return Result(report, row, ())
    row = _row_for_change(session, report_id, row)
    row.decision, row.decided_by, row.decided_at, row.updated_at = new, user, now, now
    change = FieldChange(FIELD_DECISION, old, new)
    _record(session, report_id, [change], user, now)
    return Result(report, row, (change,))


def set_classification(session: Session, report_id: int, values: Mapping[str, str | bool | None], user: str,
                       now: datetime) -> Result:
    """Set or revert the client's classification. In `values` a string sets that field, None goes
    back to the automatic value, and a field that is absent stays as it is. A value equal to the
    automatic one is still stored: the client confirmed it. skip_download is True or False. reports is not touched."""
    for field, value in values.items():
        if field == FIELD_SKIP_DOWNLOAD:
            if not isinstance(value, bool):
                raise ValueError(f"{field} 只能是 true 或 false")
            continue
        if field not in ALLOWED_VALUES or (value is not None and value not in ALLOWED_VALUES[field]):
            raise ValueError(f"分類欄位或值不在允許清單：{field}={value!r}")
    report, row = load(session, report_id)
    changes = []
    for field in ALLOWED_VALUES:                      # fixed order, whatever order the request used
        if field not in values:
            continue
        old = getattr(row, f"user_{field}") if row else None
        if old != values[field]:
            changes.append(FieldChange(field, old, values[field]))
    if FIELD_SKIP_DOWNLOAD in values and values[FIELD_SKIP_DOWNLOAD] != skip_download(row):
        marked = values[FIELD_SKIP_DOWNLOAD]
        changes.append(FieldChange(FIELD_SKIP_DOWNLOAD, None if marked else SKIP_TRUE, SKIP_TRUE if marked else None))
    # an access only exists for a Full Report: judged on the type as it will be after this same request
    new_access = values.get(FIELD_REPORT_ACCESS)
    if new_access is not None:
        new_type = (values[FIELD_CONTENT_TYPE] if FIELD_CONTENT_TYPE in values
                    else (row.user_content_type if row else None)) or report.content_type
        if new_type != CONTENT_FULL_REPORT:
            raise AccessNeedsFullReport("只有 Full Report 才能設定取得方式，請先把類型改成 Full Report",
                                        code="curate.access_needs_full_report")
    # going back to automatic is always safe: effective_value keeps it in Internal Insight
    if report.internal_only and values.get(FIELD_LIBRARY) == PUBLIC_LIBRARY:
        raise NotAllowed("這是僅限內部使用的文件，不能移到 Public source", code="curate.internal_only")
    if not changes:
        return Result(report, row, ())
    row = _row_for_change(session, report_id, row)
    for change in changes:
        if change.field == FIELD_SKIP_DOWNLOAD:
            row.skip_download = change.new == SKIP_TRUE
        else:
            setattr(row, f"user_{change.field}", change.new)
    row.updated_at = now
    _record(session, report_id, changes, user, now)
    return Result(report, row, tuple(changes))


def adopted_report_ids(session: Session) -> list[int]:
    """What the client adopted. The newsletter must also check quality.newsletter_eligible()."""
    return list(session.scalars(select(ReportCuration.report_id)
                                .where(ReportCuration.decision == DECISION_ADOPTED)
                                .order_by(ReportCuration.report_id)))
