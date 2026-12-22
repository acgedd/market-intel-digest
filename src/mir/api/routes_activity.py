"""Activity log: list, recent runs, and live push (Server-Sent Events). Read only.

The pipeline (python -m mir run) is another process, so the stream polls
activity_log by primary key once a second (plan section 2.1): cheap, and a
reconnecting browser sends Last-Event-ID so nothing is lost or repeated.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import Engine, case, func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from mir.api.auth_store import AuthStoreBusy
from mir.api.errors import ApiError
from mir.api.ids import MAX_ID, header_id
from mir.api.security import COOKIE_NAME, require_session
from mir.api.timefmt import iso_utc
from mir.budget import MODEL_PREFIX
from mir.db import ActivityLog, mask_json_values, redact

RUN_ID_PATTERN = r"^[0-9a-fA-F]{1,32}$"
NAME_PATTERN = r"^[A-Za-z0-9_\-]{1,64}$"
RECENT_RUNS = 20


def _params_object(text: str | None) -> dict | None:
    """reason_params as an object. Missing, not JSON or not an object (an old or hand-edited row) is None: the
    list and the stream never break on one row. Key-like text is masked again for old rows."""
    if not text:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return mask_json_values(value) if isinstance(value, dict) else None


def activity_item(row: ActivityLog) -> dict:
    """Every column. reason / error were masked when written; masked again here for old rows."""
    return {
        "id": row.id,
        "created_at": iso_utc(row.created_at),
        "run_id": row.run_id,
        "step": row.step,
        "keyword_id": row.keyword_id,
        "source": row.source,
        "result_count": row.result_count,
        "kept_count": row.kept_count,
        "reason": redact(row.reason),
        "reason_code": row.reason_code,
        "reason_params": _params_object(row.reason_params),
        "input_tokens": row.input_tokens,
        "output_tokens": row.output_tokens,
        "cache_read_tokens": row.cache_read_tokens,
        "cache_write_tokens": row.cache_write_tokens,
        "cost_usd": row.cost_usd,
        "status": row.status,
        "error": redact(row.error),
    }


def list_activity(
    request: Request,
    run_id: Annotated[str | None, Query(pattern=RUN_ID_PATTERN)] = None,
    step: Annotated[str | None, Query(pattern=NAME_PATTERN)] = None,
    status: Literal["ok", "error"] | None = None,
    keyword_id: Annotated[str | None, Query(pattern=NAME_PATTERN)] = None,
    before_id: Annotated[int | None, Query(ge=1, le=MAX_ID, description="只回 id 小於這個值的紀錄（往前翻）")] = None,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    """Newest first."""
    conds = []
    if run_id:
        conds.append(ActivityLog.run_id == run_id)
    if step:
        conds.append(ActivityLog.step == step)
    if status:
        conds.append(ActivityLog.status == status)
    if keyword_id:
        conds.append(ActivityLog.keyword_id == keyword_id)
    if before_id:
        conds.append(ActivityLog.id < before_id)
    with Session(request.app.state.engine) as session:
        total = session.scalar(select(func.count(ActivityLog.id)).where(*conds))
        rows = session.scalars(select(ActivityLog).where(*conds).order_by(ActivityLog.id.desc())
                               .offset((page - 1) * page_size).limit(page_size)).all()
        items = [activity_item(r) for r in rows]
    return {"items": items, "page": page, "page_size": page_size, "total": total}


def recent_runs(request: Request) -> list[dict]:
    """The last 20 runs (newest first), for choosing a run on the live page."""
    errors = func.sum(case((ActivityLog.status == "error", 1), else_=0))
    # Only the rows of real AI calls count (as in mir.budget): the total rows of a step and of the whole run
    # repeat those costs. A total row alone counts as 0, so a run that called no AI shows US$0.
    cost = func.sum(case((ActivityLog.source.like(f"{MODEL_PREFIX}%"), ActivityLog.cost_usd),
                         (ActivityLog.cost_usd.is_not(None), 0.0)))
    stmt = (select(ActivityLog.run_id, func.min(ActivityLog.created_at), func.max(ActivityLog.created_at),
                   func.count(ActivityLog.id), errors, cost)
            .where(ActivityLog.run_id.is_not(None)).group_by(ActivityLog.run_id)
            .order_by(func.max(ActivityLog.id).desc()).limit(RECENT_RUNS))
    with Session(request.app.state.engine) as session:
        rows = session.execute(stmt).all()
    return [{"run_id": run_id, "started_at": iso_utc(start), "ended_at": iso_utc(end), "rows": n,
             "errors": int(err or 0), "cost_usd": round(cost, 6) if cost is not None else None}
            for run_id, start, end, n, err, cost in rows]


# ---------- live push ----------

def _max_id(engine: Engine) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.max(ActivityLog.id))) or 0


def _rows_after(engine: Engine, last_id: int, limit: int) -> list[dict]:
    with Session(engine) as session:
        rows = session.scalars(select(ActivityLog).where(ActivityLog.id > last_id)
                               .order_by(ActivityLog.id).limit(limit)).all()
        return [activity_item(r) for r in rows]


def _event(name: str, data: dict, event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _stream(request: Request, token: str, start_id: int, run_id: str | None):
    app = request.app
    s, engine, store = app.state.settings, app.state.engine, app.state.auth
    try:
        yield "retry: 3000\n: connected\n\n"
        last_id, started = start_id, time.monotonic()
        last_write = started
        while True:
            if await request.is_disconnected():
                return
            try:
                session = await run_in_threadpool(store.get_session, token, touch=False)
            except AuthStoreBusy:
                session = True                     # cannot check this round; check again next round
            if session is None:
                yield _event("logout", {"detail": "登入已過期或已登出", "code": "activity.stream_logged_out"})
                return
            rows = await run_in_threadpool(_rows_after, engine, last_id, s.stream_batch)
            for row in rows:
                last_id = row["id"]
                if run_id and row["run_id"] != run_id:
                    continue
                yield _event("activity", row, row["id"])
                last_write = time.monotonic()
            now = time.monotonic()
            if s.stream_max_seconds is not None and now - started >= s.stream_max_seconds:
                return                             # the browser reconnects with Last-Event-ID
            if len(rows) == s.stream_batch:
                continue                           # more waiting: send the next batch at once
            if now - last_write >= s.stream_keepalive_seconds:
                yield ": keepalive\n\n"
                last_write = now
            await asyncio.sleep(s.stream_poll_seconds)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        from mir.api.app import log_api_error
        log_api_error(app, "GET /api/activity/stream", exc)
        yield _event("error", {"detail": "即時動態發生錯誤，已記錄。請重新整理", "code": "activity.stream_error"})
    finally:
        app.state.open_streams -= 1


async def activity_stream(
    request: Request,
    after_id: Annotated[int | None, Query(ge=0, le=MAX_ID,
                                          description="從這個 id 之後開始；不給就從現在最新一筆之後")] = None,
    run_id: Annotated[str | None, Query(pattern=RUN_ID_PATTERN)] = None,
    last_event_id: Annotated[str | None, Header(description="斷線重連時瀏覽器自動帶上")] = None,
) -> StreamingResponse:
    """text/event-stream: one `activity` event per new row, `: keepalive` comment every 15 s."""
    app = request.app
    resume = header_id(last_event_id)
    if resume is None and last_event_id is not None:
        # A browser only sends back ids this stream sent. Ignoring it, not refusing: after an
        # error answer a browser stops reconnecting for good.
        print("[api] Last-Event-ID 不是有效的編號，當作沒帶", file=sys.stderr)
    if resume is not None:
        start = resume
    elif after_id is not None:
        start = after_id
    else:
        start = await run_in_threadpool(_max_id, app.state.engine)
    if app.state.open_streams >= app.state.settings.max_streams:
        raise ApiError(429, "即時動態連線太多，請關掉其他分頁再試", code="activity.too_many_streams")
    app.state.open_streams += 1
    return StreamingResponse(_stream(request, request.cookies.get(COOKIE_NAME, ""), start, run_id),
                             media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


def register(app: FastAPI) -> None:
    app.state.open_streams = 0
    login = [Depends(require_session)]
    app.add_api_route("/api/activity", list_activity, methods=["GET"], tags=["activity"], dependencies=login)
    app.add_api_route("/api/activity/runs", recent_runs, methods=["GET"], tags=["activity"], dependencies=login)
    app.add_api_route("/api/activity/stream", activity_stream, methods=["GET"], tags=["activity"],
                      dependencies=login, response_class=StreamingResponse)
