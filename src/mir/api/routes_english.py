"""English version of a summary (user decision 2026-11-30): PUT /api/reports/{id}/english.

The first call has Sonnet write the English summary, key points and reader reasons from the
source (mir.summarize_en) and saves them; later calls return the saved version and cost nothing.
Write rules as for the curation routes: login, then the cross-site checks, then a JSON body ({}).
The AI call runs outside any database lock; only the save takes the write lock. Every request is
noted in activity_log (summarize_en_result). The detail route shows the saved version as
"english" (english_item).
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from mir import summarize_en
from mir.api.database import write_session
from mir.api.errors import ApiError
from mir.api.ids import ReportId
from mir.api.routes_reports import english_item
from mir.api.security import require_json, require_same_origin, require_session
from mir.db import Report
from mir.warning_list import WarningList
from mir.settings import load_english_settings, load_summarize_settings


class EnglishBody(BaseModel):
    """Nothing to send: the body is {} (a JSON body is required for every write)."""
    model_config = ConfigDict(extra="forbid")


def _settings(app: FastAPI) -> tuple:
    """(English settings, max input characters, summary settings). Read on use, so a broken file stops only
    this button; the error goes to the server log and activity_log (the app's error handler) and answers 500."""
    if getattr(app.state, "english_settings", None) is None:
        app.state.english_settings = load_english_settings()
        app.state.summarize_input_chars = load_summarize_settings().max_input_chars
    if getattr(app.state, "summarize_settings", None) is None:     # the cost cap of one report read from a PDF
        app.state.summarize_settings = load_summarize_settings()
    return app.state.english_settings, app.state.summarize_input_chars, app.state.summarize_settings


def write_english(report_id: ReportId, body: EnglishBody, request: Request) -> dict:
    """產生英文版（第一次會呼叫 AI；之後回傳已存的）."""
    app = request.app
    settings, max_chars, summarize_settings = _settings(app)
    try:
        result = summarize_en.write_english(
            report_id, settings=settings, max_input_chars=max_chars, engine=app.state.engine,
            write_engine=app.state.write_engine, write_session=lambda: write_session(app.state.write_engine),
            by=request.state.session.username, client=getattr(app.state, "llm_client", None),
            summarize_settings=summarize_settings,
            now=lambda: datetime.fromtimestamp(app.state.clock(), UTC))
    except summarize_en.EnglishError as exc:
        raise ApiError(exc.status, str(exc), code=exc.code, params=exc.params) from None
    warnings = WarningList()
    with Session(app.state.engine) as session:
        item = english_item(session.get(Report, report_id), warnings)
    return {"english": item, "generated": result.generated, "cost_usd": round(result.cost_usd, 4),
            "warnings": list(warnings), "warning_codes": warnings.codes}


def register(app: FastAPI) -> None:
    app.state.english_settings = None          # read on first use (tests may set their own)
    app.state.summarize_input_chars = None
    app.state.summarize_settings = None
    app.state.llm_client = None                # tests swap in a fake client
    write = [Depends(require_session), Depends(require_same_origin), Depends(require_json)]
    app.add_api_route("/api/reports/{report_id}/english", write_english, methods=["PUT"],
                      tags=["reports"], dependencies=write)
