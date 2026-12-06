"""Monthly AI budget (s23).

The month starts on the 1st at 00:00 Taiwan time. Only rows written by a real AI call count:
`activity_log.source` is the model name (claude-...). The aggregate rows that filter, summarize and
the pipeline write (source empty) also carry cost_usd, so adding everything would count twice.

The limit is the value saved on the settings page (app_settings "run"), else config/schedule.toml.
`llm._call` checks it before every call, so filtering, summaries, newsletters and English versions are
all stopped. Datetimes in the database are UTC without a time zone, like the other tables.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from mir.db import RUN_SETTINGS_KEY, ActivityLog, AppSetting, get_engine
from mir.settings import load_schedule_settings

MODEL_PREFIX = "claude-"        # activity_log.source of a real AI call


def _now_utc(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    return now if now.tzinfo else now.replace(tzinfo=UTC)


def month_start_utc(now: datetime, tz: str = "Asia/Taipei") -> datetime:
    """Start of the month containing `now` in zone `tz`, as UTC without a time zone."""
    local = _now_utc(now).astimezone(ZoneInfo(tz))
    start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(UTC).replace(tzinfo=None)


def month_spent_usd(engine=None, now: datetime | None = None) -> float:
    """US$ spent on AI calls since the start of this month (Taiwan time)."""
    engine = engine or get_engine()
    since = month_start_utc(_now_utc(now), load_schedule_settings().timezone)
    with Session(engine) as session:
        total = session.scalar(select(func.sum(ActivityLog.cost_usd)).where(
            ActivityLog.source.like(f"{MODEL_PREFIX}%"), ActivityLog.created_at >= since))
    return float(total or 0.0)


def monthly_limit_usd(engine=None) -> float:
    """The limit from the settings page, else the default in config/schedule.toml.
    A saved value that is not a number of 0 or more raises ValueError."""
    engine = engine or get_engine()
    try:
        with Session(engine) as session:
            value = session.scalar(select(AppSetting.value).where(AppSetting.key == RUN_SETTINGS_KEY))
    except OperationalError as exc:
        if "no such table" not in str(exc.orig):      # a database from before s23 has no settings: use the default
            raise
        value = None
    saved = value.get("monthly_ai_budget_usd") if isinstance(value, dict) else None
    if saved is None:                                  # nothing saved for the limit: the config default
        return load_schedule_settings().monthly_ai_budget_usd
    if isinstance(saved, bool) or not isinstance(saved, (int, float)) or not math.isfinite(saved) or saved < 0:
        # a damaged value must not quietly turn into the default limit (hard rule 8)
        raise ValueError("app_settings 的 monthly_ai_budget_usd 格式錯誤（要是 0 以上的數字）")
    return float(saved)


def budget_status(engine=None, now: datetime | None = None) -> dict:
    engine = engine or get_engine()
    spent = month_spent_usd(engine, now)
    limit = monthly_limit_usd(engine)
    return {"month_spent_usd": round(spent, 6), "monthly_limit_usd": limit, "exceeded": spent >= limit}


DAILY_CODE = "budget.daily_exceeded"         # the 24-hour caps of the newsletter and the English version
BUDGET_CODE = "budget.monthly_exceeded"      # i18n: the code of every "this month's AI limit is used up" answer


def exceeded_params(status: dict) -> dict:
    """Display values of the limit message, for the dashboard to put in its own sentence."""
    return {"spent_usd": f"{status['month_spent_usd']:.2f}", "limit_usd": f"{status['monthly_limit_usd']:g}"}


def exceeded_message(status: dict) -> str:
    return (f"本月 AI 花費 US${status['month_spent_usd']:.2f} 已達上限 US${status['monthly_limit_usd']:g}，"
            "停止呼叫 AI")
