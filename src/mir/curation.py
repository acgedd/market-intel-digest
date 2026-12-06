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

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, defer

from mir.coded import CodedError
from mir.db import (DECISION_ADOPTED, DECISION_UNDECIDED, DECISIONS, INTERNAL_LIBRARY, STATUS_EXCLUDED,
                    CurationHistory, Report, ReportCuration)
from mir.settings import LIBRARIES, SHAREPOINT_SUBFOLDERS

FIELD_DECISION = "decision"
FIELD_LIBRARY = "library"
FIELD_CATEGORY = "category"
# what the client can classify, with the only values accepted
ALLOWED_VALUES = {FIELD_LIBRARY: LIBRARIES, FIELD_CATEGORY: SHAREPOINT_SUBFOLDERS}
PUBLIC_LIBRARY = "Public source"
HISTORY_LIMIT = 100


class ReportNotFound(LookupError):
    pass


class NotAllowed(CodedError, ValueError):
    """The report's state does not allow this change. The message is shown to the user."""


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
    value = func.coalesce(getattr(ReportCuration, f"user_{field}"), getattr(Report, field))
    if field == FIELD_LIBRARY:
        return case((Report.internal_only.is_(True), INTERNAL_LIBRARY), else_=value)
    return value


def load(session: Session, report_id: int) -> tuple[Report, ReportCuration | None]:
    """One report (without its full text) and its curation row, if any."""
    report = session.get(Report, report_id, options=[defer(Report.extracted_text)])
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


def set_classification(session: Session, report_id: int, values: Mapping[str, str | None], user: str,
                       now: datetime) -> Result:
    """Set or revert the client's classification. In `values` a string sets that field, None goes
    back to the automatic value, and a field that is absent stays as it is. A value equal to the
    automatic one is still stored: the client confirmed it. reports is not touched."""
    for field, value in values.items():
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
    # going back to automatic is always safe: effective_value keeps it in Internal Insight
    if report.internal_only and values.get(FIELD_LIBRARY) == PUBLIC_LIBRARY:
        raise NotAllowed("這是僅限內部使用的文件，不能移到 Public source", code="curate.internal_only")
    if not changes:
        return Result(report, row, ())
    row = _row_for_change(session, report_id, row)
    for change in changes:
        setattr(row, f"user_{change.field}", change.new)
    row.updated_at = now
    _record(session, report_id, changes, user, now)
    return Result(report, row, tuple(changes))


def adopted_report_ids(session: Session) -> list[int]:
    """What the client adopted. The newsletter must also check quality.newsletter_eligible()."""
    return list(session.scalars(select(ReportCuration.report_id)
                                .where(ReportCuration.decision == DECISION_ADOPTED)
                                .order_by(ReportCuration.report_id)))
