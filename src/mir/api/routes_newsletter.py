"""電子報 (s22): what each of the four newsletters would contain, write one with the AI, save the client's edits.

GET /api/newsletter                      the four readers (planned reports, saved newsletter) and the adopted
                                         reports that are in none of them
PUT /api/newsletter/{key}/generate       Sonnet writes (or rewrites) one newsletter; body {}
PUT /api/newsletter/{key}                save the client's edit; body {markdown, updated_at}
PUT /api/reports/{id}/newsletter-use     加回: a report used in an earlier issue counts as unused again; body {"returned": true}

key is sales, rd, pm or ceo; anything else is 404. Write rules as for the curation routes: login, then the
cross-site checks, then a JSON body. The AI call runs outside any database lock (only the save takes the
write lock). The system never sends mail; it only keeps text for the client to copy. See mir.newsletter.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from mir import newsletter
from mir.api.database import write_session
from mir.api.errors import ApiError
from mir.api.ids import ReportId
from mir.api.security import require_json, require_same_origin, require_session
from mir.curation import adopted_report_ids
from mir.settings import load_newsletter_settings, load_summarize_settings

UNKNOWN_READER = "找不到這類讀者的電子報"


class GenerateBody(BaseModel):
    """Nothing to send: the body is {} (a JSON body is required for every write)."""
    model_config = ConfigDict(extra="forbid")


class EditBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    markdown: str            # the length limit is newsletter.save_edit's (TooLong, with a readable message)
    updated_at: str


class ReturnBody(BaseModel):
    """{"returned": true} is the only thing that can be sent (the route only adds a report back)."""
    model_config = ConfigDict(extra="forbid")
    returned: Literal[True]


def _settings(app: FastAPI) -> tuple:
    """(newsletter settings, banned phrases). Read on use, so a broken file stops only the newsletter page;
    the error goes to the server log and activity_log (the app's error handler) and answers 500."""
    if getattr(app.state, "newsletter_settings", None) is None:
        app.state.newsletter_banned = load_summarize_settings().banned_reason_phrases
        app.state.newsletter_settings = load_newsletter_settings()
    return app.state.newsletter_settings, app.state.newsletter_banned


def _reader_name(reader_key: str) -> str:
    """404 for a key that is not one of the four (before any setting is read or any row is written)."""
    name = newsletter.READER_KEYS.get(reader_key)
    if name is None:
        raise ApiError(404, UNKNOWN_READER, code="newsletter.unknown_reader")
    return name


def _now(app: FastAPI) -> datetime:
    return datetime.fromtimestamp(app.state.clock(), UTC)


def get_newsletter(request: Request) -> dict:
    """The four newsletters' state. issue_date is the date in Taiwan, the same rule as generate."""
    app = request.app
    settings, _ = _settings(app)
    with Session(app.state.engine) as session:
        plan = newsletter.plan_newsletters(session, settings, _now(app))
        readers = [newsletter.reader_state(session, name, plan)
                   for name in newsletter.READER_KEYS.values()]          # sales, rd, pm, ceo
        adopted_total = len(adopted_report_ids(session))
    return {"issue_date": _now(app).astimezone(newsletter.TAIWAN).date().isoformat(),
            "adopted_total": adopted_total,
            "readers": readers,
            "excluded": [{"id": e.report_id, "title": e.title, "reason": e.reason, "reader": e.reader,
                          "code": e.code, "params": e.params}
                         for e in plan.excluded]}


def generate_newsletter(reader_key: str, body: GenerateBody, request: Request) -> dict:
    """產生（或重寫）一份電子報；會蓋掉已存的修改（頁面先問過）."""
    _reader_name(reader_key)
    app = request.app
    settings, banned = _settings(app)
    try:
        return newsletter.generate(
            reader_key, settings=settings, banned=banned, engine=app.state.engine,
            write_engine=app.state.write_engine, write_session=lambda: write_session(app.state.write_engine),
            by=request.state.session.username, client=getattr(app.state, "llm_client", None),
            now=_now(app))
    except newsletter.NewsletterError as exc:
        raise ApiError(exc.status, str(exc), code=exc.code, params=exc.params) from None


def save_newsletter(reader_key: str, body: EditBody, request: Request) -> dict:
    """存 client 修改過的 Markdown；updated_at 和伺服器上的不同就 409，不覆蓋."""
    _reader_name(reader_key)
    app = request.app
    settings, _ = _settings(app)
    try:
        return newsletter.save_edit(
            reader_key, body.markdown, body.updated_at, engine=app.state.engine,
            write_session=lambda: write_session(app.state.write_engine), by=request.state.session.username,
            settings=settings, now=_now(app))
    except newsletter.NewsletterError as exc:
        raise ApiError(exc.status, str(exc), code=exc.code, params=exc.params) from None


def return_report(report_id: ReportId, body: ReturnBody, request: Request) -> dict:
    """加回: a report used in an earlier issue counts as unused again. Not marked (or already added back) is
    not an error: 200, nothing changes, nothing is logged."""
    app = request.app
    try:
        with write_session(app.state.write_engine) as session:
            session.connection()     # takes the write lock (BEGIN IMMEDIATE) before the clock is read
            newsletter.return_to_newsletter(session, report_id, request.state.session.username, _now(app))
    except newsletter.NewsletterError as exc:
        raise ApiError(exc.status, str(exc), code=exc.code, params=exc.params) from None
    return {"report_id": report_id, "newsletter_used": None}


def register(app: FastAPI) -> None:
    app.state.newsletter_settings = None       # read on first use (tests may set their own)
    app.state.newsletter_banned = ()
    if not hasattr(app.state, "llm_client"):
        app.state.llm_client = None            # tests swap in a fake client
    login = [Depends(require_session)]
    # order matters: 401 before the cross-site checks, then JSON only
    write = [Depends(require_session), Depends(require_same_origin), Depends(require_json)]
    app.add_api_route("/api/newsletter", get_newsletter, methods=["GET"], tags=["newsletter"], dependencies=login)
    app.add_api_route("/api/newsletter/{reader_key}/generate", generate_newsletter, methods=["PUT"],
                      tags=["newsletter"], dependencies=write)
    app.add_api_route("/api/newsletter/{reader_key}", save_newsletter, methods=["PUT"], tags=["newsletter"],
                      dependencies=write)
    app.add_api_route("/api/reports/{report_id}/newsletter-use", return_report, methods=["PUT"],
                      tags=["newsletter"], dependencies=write)
