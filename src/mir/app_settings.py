"""Settings the settings page saves (table app_settings, key "run") and which topics a run covers (s23).

Defaults come from config/schedule.toml; a saved row only holds what the page sent. Topic switches are
stored only for topics the user changed: the others follow `default_enabled_priorities`.
Datetimes are UTC without a time zone, like the other tables; `updated_at` has millisecond precision
because the page sends it back to detect a second tab that saved first.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from mir.coded import CodedError
from mir.db import RUN_SETTINGS_KEY, AppSetting
from mir.keywords import KeywordConfig, Topic
from mir.settings import ScheduleSettings, load_schedule_settings


@dataclass(frozen=True)
class RunSettings:
    enabled: bool
    weekday: int
    hour: int
    minute: int
    monthly_ai_budget_usd: float
    max_searches_per_run: int
    max_cost_usd_per_run: float
    topic_enabled: dict[str, bool]        # only topics the user changed; the others follow the defaults
    schedule_since: datetime | None       # last time the schedule was switched on or its time changed (UTC)
    updated_at: datetime | None


def _naive_utc(moment: datetime) -> datetime:
    """UTC without a time zone, cut to whole milliseconds."""
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC).replace(tzinfo=None)
    return moment.replace(microsecond=moment.microsecond // 1000 * 1000)


def _field(value: dict, key: str, kind: type | tuple, default):
    if key not in value or value[key] is None:
        return default
    found = value[key]
    if isinstance(found, bool) and kind is not bool:
        raise ValueError(f"app_settings 的 {key} 格式錯誤")
    if not isinstance(found, kind):
        raise ValueError(f"app_settings 的 {key} 格式錯誤")
    return found


def defaults_as_settings(defaults: ScheduleSettings) -> RunSettings:
    return RunSettings(
        enabled=defaults.enabled, weekday=defaults.weekday, hour=defaults.hour, minute=defaults.minute,
        monthly_ai_budget_usd=defaults.monthly_ai_budget_usd, max_searches_per_run=defaults.max_searches_per_run,
        max_cost_usd_per_run=defaults.max_cost_usd_per_run, topic_enabled={}, schedule_since=None, updated_at=None)


def load_run_settings(session: Session, defaults: ScheduleSettings) -> RunSettings:
    """The saved settings; whatever is not saved comes from `defaults`. No row = all defaults."""
    row = session.get(AppSetting, RUN_SETTINGS_KEY)
    base = defaults_as_settings(defaults)
    if row is None:
        return base
    value = row.value if isinstance(row.value, dict) else {}
    topics = _field(value, "topic_enabled", dict, {})
    if not all(isinstance(k, str) and isinstance(v, bool) for k, v in topics.items()):
        raise ValueError("app_settings 的 topic_enabled 格式錯誤")
    since = _field(value, "schedule_since", str, None)
    try:
        since_dt = datetime.fromisoformat(since) if since else None
    except ValueError as exc:
        raise ValueError("app_settings 的 schedule_since 格式錯誤") from exc
    return RunSettings(
        enabled=_field(value, "enabled", bool, base.enabled),
        weekday=_field(value, "weekday", int, base.weekday),
        hour=_field(value, "hour", int, base.hour),
        minute=_field(value, "minute", int, base.minute),
        monthly_ai_budget_usd=float(_field(value, "monthly_ai_budget_usd", (int, float),
                                           base.monthly_ai_budget_usd)),
        max_searches_per_run=_field(value, "max_searches_per_run", int, base.max_searches_per_run),
        max_cost_usd_per_run=float(_field(value, "max_cost_usd_per_run", (int, float), base.max_cost_usd_per_run)),
        topic_enabled=dict(topics),
        schedule_since=_naive_utc(since_dt) if since_dt else None,
        updated_at=_naive_utc(row.updated_at) if row.updated_at else None,
    )


class SettingValueError(CodedError, ValueError):
    """A value the settings page may not save. The message names the field; `code` and `params` (i18n:
    settings.int_range / number_range / not_bool / bad_topics with field, low, high) say it in the page's language."""


def _check_int(name: str, value, low: int, high: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise SettingValueError(f"{name} 必須是 {low} 到 {high} 的整數", code="settings.int_range",
                                params={"field": name, "low": low, "high": high})


def _check_number(name: str, value, low: float, high: float) -> None:
    try:
        ok = (not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
              and low <= value <= high)
    except OverflowError:                        # an integer too large to be a float
        ok = False
    if not ok:
        raise SettingValueError(f"{name} 必須是 {low:g} 到 {high:g} 的數字", code="settings.number_range",
                                params={"field": name, "low": low, "high": high})


def validate_run_settings(new: RunSettings) -> None:
    """Raise ValueError (naming the field) when a value is outside what the settings page allows."""
    if not isinstance(new.enabled, bool):
        raise SettingValueError("enabled 必須是 true 或 false", code="settings.not_bool", params={"field": "enabled"})
    _check_int("weekday", new.weekday, 0, 6)
    _check_int("hour", new.hour, 0, 23)
    _check_int("minute", new.minute, 0, 59)
    _check_number("monthly_ai_budget_usd", new.monthly_ai_budget_usd, 0, 1000)
    _check_int("max_searches_per_run", new.max_searches_per_run, 1, 1000)
    _check_number("max_cost_usd_per_run", new.max_cost_usd_per_run, 0.1, 50)
    if not isinstance(new.topic_enabled, dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in new.topic_enabled.items()):
        raise SettingValueError("topic_enabled 必須是 主題 ID → true/false", code="settings.bad_topics")


def save_run_settings(session: Session, new: RunSettings, *, by: str, now: datetime,
                      defaults: ScheduleSettings | None = None, damaged_ok: bool = False) -> RunSettings:
    """Save `new` in the caller's transaction and return what was saved.

    Raises ValueError (nothing written) when a value is out of range: weekday 0-6, hour 0-23, minute 0-59,
    monthly 0-1000, max_searches 1-1000, max_cost 0.1-50.

    `schedule_since` is not taken from `new`: it becomes `now` when the schedule goes from off to on or
    its weekday / hour / minute changes, and stays as it was otherwise (so switching the schedule on
    never runs a time slot that has already passed). `updated_at` becomes `now`, but never the same as or
    earlier than the stamp before (at least 1 ms later), so two saves can always be told apart.

    A saved row that cannot be read raises ValueError, unless `damaged_ok`: then it is replaced as if
    nothing had been saved (the caller says so in its log)."""
    validate_run_settings(new)
    defaults = defaults or load_schedule_settings()
    try:
        before = load_run_settings(session, defaults)
    except ValueError:
        if not damaged_ok:
            raise
        before = defaults_as_settings(defaults)
    moment = _naive_utc(now)
    if before.updated_at is not None and moment <= before.updated_at:
        moment = before.updated_at + timedelta(milliseconds=1)
    restarted = ((new.enabled and not before.enabled)
                 or (new.weekday, new.hour, new.minute) != (before.weekday, before.hour, before.minute))
    since = moment if restarted else before.schedule_since
    value = {
        "enabled": new.enabled, "weekday": new.weekday, "hour": new.hour, "minute": new.minute,
        "monthly_ai_budget_usd": float(new.monthly_ai_budget_usd),
        "max_searches_per_run": new.max_searches_per_run,
        "max_cost_usd_per_run": float(new.max_cost_usd_per_run),
        "topic_enabled": dict(new.topic_enabled),
        "schedule_since": since.isoformat() if since else None,
    }
    row = session.get(AppSetting, RUN_SETTINGS_KEY)
    if row is None:
        session.add(AppSetting(key=RUN_SETTINGS_KEY, value=value, updated_at=moment, updated_by=by))
    else:
        row.value = value
        row.updated_at = moment
        row.updated_by = by
    session.flush()
    return RunSettings(
        enabled=new.enabled, weekday=new.weekday, hour=new.hour, minute=new.minute,
        monthly_ai_budget_usd=float(new.monthly_ai_budget_usd), max_searches_per_run=new.max_searches_per_run,
        max_cost_usd_per_run=float(new.max_cost_usd_per_run), topic_enabled=dict(new.topic_enabled),
        schedule_since=since, updated_at=moment)


def topic_is_enabled(topic: Topic, settings: RunSettings, defaults: ScheduleSettings) -> bool:
    if topic.id in settings.topic_enabled:
        return settings.topic_enabled[topic.id]
    return topic.priority in defaults.default_enabled_priorities


def effective_topics(config: KeywordConfig, settings: RunSettings, defaults: ScheduleSettings) -> list[Topic]:
    """The topics a run covers, in workbook order."""
    return [t for t in config.topics if topic_is_enabled(t, settings, defaults)]
