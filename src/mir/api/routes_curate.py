"""挑選與歸類 (s21): adopt or reject a report, classify it, and read its state and history.

The write routes need login, the cross-site checks (require_same_origin) and a
JSON body. They never change the reports table (see mir.curation). Every change
is audited in curation_history (same transaction) and noted in activity_log.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy.orm import Session

from mir import curation
from mir.api.database import write_session
from mir.api.routes_reports import CategoryName
from mir.api.security import require_json, require_same_origin, require_session
from mir.api.timefmt import iso_utc
from mir.db import DECISION_UNDECIDED, Report, ReportCuration, log_activity, redact
from mir.settings import LIBRARIES

NOT_FOUND = "找不到這篇報告"
LOG_FAILED = "已儲存，但動態紀錄寫入失敗"
STEP_DECISION = "curate_decision"
STEP_CLASSIFY = "curate_classify"

ReportId = Annotated[int, Path(ge=1, le=2 ** 63 - 1)]       # larger numbers do not fit SQLite
LibraryName = Literal[LIBRARIES]


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["adopted", "rejected", "undecided"]


class ClassificationBody(BaseModel):
    """A string sets the field, null goes back to automatic, a field left out stays."""
    model_config = ConfigDict(extra="forbid")
    library: LibraryName | None = None
    category: CategoryName | None = None

    @model_validator(mode="after")
    def _something_to_change(self):
        if not self.model_fields_set:
            raise ValueError("至少要給 library 或 category")
        return self


def curation_state(report: Report, row: ReportCuration | None) -> dict:
    """The same object in every curation response (plan 4.1)."""
    def pair(field: str) -> dict:
        user = getattr(row, f"user_{field}") if row else None
        auto = getattr(report, field)
        return {"value": curation.effective(user, auto), "auto": auto, "user": user}

    return {
        "report_id": report.id,
        "decision": (row.decision if row else None) or DECISION_UNDECIDED,
        "decided_by": row.decided_by if row else None,
        "decided_at": iso_utc(row.decided_at) if row else None,
        "library": pair("library"),
        "category": pair("category"),
        "subcategory_auto": report.subcategory,
        "internal_only": bool(report.internal_only),
        "updated_at": iso_utc(row.updated_at) if row else None,
    }


def _log_change(request: Request, step: str, report: Report, detail: str) -> list[str]:
    """activity_log row for a saved change. The change is already committed, so a failure here
    is a warning in the answer and in the server log, not an error."""
    try:
        log_activity(step, keyword_id=report.keyword_id, source=report.source_domain, result_count=1,
                     reason=f"report_id={report.id} | {detail} | by {request.state.session.username}",
                     engine=request.app.state.write_engine)
    except Exception as exc:
        print(f"[api] report_id={report.id} 的變更已儲存，但動態紀錄寫入失敗："
              f"{redact(f'{type(exc).__name__}: {exc}')}", file=sys.stderr)
        return [LOG_FAILED]
    return []


def _describe_decision(result: curation.Result) -> str:
    return "; ".join(f"decision: {c.old or DECISION_UNDECIDED} -> {c.new or DECISION_UNDECIDED}"
                     for c in result.changes)


def _describe_classification(result: curation.Result) -> str:
    return "; ".join(f"{c.field}: {c.old or 'auto'} -> {c.new or 'auto'} "
                     f"(effective: {curation.effective(c.new, getattr(result.report, c.field)) or '-'})"
                     for c in result.changes)


def _save(request: Request, step: str, change, describe) -> dict:
    """Run change(session, user, now) in one write transaction and build the answer."""
    app = request.app
    now = datetime.fromtimestamp(app.state.clock(), UTC)
    try:
        with write_session(app.state.write_engine) as session:
            result = change(session, request.state.session.username, now)
            session.flush()
            state = curation_state(result.report, result.row)
    except curation.ReportNotFound:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    except curation.NotAllowed as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    warnings = _log_change(request, step, result.report, describe(result)) if result.changes else []
    return {"curation": state, "changed": bool(result.changes), "warnings": warnings}


# ---------- routes ----------

def set_decision(report_id: ReportId, body: DecisionBody, request: Request) -> dict:
    """採用 / 不採用 / 改回未決定."""
    return _save(request, STEP_DECISION,
                 lambda session, user, now: curation.set_decision(session, report_id, body.decision, user, now),
                 _describe_decision)


def set_classification(report_id: ReportId, body: ClassificationBody, request: Request) -> dict:
    """改文件庫、子資料夾；null 改回自動值，不給的欄位不動."""
    values = body.model_dump(exclude_unset=True)
    return _save(request, STEP_CLASSIFY,
                 lambda session, user, now: curation.set_classification(session, report_id, values, user, now),
                 _describe_classification)


def report_curation(report_id: ReportId, request: Request) -> dict:
    """Current state and change history (newest first, at most 100)."""
    with Session(request.app.state.engine) as session:
        try:
            report, row = curation.load(session, report_id)
        except curation.ReportNotFound:
            raise HTTPException(status_code=404, detail=NOT_FOUND) from None
        return {"curation": curation_state(report, row),
                "history": [{"field": h.field, "old_value": h.old_value, "new_value": h.new_value,
                             "changed_by": h.changed_by, "changed_at": iso_utc(h.changed_at)}
                            for h in curation.history(session, report_id)]}


def register(app: FastAPI) -> None:
    login = [Depends(require_session)]
    # order matters: 401 before the cross-site checks, then JSON only
    write = [Depends(require_session), Depends(require_same_origin), Depends(require_json)]
    app.add_api_route("/api/reports/{report_id}/decision", set_decision, methods=["PUT"],
                      tags=["curation"], dependencies=write)
    app.add_api_route("/api/reports/{report_id}/classification", set_classification, methods=["PUT"],
                      tags=["curation"], dependencies=write)
    app.add_api_route("/api/reports/{report_id}/curation", report_curation, methods=["GET"],
                      tags=["curation"], dependencies=login)
