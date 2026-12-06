"""設定 (s23): the schedule, the limits, which topics a run covers, and the "run now" button.

GET /api/settings               the saved settings (defaults from config/schedule.toml where nothing is saved),
                                the topic list, this month's AI spend, whether the server can run a collection,
                                and the latest runs
PUT /api/settings               save the settings; body {schedule, limits, topics, updated_at}
PUT /api/settings/run-now       start one collection now; body {}

Write rules as for the other routes: login, then the cross-site checks, then a JSON body. Every `detail` is a
plain Chinese sentence. A value outside its range, a topic ID that does not exist, or a body of the wrong shape
is 422 and names the field. `updated_at` is what the page was given by GET: if the saved settings changed since
(another tab saved first) the save is 409 and nothing is written. `topics` may hold only the switches that
changed: the saved switches of other topics stay, and a switch equal to the default is not stored.

Neither key is ever returned (only whether it is set). Run now needs MIR_SCHEDULER=true, a Tavily key, an AI key and a
month budget that is not used up; the collection itself is a child process (mir.scheduler), so a request never
waits for it.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, StrictBool, StrictFloat, StrictInt, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir.api.database import write_session
from mir.api.errors import ApiError
from mir.api.security import require_json, require_same_origin, require_session
from mir.api.timefmt import iso_utc
from mir.app_settings import (RunSettings, defaults_as_settings, load_run_settings, save_run_settings,
                              topic_is_enabled)
from mir.budget import BUDGET_CODE, budget_status, exceeded_message, exceeded_params
from mir.db import ActivityLog, ScheduledRun, log_activity, redact
from mir.keywords import KeywordConfig
from mir.scheduler import RUNNING, RunBusy, key_present, next_slot, start_run
from mir.settings import ScheduleSettings, load_schedule_settings
from mir.text_codes import run_message_code

RUNS_SHOWN = 10
STALE = "設定已被其他人修改，請重新載入"
NO_SCHEDULER = "伺服器沒有開啟排程（MIR_SCHEDULER）"
NO_SEARCH_KEY = "伺服器沒有設定 Tavily key"
NO_AI_KEY = "伺服器沒有設定 AI key（ANTHROPIC_API_KEY）"
DAMAGED = "設定資料損壞，請聯絡維護人員（重新儲存設定可取代）"
ALREADY_RUNNING = "已經有一次蒐集在執行"
TOPICS_UNREADABLE = "讀不到關鍵字清單，無法確認主題 ID，這次沒有儲存"
MAX_LISTED_IDS = 5
MAX_TOPIC_ID_CHARS = 32
MAX_TOPIC_KEYS = 500

Number = StrictInt | StrictFloat       # a bool or a string is never taken for a number


class ScheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
    weekday: StrictInt
    hour: StrictInt
    minute: StrictInt


class LimitsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    monthly_ai_budget_usd: Number
    max_searches_per_run: StrictInt
    max_cost_usd_per_run: Number


class SaveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schedule: ScheduleBody
    limits: LimitsBody
    topics: dict[Annotated[str, StringConstraints(max_length=MAX_TOPIC_ID_CHARS)], StrictBool] = {}
    updated_at: str | None                   # required: null means "nothing has been saved yet"

    @field_validator("topics")
    @classmethod
    def _few_topics(cls, value: dict) -> dict:
        if len(value) > MAX_TOPIC_KEYS:
            raise ValueError(f"最多 {MAX_TOPIC_KEYS} 個主題")
        return value


class RunNowBody(BaseModel):
    """Nothing to send: the body is {} (a JSON body is required for every write)."""
    model_config = ConfigDict(extra="forbid")


def _now(app: FastAPI) -> datetime:
    return datetime.fromtimestamp(app.state.clock(), UTC)


def _defaults(app: FastAPI) -> ScheduleSettings:
    return getattr(app.state, "schedule_defaults", None) or load_schedule_settings()


def _naive_ms(moment: datetime) -> datetime:
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC).replace(tzinfo=None)
    return moment.replace(microsecond=moment.microsecond // 1000 * 1000)


def _keywords(app: FastAPI) -> tuple[KeywordConfig | None, str | None]:
    """(keywords, None), or (None, readable reason). A broken file never breaks the page, and its content
    is never shown (the full message goes to the server log)."""
    try:
        return app.state.keyword_loader(), None
    except Exception as exc:
        print(f"[api] 設定頁讀不到關鍵字清單：{type(exc).__name__}: {redact(str(exc))}", file=sys.stderr)
        return None, (f"讀不到關鍵字清單（{type(exc).__name__}），所以列不出主題。"
                      "請檢查 MIR_KEYWORDS 指的檔案，或重新打包部署")


def _damaged(app: FastAPI, exc: BaseException) -> ApiError:
    """The saved settings cannot be read: 500 with a plain message (never the content); the cause is logged."""
    message = redact(f"{type(exc).__name__}: {exc}")
    print(f"[api] 設定資料損壞：{message}", file=sys.stderr)
    # the page reads the settings on every load: one activity row per distinct problem, not one per request
    if getattr(app.state, "damaged_logged", None) != message:
        try:
            log_activity("settings_damaged", reason="app_settings 讀不了；儲存設定會取代它", error=message,
                         engine=app.state.engine)
            app.state.damaged_logged = message
        except Exception:                  # log_activity already printed why; try again on the next request
            pass
    return ApiError(500, DAMAGED, code="settings.damaged")


def _load_or_damaged(app: FastAPI, session: Session, defaults: ScheduleSettings) -> RunSettings:
    try:
        return load_run_settings(session, defaults)
    except ValueError as exc:
        raise _damaged(app, exc) from None


def _budget(app: FastAPI, now: datetime) -> dict:
    try:
        status = budget_status(app.state.engine, now)
    except ValueError as exc:               # a saved monthly limit that is not a number
        raise _damaged(app, exc) from None
    # The settings load comes first and the budget check last, so passing here means both are readable:
    # only now is a later damage logged anew (clearing earlier would log again on every page load).
    app.state.damaged_logged = None
    return status


def _run_item(row: ScheduledRun) -> dict:
    return {"id": row.id, "trigger": row.trigger, "status": row.status, "run_id": row.run_id,
            "started_at": iso_utc(row.started_at), "finished_at": iso_utc(row.finished_at),
            "message": row.message, "message_code": run_message_code(row.message)[0],
            "message_params": run_message_code(row.message)[1]}


def _state(app: FastAPI) -> dict:
    """The whole settings page (also the answer of a successful save)."""
    defaults = _defaults(app)
    now = _now(app)
    config, topics_error = _keywords(app)
    with Session(app.state.engine) as session:
        settings = _load_or_damaged(app, session, defaults)
        rows = session.scalars(select(ScheduledRun).order_by(ScheduledRun.started_at.desc(), ScheduledRun.id.desc())
                               .limit(RUNS_SHOWN)).all()
        running = session.scalar(select(ScheduledRun.id).where(ScheduledRun.status == RUNNING).limit(1)) is not None
        runs = [_run_item(r) for r in rows]
        upcoming = None
        if app.state.scheduler is not None:        # without a loop nothing will start by itself
            upcoming = next_slot(settings, now, defaults.timezone, session=session,
                                 floor=getattr(app.state.scheduler, "started_at", None))
    topics = [] if config is None else [
        {"id": t.id, "name_zh": t.topic_zh, "priority": t.priority,
         "enabled": topic_is_enabled(t, settings, defaults)} for t in config.topics]
    return {
        "schedule": {"enabled": settings.enabled, "weekday": settings.weekday, "hour": settings.hour,
                     "minute": settings.minute, "timezone": defaults.timezone},
        "limits": {"monthly_ai_budget_usd": settings.monthly_ai_budget_usd,
                   "max_searches_per_run": settings.max_searches_per_run,
                   "max_cost_usd_per_run": settings.max_cost_usd_per_run},
        "topics": topics,
        "topics_error": topics_error,
        "topics_error_code": "settings.topics_unreadable" if topics_error else None,
        "budget": _budget(app, now),
        "scheduler_active": app.state.scheduler is not None,
        "has_search_key": key_present("TAVILY_API_KEY"),
        "has_ai_key": key_present("ANTHROPIC_API_KEY"),
        "next_run_at": iso_utc(upcoming),
        "running": running,
        "runs": runs,
        "updated_at": iso_utc(settings.updated_at, timespec="milliseconds"),
    }


def get_settings(request: Request) -> dict:
    return _state(request.app)


def _parse_updated_at(raw: str | None) -> datetime | None:
    if raw is None:
        return None
    try:
        return _naive_ms(datetime.fromisoformat(raw))
    except ValueError:
        raise ApiError(422, "updated_at：格式錯誤（要用 GET 給的時間）", code="settings.bad_updated_at") from None


def _changed_fields(before: RunSettings, after: RunSettings, topics_changed: int) -> list[str]:
    """Names of what changed, never the values."""
    names = [f"schedule.{n}" for n in ("enabled", "weekday", "hour", "minute")
             if getattr(before, n) != getattr(after, n)]
    names += [f"limits.{n}" for n in ("monthly_ai_budget_usd", "max_searches_per_run", "max_cost_usd_per_run")
              if getattr(before, n) != getattr(after, n)]
    if topics_changed:
        names.append(f"topics（{topics_changed} 個）")
    return names


def save_settings(body: SaveBody, request: Request) -> dict:
    """Save the page's settings. The check of `updated_at`, the save and the activity row are one transaction."""
    app = request.app
    defaults = _defaults(app)
    config, _ = _keywords(app)
    known = {t.id: t for t in config.topics} if config is not None else {}
    if body.topics:
        if config is None:
            raise ApiError(422, TOPICS_UNREADABLE, code="settings.topics_unreadable")
        unknown = [topic_id for topic_id in body.topics if topic_id not in known]
        if unknown:
            shown = ("、".join(i[:MAX_TOPIC_ID_CHARS] for i in unknown[:MAX_LISTED_IDS])
                     + ("…" if len(unknown) > MAX_LISTED_IDS else ""))
            raise ApiError(422, f"topics：不認得的主題 ID：{shown}", code="settings.unknown_topics",
                           params={"ids": shown, "count": len(unknown)})
    submitted = _parse_updated_at(body.updated_at)
    by = request.state.session.username
    now = _now(app)
    with write_session(app.state.write_engine) as session:
        damaged = False
        try:
            before = load_run_settings(session, defaults)
        except ValueError as exc:           # an unreadable row can only be replaced: no stamp to compare
            damaged, before = True, defaults_as_settings(defaults)
            print(f"[api] 設定資料損壞，這次儲存會取代它：{redact(f'{type(exc).__name__}: {exc}')}", file=sys.stderr)
        if not damaged and before.updated_at != submitted:
            raise ApiError(409, STALE, code="settings.stale")
        merged = {**before.topic_enabled, **body.topics}
        for topic_id in [t for t in merged if t in known]:          # a switch equal to the default is not stored
            if merged[topic_id] == (known[topic_id].priority in defaults.default_enabled_priorities):
                del merged[topic_id]
        new = RunSettings(
            enabled=body.schedule.enabled, weekday=body.schedule.weekday, hour=body.schedule.hour,
            minute=body.schedule.minute, monthly_ai_budget_usd=body.limits.monthly_ai_budget_usd,
            max_searches_per_run=body.limits.max_searches_per_run,
            max_cost_usd_per_run=body.limits.max_cost_usd_per_run, topic_enabled=merged,
            schedule_since=before.schedule_since, updated_at=before.updated_at)
        try:
            saved = save_run_settings(session, new, by=by, now=now, defaults=defaults, damaged_ok=damaged)
        except ValueError as exc:
            raise ApiError(422, str(exc), code=getattr(exc, "code", "") or "request.invalid",
                           params=getattr(exc, "params", None)) from None
        topics_changed = sum(topic_is_enabled(t, before, defaults) != topic_is_enabled(t, saved, defaults)
                             for t in known.values())
        changed = _changed_fields(before, saved, topics_changed)
        session.add(ActivityLog(
            step="settings_update", status="ok",
            reason=redact(f"改了：{'、'.join(changed) if changed else '沒有欄位變更'} | by {by}"
                          + (" | 取代了損壞的設定資料" if damaged else ""))))
    return _state(app)


def run_now(body: RunNowBody, request: Request) -> dict:
    """Start one collection now (the child process runs it; this answers at once with the new row)."""
    app = request.app
    if app.state.scheduler is None:
        raise ApiError(501, NO_SCHEDULER, code="settings.no_scheduler")
    if not key_present("TAVILY_API_KEY"):
        raise ApiError(501, NO_SEARCH_KEY, code="settings.no_search_key")
    if not key_present("ANTHROPIC_API_KEY"):
        raise ApiError(501, NO_AI_KEY, code="settings.no_ai_key")
    now = _now(app)
    with Session(app.state.engine) as session:
        _load_or_damaged(app, session, _defaults(app))      # a run would fail on a settings row it cannot read
    status = _budget(app, now)
    if status["exceeded"]:
        raise ApiError(429, exceeded_message(status), code=BUDGET_CODE, params=exceeded_params(status))
    by = request.state.session.username
    try:
        row = start_run(app.state.write_engine, trigger="manual", slot=None, by=by, now=now,
                        spawn=lambda row_id: app.state.spawn(row_id))
    except RunBusy:
        raise ApiError(409, ALREADY_RUNNING, code="settings.run_already_running") from None
    return {"run": _run_item(row)}


def register(app: FastAPI) -> None:
    login = [Depends(require_session)]
    # order matters: 401 before the cross-site checks, then JSON only
    write = [Depends(require_session), Depends(require_same_origin), Depends(require_json)]
    app.add_api_route("/api/settings", get_settings, methods=["GET"], tags=["settings"], dependencies=login)
    app.add_api_route("/api/settings", save_settings, methods=["PUT"], tags=["settings"], dependencies=write)
    app.add_api_route("/api/settings/run-now", run_now, methods=["PUT"], tags=["settings"], dependencies=write,
                      status_code=202)
