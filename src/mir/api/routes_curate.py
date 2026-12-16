"""挑選與歸類 (s21): the curation list, adopt or reject a report, classify it, read its
history, and download the adopted reports as a zip.

The write routes need login, the cross-site checks (require_same_origin) and a
JSON body. They never change the reports table (see mir.curation). Every change
is audited in curation_history (same transaction) and noted in activity_log.
The export is a GET that changes nothing; it only adds an activity_log row.
"""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Query, Request, Response
from pydantic import BaseModel, ConfigDict, StrictBool, model_validator
from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.orm import Session, defer

from mir import curation, export
from mir.api.database import write_session
from mir.api.errors import ApiError
from mir.api.ids import ReportId
from mir.api.routes_reports import (DATE_PATTERN, DOMAIN_PATTERN, TOPIC_PATTERN, AccessFilter, AccessName,
                                    CategoryName, ContentTypeFilter, ContentTypeName, DownloadFilter, ReaderName,
                                    RelevanceLevel, filter_conditions, json_list, list_item,
                                    type_conditions, visible_condition)
from mir.api.security import require_json, require_same_origin, require_session
from mir.api.timefmt import iso_utc
from mir.db import (DECISION_ADOPTED, DECISION_UNDECIDED, NewsletterUse, Report, ReportCuration, log_activity,
                    redact)
from mir.settings import LIBRARIES
from mir.warning_list import WarningList

NOT_FOUND = "找不到這篇報告"
STEP_DECISION = "curate_decision"
STEP_CLASSIFY = "curate_classify"
STEP_EXPORT = "export"
NOTHING_TO_EXPORT = "還沒有採用任何報告，沒有東西可以匯出"

LibraryName = Literal[LIBRARIES]


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["adopted", "rejected", "undecided"]


class ClassificationBody(BaseModel):
    """A string sets the field, null goes back to automatic, a field left out stays. skip_download (不下載) has no
    automatic value: true or false only."""
    model_config = ConfigDict(extra="forbid")
    library: LibraryName | None = None
    category: CategoryName | None = None
    content_type: ContentTypeName | None = None
    report_access: AccessName | None = None
    skip_download: StrictBool = False           # left out = not changed (exclude_unset below)

    @model_validator(mode="after")
    def _something_to_change(self):
        if not self.model_fields_set:
            raise ValueError("至少要給 library、category、content_type、report_access 或 skip_download")
        return self


def curation_state(report: Report, row: ReportCuration | None) -> dict:
    """The same object in every curation response (plan 4.1)."""
    def pair(field: str) -> dict:
        user = getattr(row, f"user_{field}") if row else None
        auto = getattr(report, field)
        if field == curation.FIELD_REPORT_ACCESS:       # exists only while the effective type is Full Report
            return {"value": curation.effective_access(report, row), "auto": auto, "user": user}
        return {"value": curation.effective_value(report, field, user), "auto": auto, "user": user}

    return {
        "report_id": report.id,
        "decision": (row.decision if row else None) or DECISION_UNDECIDED,
        "decided_by": row.decided_by if row else None,
        "decided_at": iso_utc(row.decided_at) if row else None,
        "library": pair("library"),
        "category": pair("category"),
        "content_type": pair("content_type"),
        "report_access": pair("report_access"),
        "skip_download": curation.skip_download(row),
        "subcategory_auto": report.subcategory,
        "internal_only": bool(report.internal_only),
        "updated_at": iso_utc(row.updated_at, timespec="milliseconds") if row else None,
    }


def _log_change(request: Request, step: str, report: Report, detail: str) -> WarningList:
    """activity_log row for a saved change. The change is already committed, so a failure here
    is a warning in the answer and in the server log, not an error."""
    try:
        log_activity(step, keyword_id=report.keyword_id, source=report.source_domain, result_count=1,
                     reason=f"report_id={report.id} | {detail} | by {request.state.session.username}",
                     engine=request.app.state.write_engine)
    except Exception as exc:
        print(f"[api] report_id={report.id} 的變更已儲存，但動態紀錄寫入失敗："
              f"{redact(f'{type(exc).__name__}: {exc}')}", file=sys.stderr)
        failed = WarningList()
        failed.add("warning.log_failed")
        return failed
    return WarningList()


def _describe_decision(result: curation.Result) -> str:
    return "; ".join(f"decision: {c.old or DECISION_UNDECIDED} -> {c.new or DECISION_UNDECIDED}"
                     for c in result.changes)


def _describe_classification(result: curation.Result) -> str:
    def effective(field: str, new: str | None) -> str:
        if field == curation.FIELD_REPORT_ACCESS:
            return curation.effective_access(result.report, result.row) or "-"
        return curation.effective_value(result.report, field, new) or "-"

    def describe(c: curation.FieldChange) -> str:
        if c.field == curation.FIELD_SKIP_DOWNLOAD:
            return f"{c.field}: {c.old or 'false'} -> {c.new or 'false'}"
        return f"{c.field}: {c.old or 'auto'} -> {c.new or 'auto'} (effective: {effective(c.field, c.new)})"

    return "; ".join(describe(c) for c in result.changes)


def _save(request: Request, step: str, change, describe) -> dict:
    """Run change(session, user, now) in one write transaction and build the answer."""
    app = request.app
    try:
        with write_session(app.state.write_engine) as session:
            session.connection()     # takes the write lock (BEGIN IMMEDIATE) before the clock is read
            now = datetime.fromtimestamp(app.state.clock(), UTC)
            result = change(session, request.state.session.username, now)
            session.flush()
            state = curation_state(result.report, result.row)
    except curation.ReportNotFound:
        raise ApiError(404, NOT_FOUND, code="report.not_found") from None
    except curation.NotAllowed as exc:
        raise ApiError(409, str(exc), code=exc.code, params=exc.params) from None
    except curation.AccessNeedsFullReport as exc:
        raise ApiError(422, str(exc), code=exc.code, params=exc.params) from None
    warnings = _log_change(request, step, result.report, describe(result)) if result.changes else WarningList()
    return {"curation": state, "changed": bool(result.changes), "warnings": list(warnings),
            "warning_codes": warnings.codes}


def reader_scores(report: Report, warnings: WarningList) -> list[dict]:
    """Reader, score and reason for each reader. Broken data gives an empty list and a warning."""
    entries = json_list(report.readers, "readers", warnings)
    if not all(isinstance(e, dict) for e in entries):
        warnings.add("warning.field_unreadable", field="readers")
        return []
    return [{"reader": e.get("reader"), "score": e.get("score"), "reason": e.get("reason")} for e in entries]


def curation_item(report: Report, row: ReportCuration | None, used_on: date | None = None) -> dict:
    """The old list item (library and category stay automatic; content_type and report_access are the effective
    values) plus what the curation page needs.
    newsletter_used: {"date": "YYYY-MM-DD"} while the report counts as used in a newsletter (whatever week), else null."""
    warnings = WarningList()
    item = list_item(report, row)
    item.update({"readers": reader_scores(report, warnings), "curation": curation_state(report, row),
                 "newsletter_used": None if used_on is None else {"date": used_on.isoformat()},
                 "warnings": list(warnings), "warning_codes": warnings.codes})
    return item


# ---------- routes ----------

def curation_reports(
    request: Request,
    topic: Annotated[str | None, Query(pattern=TOPIC_PATTERN, description="主題 ID，例如 MT-08")] = None,
    source: Annotated[str | None, Query(pattern=DOMAIN_PATTERN, description="來源網域（含子網域）")] = None,
    relevance: Annotated[list[RelevanceLevel] | None, Query(description="可重複")] = None,
    primary_reader: ReaderName | None = None,
    category: Annotated[CategoryName | None, Query(description="比對生效值（人工值優先）")] = None,
    library: Annotated[LibraryName | None, Query(description="比對生效值（人工值優先）")] = None,
    content_type: Annotated[ContentTypeFilter | None, Query(description="比對生效值；none = 未判斷")] = None,
    access: Annotated[AccessFilter | None, Query(description="比對生效值；只有 Full Report 有取得方式")] = None,
    download: Annotated[DownloadFilter | None, Query(description="pending：只列待下載的報告")] = None,
    decision: Literal["adopted", "rejected", "undecided"] | None = None,
    date_from: Annotated[str | None, Query(pattern=DATE_PATTERN)] = None,
    date_to: Annotated[str | None, Query(pattern=DATE_PATTERN)] = None,
    date_field: Literal["published", "found"] = "published",
    summarized: bool | None = None,
    include_hidden: Annotated[bool, Query(description="true：也顯示排除、近似重複、內容不足")] = False,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    """The 挑選與歸類 list, newest found first. Adopted reports are never hidden: the export
    includes all of them, so none may be invisible here."""
    conds = filter_conditions(topic=topic, source=source, relevance=relevance, primary_reader=primary_reader,
                              date_from=date_from, date_to=date_to, date_field=date_field,
                              summarized=summarized)
    adopted = ReportCuration.decision == DECISION_ADOPTED
    if not include_hidden:
        conds.append(or_(visible_condition(), adopted))
    if category:
        conds.append(curation.effective_column(curation.FIELD_CATEGORY) == category)
    if library:
        conds.append(curation.effective_column(curation.FIELD_LIBRARY) == library)
    conds += type_conditions(content_type, access, download)
    if decision == DECISION_UNDECIDED:
        conds.append(ReportCuration.decision.is_(None))         # no row, or reverted to undecided
    elif decision:
        conds.append(ReportCuration.decision == decision)

    where = and_(*conds) if conds else true()
    joined = ReportCuration.report_id == Report.id
    with Session(request.app.state.engine) as session:
        total = session.scalar(select(func.count(Report.id)).outerjoin(ReportCuration, joined).where(where))
        adopted_total = session.scalar(select(func.count(Report.id)).join(ReportCuration, joined).where(adopted))
        rows = session.execute(
            select(Report, ReportCuration).outerjoin(ReportCuration, joined)
            .options(defer(Report.extracted_text), defer(Report.report_text)).where(where)
            .order_by(curation.full_report_first(), Report.created_at.desc(), Report.id.desc())
            .offset((page - 1) * page_size).limit(page_size)).all()
        used = dict(session.execute(select(NewsletterUse.report_id, NewsletterUse.used_on)
                                    .where(NewsletterUse.report_id.in_([r.id for r, _ in rows]),
                                           NewsletterUse.returned_at.is_(None))).all()) if rows else {}
        items = [curation_item(report, row, used.get(report.id)) for report, row in rows]
    return {"items": items, "page": page, "page_size": page_size, "total": total,
            "adopted_total": adopted_total}


def set_decision(report_id: ReportId, body: DecisionBody, request: Request) -> dict:
    """採用 / 不採用 / 改回未決定."""
    return _save(request, STEP_DECISION,
                 lambda session, user, now: curation.set_decision(session, report_id, body.decision, user, now),
                 _describe_decision)


def set_classification(report_id: ReportId, body: ClassificationBody, request: Request) -> dict:
    """改文件庫、子資料夾、類型、取得方式、不下載；null 改回自動值（不下載只收 true／false），不給的欄位不動."""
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
            raise ApiError(404, NOT_FOUND, code="report.not_found") from None
        return {"curation": curation_state(report, row),
                "history": [{"field": h.field, "old_value": h.old_value, "new_value": h.new_value,
                             "changed_by": h.changed_by, "changed_at": iso_utc(h.changed_at)}
                            for h in curation.history(session, report_id)]}


def _log_export(request: Request, **fields) -> bool:
    """The export's activity_log row. Waits only 1 s for the lock; False if it was not written."""
    try:
        log_activity(STEP_EXPORT, engine=request.app.state.auth_log_engine, **fields)
    except Exception as exc:
        print(f"[api] 匯出的動態紀錄寫入失敗：{redact(f'{type(exc).__name__}: {exc}')}"
              f"（內容：{redact(str(fields))}）", file=sys.stderr)
        return False
    return True


def export_adopted(request: Request) -> Response:
    """下載 zip：全部已採用的報告。只寫一筆動態紀錄，不改任何報告、決定或分類."""
    app = request.app
    user = request.state.session.username
    created = datetime.fromtimestamp(app.state.clock(), UTC)
    try:
        # one query, so every file in the zip comes from the same moment
        with Session(app.state.engine) as session:
            rows = session.execute(
                select(Report, ReportCuration).join(ReportCuration, ReportCuration.report_id == Report.id)
                .where(ReportCuration.decision == DECISION_ADOPTED).order_by(Report.id)
                .options(defer(Report.extracted_text, raiseload=True), defer(Report.snippet, raiseload=True),
                         defer(Report.report_text, raiseload=True))     # the zip can never hold the PDF text
            ).all()
        if not rows:
            _log_export(request, result_count=0, reason=f"by {user}", error=NOTHING_TO_EXPORT)
            raise ApiError(409, NOTHING_TO_EXPORT, code="export.nothing")
        result = export.build_zip(rows, created_at=created, max_reports=app.state.settings.export_max_reports,
                                  max_bytes=app.state.settings.export_max_bytes)
    except ApiError:
        raise
    except export.ExportTooLarge as exc:
        _log_export(request, result_count=len(rows), reason=f"by {user}", error=str(exc))
        raise ApiError(413, str(exc), code=exc.code, params=exc.params) from None
    except Exception as exc:
        _log_export(request, reason=f"by {user}", error=exc)
        raise                                        # the app answers 500 and logs api_error
    headers = {"Content-Disposition": f'attachment; filename="mir-export-{created:%Y%m%d-%H%M%S}Z.zip"',
               "X-MIR-Export-Count": str(result.count)}
    if not _log_export(request, result_count=result.count,
                       reason=f"flagged={result.flagged} | zip={len(result.data)} bytes | by {user}"):
        headers["X-MIR-Warning"] = "activity-log-failed"      # the download still works
    return Response(content=result.data, media_type="application/zip", headers=headers)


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
    app.add_api_route("/api/curation/reports", curation_reports, methods=["GET"], tags=["curation"],
                      dependencies=login)
    app.add_api_route("/api/curation/export", export_adopted, methods=["GET"], tags=["curation"],
                      dependencies=login, response_class=Response)
