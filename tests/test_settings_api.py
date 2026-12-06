"""s23 Task A1: the settings API (GET /api/settings, PUT /api/settings, PUT /api/settings/run-now).

Fake keyword loader, fake spawn, temporary SQLite: no network, no cost, no real .env or data.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from zoneinfo import ZoneInfo

from mir import scheduler
from mir.api import routes_settings
from mir.app_settings import load_run_settings
from mir.db import ActivityLog, AppSetting, ScheduledRun
from mir.keywords import KeywordConfig, KeywordFileError, Topic
from mir.settings import load_schedule_settings
from tests.test_curate_api import CSRF, activity, make_client, mir_db, account  # noqa: F401
from tests.test_curate_api import lock_database

URL = "/api/settings"
RUN_NOW = "/api/settings/run-now"
DEFAULTS = load_schedule_settings()
SECRET_TEXT = "SECRET-FILE-CONTENT-ZZ"


def topic(topic_id: str, priority: str, name: str) -> Topic:
    return Topic(id=topic_id, category="Market Trend", subcategory="", topic_en=topic_id, topic_zh=name,
                 keywords_en=("x",), keywords_zh=(), priority=priority, product_lines=(), readers=(), note="")


KEYWORDS = KeywordConfig(topics=[topic("MT-01", "P1", "主題一"), topic("MT-02", "P2", "主題二"),
                                 topic("MT-03", "P1", "主題三")], product_lines=[], exclusions=[])


class FakeSpawn:
    def __init__(self, pid: int = 4242):
        self.pid, self.calls = pid, []

    def __call__(self, row_id: int) -> int:
        self.calls.append(row_id)
        return self.pid


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    """No key anywhere unless a test says so (the real .env is never read)."""
    monkeypatch.setattr(routes_settings, "key_present", lambda name: False)


@pytest.fixture
def client(make_client):
    c = make_client()
    c.app.state.keyword_loader = lambda: KEYWORDS
    c.app.state.spawn = FakeSpawn()
    return c


@pytest.fixture
def live(client, monkeypatch):
    """A client of a server that runs the scheduler and has a Tavily key (the run-now conditions)."""
    client.app.state.scheduler = object()
    monkeypatch.setattr(routes_settings, "key_present", lambda name: True)
    return client


def get(client) -> dict:
    r = client.get(URL)
    assert r.status_code == 200, r.text
    return r.json()


def body_from(state: dict, **changes) -> dict:
    """A valid PUT body that keeps what GET shows; `changes` replace whole top-level parts."""
    body = {"schedule": {k: state["schedule"][k] for k in ("enabled", "weekday", "hour", "minute")},
            "limits": dict(state["limits"]),
            "topics": {t["id"]: t["enabled"] for t in state["topics"]},
            "updated_at": state["updated_at"]}
    body.update(changes)
    return body


def put(client, body: dict, **kwargs):
    return client.put(URL, json=body, headers=CSRF, **kwargs)


def stored(client):
    with Session(client.app.state.engine) as session:
        return load_run_settings(session, DEFAULTS)


def add_ai_spend(client, usd: float) -> None:
    with Session(client.app.state.engine) as session, session.begin():
        session.add(ActivityLog(step="filter_item", source="claude-haiku-5-5", cost_usd=usd, status="ok",
                                created_at=datetime.now(UTC).replace(tzinfo=None)))


# ---------- login, cross-site checks, JSON ----------

def test_get_requires_login(make_client):
    client = make_client(log_in=False)
    r = client.get(URL)
    assert r.status_code == 401 and r.json() == {"detail": "請先登入", "code": "auth.not_logged_in"}


@pytest.mark.parametrize("url", [URL, RUN_NOW])
def test_put_requires_login(make_client, url):
    client = make_client(log_in=False)
    r = client.put(url, json={}, headers=CSRF)
    assert r.status_code == 401


@pytest.mark.parametrize("headers", [{}, {"Origin": "https://evil.example"},
                                     {**CSRF, "Origin": "https://evil.example"}])
@pytest.mark.parametrize("url", [URL, RUN_NOW])
def test_put_requires_same_origin(live, url, headers):
    spawn = live.app.state.spawn
    r = live.put(url, json=body_from(get(live)) if url == URL else {}, headers=headers)
    assert r.status_code == 403
    assert spawn.calls == [] and activity(live, "settings_update", "run_now") == []
    assert stored(live).updated_at is None


@pytest.mark.parametrize("url", [URL, RUN_NOW])
@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data"])
def test_put_requires_json(live, url, content_type):
    r = live.put(url, content=json.dumps({}), headers={**CSRF, "Content-Type": content_type})
    assert r.status_code == 415
    assert live.app.state.spawn.calls == []


def test_trailing_slash_is_404(client):
    assert client.get(URL + "/").status_code == 404
    assert client.put(RUN_NOW + "/", json={}, headers=CSRF).status_code == 404


# ---------- GET ----------

def test_get_settings_defaults(client):
    state = get(client)
    assert state["schedule"] == {"enabled": False, "weekday": 0, "hour": 3, "minute": 0, "timezone": "Asia/Taipei"}
    assert state["limits"] == {"monthly_ai_budget_usd": 10.0, "max_searches_per_run": 150,
                               "max_cost_usd_per_run": 3.0}
    assert state["topics"] == [{"id": "MT-01", "name_zh": "主題一", "priority": "P1", "enabled": True},
                               {"id": "MT-02", "name_zh": "主題二", "priority": "P2", "enabled": False},
                               {"id": "MT-03", "name_zh": "主題三", "priority": "P1", "enabled": True}]
    assert state["topics_error"] is None
    assert state["budget"] == {"month_spent_usd": 0.0, "monthly_limit_usd": 10.0, "exceeded": False}
    assert state["scheduler_active"] is False
    assert state["has_search_key"] is False and state["has_ai_key"] is False
    assert state["next_run_at"] is None and state["running"] is False and state["runs"] == []
    assert state["updated_at"] is None


def test_get_reports_scheduler_active_and_keys(client, monkeypatch):
    client.app.state.scheduler = object()
    monkeypatch.setattr(routes_settings, "key_present", lambda name: name == "TAVILY_API_KEY")
    state = get(client)
    assert state["scheduler_active"] is True
    assert state["has_search_key"] is True and state["has_ai_key"] is False


def test_key_flags_use_the_environment_and_never_return_the_value(client, monkeypatch):
    monkeypatch.undo()                                   # the real key_present, not the autouse fake
    secret_tavily, secret_ai = "tv" + "ly-" + "q" * 24, "sk" + "-ant-" + "w" * 24
    monkeypatch.setenv("TAVILY_API_KEY", secret_tavily)
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret_ai)
    r = client.get(URL)
    assert r.status_code == 200
    assert r.json()["has_search_key"] is True and r.json()["has_ai_key"] is True
    assert secret_tavily not in r.text and secret_ai not in r.text
    monkeypatch.setenv("TAVILY_API_KEY", "  ")
    monkeypatch.setattr(scheduler, "load_dotenv", lambda *a, **k: None)     # no .env on this machine
    assert client.get(URL).json()["has_search_key"] is False


def test_budget_in_get(client):
    add_ai_spend(client, 11.0)
    budget = get(client)["budget"]
    assert budget["exceeded"] is True and budget["month_spent_usd"] == 11.0 and budget["monthly_limit_usd"] == 10.0


def test_topics_error_when_the_keywords_cannot_be_read(client, capsys):
    def broken():
        raise KeywordFileError(f"bad file: {SECRET_TEXT}")
    client.app.state.keyword_loader = broken
    r = client.get(URL)
    assert r.status_code == 200
    state = r.json()
    assert state["topics"] == [] and isinstance(state["topics_error"], str) and state["topics_error"]
    assert SECRET_TEXT not in r.text                       # no file content on the page
    assert state["schedule"]["hour"] == 3                  # the rest of the page still works
    # saving without topics still works; naming a topic cannot be checked, so it is refused
    assert put(client, body_from(state, topics={})).status_code == 200
    refused = put(client, body_from(get(client), topics={"MT-01": False}))
    assert refused.status_code == 422 and isinstance(refused.json()["detail"], str)
    assert SECRET_TEXT not in refused.text


def test_runs_latest_ten_newest_first_with_iso_times(client):
    t0 = datetime(2026, 12, 1, 3, 0)
    statuses = ["ok", "error", "interrupted", "skipped", "running"] * 3
    with Session(client.app.state.engine) as session, session.begin():
        for i, status in enumerate(statuses):
            session.add(ScheduledRun(trigger="schedule" if i % 2 else "manual", status=status, run_id=f"run{i}",
                                     started_at=t0 + timedelta(hours=i),
                                     finished_at=None if status == "running" else t0 + timedelta(hours=i, minutes=5),
                                     message=f"m{i}"))
    state = get(client)
    runs = state["runs"]
    assert len(runs) == 10 and [r["message"] for r in runs] == [f"m{i}" for i in range(14, 4, -1)]
    assert runs[0]["started_at"] == "2026-12-01T17:00:00Z" and runs[0]["finished_at"] is None
    assert runs[1]["finished_at"] == "2026-12-01T16:05:00Z"
    assert {r["status"] for r in runs} <= {"running", "ok", "error", "interrupted", "skipped"}
    assert set(runs[0]) == {"id", "trigger", "status", "run_id", "started_at", "finished_at", "message",
                           "message_code", "message_params"}
    assert state["running"] is True


# ---------- PUT /api/settings ----------

def test_put_settings_round_trip(live):
    client = live
    before = get(client)
    body = body_from(before, schedule={"enabled": True, "weekday": 2, "hour": 5, "minute": 30},
                     limits={"monthly_ai_budget_usd": 7.5, "max_searches_per_run": 40, "max_cost_usd_per_run": 1.5})
    body["topics"]["MT-02"] = True
    r = put(client, body)
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved == get(client)                              # the answer is the whole GET content
    assert saved["schedule"] == {"enabled": True, "weekday": 2, "hour": 5, "minute": 30, "timezone": "Asia/Taipei"}
    assert saved["limits"]["monthly_ai_budget_usd"] == 7.5 and saved["limits"]["max_searches_per_run"] == 40
    assert saved["budget"]["monthly_limit_usd"] == 7.5
    assert next(t for t in saved["topics"] if t["id"] == "MT-02")["enabled"] is True
    assert saved["updated_at"] and saved["updated_at"] != before["updated_at"]
    assert saved["updated_at"].endswith("Z") and "." in saved["updated_at"]            # milliseconds
    assert saved["next_run_at"] is not None
    with Session(client.app.state.engine) as session:
        assert session.get(AppSetting, "run").updated_by == client.app.state.settings.admin_username
    [row] = activity(client, "settings_update")
    assert row.status == "ok"
    for name in ("schedule.weekday", "schedule.hour", "schedule.minute", "schedule.enabled",
                 "limits.monthly_ai_budget_usd", "limits.max_searches_per_run", "limits.max_cost_usd_per_run",
                 "topics"):
        assert name in row.reason
    assert "7.5" not in row.reason and "MT-02" not in row.reason          # field names only, no values


def test_put_logs_only_the_fields_that_changed(client):
    body = body_from(get(client))
    body["schedule"]["hour"] = 4
    assert put(client, body).status_code == 200
    [row] = activity(client, "settings_update")
    assert "schedule.hour" in row.reason and "limits" not in row.reason and "topics" not in row.reason


def test_put_stores_only_topics_that_differ_from_the_defaults(client):
    state = get(client)
    body = body_from(state)                        # the page sends every topic, most equal to the default
    body["topics"]["MT-02"] = True                 # P2 default off -> on
    body["topics"]["MT-03"] = False                # P1 default on -> off
    assert put(client, body).status_code == 200
    assert stored(client).topic_enabled == {"MT-02": True, "MT-03": False}
    again = body_from(get(client))
    again["topics"]["MT-02"] = False               # back to the default: no entry left
    assert put(client, again).status_code == 200
    assert stored(client).topic_enabled == {"MT-03": False}


def test_put_partial_topics_keep_the_other_saved_switches(client):
    first = body_from(get(client), topics={"MT-02": True})
    assert put(client, first).status_code == 200
    second = body_from(get(client), topics={"MT-03": False})
    assert put(client, second).status_code == 200
    assert stored(client).topic_enabled == {"MT-02": True, "MT-03": False}


def test_put_without_topics_key_keeps_the_topic_switches(client):
    assert put(client, body_from(get(client), topics={"MT-02": True})).status_code == 200
    body = body_from(get(client))
    del body["topics"]
    assert put(client, body).status_code == 200
    assert stored(client).topic_enabled == {"MT-02": True}


def test_put_settings_stale_updated_at_409(client):
    first = get(client)                                    # updated_at is null: nothing saved yet
    tab_a = body_from(first, schedule={"enabled": True, "weekday": 1, "hour": 4, "minute": 0})
    tab_b = body_from(first, schedule={"enabled": True, "weekday": 3, "hour": 6, "minute": 0})
    assert put(client, tab_a).status_code == 200
    r = put(client, tab_b)                                 # the second tab still holds null
    assert r.status_code == 409 and r.json() == {"detail": "設定已被其他人修改，請重新載入", "code": "settings.stale"}
    assert stored(client).weekday == 1 and stored(client).hour == 4        # the first save was not overwritten
    assert len(activity(client, "settings_update")) == 1
    current = get(client)
    stale = body_from(current, updated_at="2020-01-01T00:00:00.000Z")
    assert put(client, stale).status_code == 409
    assert put(client, body_from(current, schedule={"enabled": True, "weekday": 3, "hour": 6, "minute": 0})
               ).status_code == 200
    # a body that says "never saved" after something was saved is also stale
    assert put(client, body_from(current, updated_at=None)).status_code == 409


def test_put_with_an_updated_at_when_nothing_is_saved_is_409(client):
    r = put(client, body_from(get(client), updated_at="2026-12-01T00:00:00.000Z"))
    assert r.status_code == 409


def test_put_bad_updated_at_is_422(client):
    r = put(client, body_from(get(client), updated_at="yesterday"))
    assert r.status_code == 422 and "updated_at" in r.json()["detail"]


BAD_CASES = [
    ("schedule", "weekday", 7), ("schedule", "weekday", -1), ("schedule", "hour", 24),
    ("schedule", "minute", 60), ("schedule", "weekday", "3"), ("schedule", "hour", 3.5),
    ("schedule", "enabled", "yes"),
    ("limits", "max_searches_per_run", 0), ("limits", "max_searches_per_run", 1001),
    ("limits", "monthly_ai_budget_usd", -1), ("limits", "monthly_ai_budget_usd", 1001),
    ("limits", "max_cost_usd_per_run", 0), ("limits", "max_cost_usd_per_run", 0.05),
    ("limits", "max_cost_usd_per_run", 51), ("limits", "max_cost_usd_per_run", "3"),
]


@pytest.mark.parametrize("part, field, value", BAD_CASES)
def test_put_settings_validation_422(client, part, field, value):
    body = body_from(get(client))
    body[part][field] = value
    r = put(client, body)
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert isinstance(detail, str) and field in detail
    assert stored(client).updated_at is None and activity(client, "settings_update") == []


@pytest.mark.parametrize("topics", [{"NOPE-99": True}, {"MT-01": "yes"}])
def test_put_settings_unknown_topic_or_bad_switch_422(client, topics):
    r = put(client, body_from(get(client), topics=topics))
    assert r.status_code == 422 and isinstance(r.json()["detail"], str) and "topics" in r.json()["detail"]
    assert stored(client).updated_at is None


@pytest.mark.parametrize("mutate", [
    lambda b: b.pop("schedule"), lambda b: b.pop("limits"), lambda b: b.pop("updated_at"),
    lambda b: b["schedule"].pop("hour"), lambda b: b["schedule"].update(timezone="UTC"),
    lambda b: b.update(extra=1), lambda b: b["limits"].pop("max_cost_usd_per_run"),
])
def test_put_settings_shape_errors_422_with_a_string(client, mutate):
    body = body_from(get(client))
    mutate(body)
    r = put(client, body)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    assert stored(client).updated_at is None


def test_put_unknown_topic_names_the_id(client):
    r = put(client, body_from(get(client), topics={"NOPE-99": True}))
    assert "NOPE-99" in r.json()["detail"]


def test_put_next_run_at_follows_the_schedule(live):
    client = live
    now = datetime.fromtimestamp(client.app.state.clock(), UTC)
    off = get(client)
    assert off["next_run_at"] is None
    saved = put(client, body_from(off, schedule={"enabled": True, "weekday": 0, "hour": 3, "minute": 0})).json()
    nxt = datetime.fromisoformat(saved["next_run_at"].replace("Z", "+00:00"))
    assert saved["next_run_at"].endswith("Z") and nxt > now and nxt - now <= timedelta(days=7)
    taipei = nxt.astimezone(ZoneInfo("Asia/Taipei"))
    assert (taipei.weekday(), taipei.hour, taipei.minute) == (0, 3, 0)
    off_again = put(client, body_from(saved, schedule={"enabled": False, "weekday": 0, "hour": 3, "minute": 0}))
    assert off_again.json()["next_run_at"] is None


def test_put_busy_database_gives_503(make_client, mir_db):
    client = make_client(write_busy_seconds=0.2)
    client.app.state.keyword_loader = lambda: KEYWORDS
    body = body_from(get(client))
    lock = lock_database(mir_db)
    try:
        r = put(client, body)
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    assert r.status_code == 503 and r.headers["retry-after"] == "60"
    assert stored(client).updated_at is None
    assert put(client, body).status_code == 200


# ---------- PUT /api/settings/run-now ----------

def run_now(client, body=None):
    return client.put(RUN_NOW, json={} if body is None else body, headers=CSRF)


def test_run_now_501_without_scheduler(client, monkeypatch):
    monkeypatch.setattr(routes_settings, "key_present", lambda name: True)
    r = run_now(client)
    assert r.status_code == 501 and r.json() == {"detail": "伺服器沒有開啟排程（MIR_SCHEDULER）", "code": "settings.no_scheduler"}
    assert client.app.state.spawn.calls == []


def test_run_now_501_without_tavily_key(client, monkeypatch):
    client.app.state.scheduler = object()
    monkeypatch.setattr(routes_settings, "key_present", lambda name: name != "TAVILY_API_KEY")
    r = run_now(client)
    assert r.status_code == 501 and r.json() == {"detail": "伺服器沒有設定 Tavily key", "code": "settings.no_search_key"}
    assert client.app.state.spawn.calls == []


def test_run_now_429_over_budget(live):
    add_ai_spend(live, 12.0)
    r = run_now(live)
    assert r.status_code == 429 and "本月 AI 花費" in r.json()["detail"]
    assert live.app.state.spawn.calls == []
    with Session(live.app.state.engine) as session:
        assert session.scalars(select(ScheduledRun)).all() == []


def test_run_now_409_when_running(live):
    with Session(live.app.state.engine) as session, session.begin():
        session.add(ScheduledRun(trigger="schedule", status="running", pid=9, started_at=datetime.now(UTC).replace(tzinfo=None)))
    r = run_now(live)
    assert r.status_code == 409 and r.json() == {"detail": "已經有一次蒐集在執行", "code": "settings.run_already_running"}
    assert live.app.state.spawn.calls == []


def test_run_now_202_spawns(live):
    r = run_now(live)
    assert r.status_code == 202, r.text
    run = r.json()["run"]
    assert set(run) == {"id", "trigger", "status", "run_id", "started_at", "finished_at", "message",
                       "message_code", "message_params"}
    assert run["trigger"] == "manual" and run["status"] == "running" and run["finished_at"] is None
    assert run["started_at"].endswith("Z")
    assert live.app.state.spawn.calls == [run["id"]]
    with Session(live.app.state.engine) as session:
        row = session.get(ScheduledRun, run["id"])
        assert row.pid == 4242 and row.slot is None and row.requested_by == live.app.state.settings.admin_username
    state = get(live)
    assert state["running"] is True and state["runs"][0]["id"] == run["id"]
    [logged] = activity(live, "run_now")
    assert logged.status == "ok" and live.app.state.settings.admin_username in logged.reason
    assert activity(live, "scheduled_run_start")
    assert run_now(live).status_code == 409                        # a second press while it runs


def test_run_now_spawn_failure_is_not_silent(live):
    def broken(_row_id):
        raise OSError("cannot start")
    live.app.state.spawn = broken
    r = run_now(live)
    assert r.status_code == 500 and isinstance(r.json()["detail"], str)
    [row] = live.get(URL).json()["runs"]
    assert row["status"] == "error" and "cannot start" in row["message"]
    assert get(live)["running"] is False


def test_run_now_body_must_be_empty(live):
    r = run_now(live, {"x": 1})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    assert live.app.state.spawn.calls == []


# ---------- review fixes ----------

def test_run_now_501_without_ai_key(client, monkeypatch):
    client.app.state.scheduler = object()
    monkeypatch.setattr(routes_settings, "key_present", lambda name: name != "ANTHROPIC_API_KEY")
    r = run_now(client)
    assert r.status_code == 501 and r.json() == {"detail": "伺服器沒有設定 AI key（ANTHROPIC_API_KEY）", "code": "settings.no_ai_key"}
    assert client.app.state.spawn.calls == []


def test_run_now_checks_the_tavily_key_before_the_ai_key(client, monkeypatch):
    client.app.state.scheduler = object()
    monkeypatch.setattr(routes_settings, "key_present", lambda name: False)
    assert run_now(client).json() == {"detail": "伺服器沒有設定 Tavily key", "code": "settings.no_search_key"}


def test_next_run_at_is_null_when_the_server_has_no_scheduler(client):
    saved = put(client, body_from(get(client), schedule={"enabled": True, "weekday": 0, "hour": 3, "minute": 0})).json()
    assert saved["schedule"]["enabled"] is True and saved["scheduler_active"] is False
    assert saved["next_run_at"] is None


def test_next_run_at_is_a_slot_that_is_still_due(live):
    """Switched on a week ago, nothing has run yet: the due slot is what happens next (the loop starts it)."""
    now = datetime.now(UTC).replace(tzinfo=None)
    with Session(live.app.state.engine) as session, session.begin():
        session.add(AppSetting(key="run", value={"enabled": True, "weekday": 0, "hour": 3, "minute": 0,
                                                 "schedule_since": (now - timedelta(days=30)).isoformat()},
                               updated_at=now - timedelta(days=30), updated_by="x"))
    live.app.state.scheduler = type("Loop", (), {"started_at": now - timedelta(days=30)})()
    nxt = datetime.fromisoformat(get(live)["next_run_at"].replace("Z", "+00:00")).replace(tzinfo=None)
    assert now - timedelta(days=7) <= nxt <= now                       # the latest slot, already past
    with Session(live.app.state.engine) as session, session.begin():
        session.add(ScheduledRun(trigger="schedule", slot=nxt, status="ok", started_at=nxt))
    later = datetime.fromisoformat(get(live)["next_run_at"].replace("Z", "+00:00")).replace(tzinfo=None)
    assert later == nxt + timedelta(days=7)


@pytest.mark.parametrize("field", ["monthly_ai_budget_usd", "max_cost_usd_per_run", "max_searches_per_run"])
def test_a_huge_number_is_422_not_500(client, field):
    body = body_from(get(client))
    body["limits"][field] = 10 ** 400
    r = put(client, body)
    assert r.status_code == 422 and field in r.json()["detail"]
    assert stored(client).updated_at is None


def test_topics_keys_are_bounded(client):
    long_id = "T" * 33
    r = put(client, body_from(get(client), topics={long_id: True}))
    assert r.status_code == 422 and isinstance(r.json()["detail"], str) and long_id not in r.json()["detail"]
    many = {f"X-{i}": True for i in range(501)}
    r = put(client, body_from(get(client), topics=many))
    assert r.status_code == 422 and "topics" in r.json()["detail"]
    r = put(client, body_from(get(client), topics={"Z" * 32: True}))
    assert r.status_code == 422 and "Z" * 32 in r.json()["detail"]        # the longest allowed ID is echoed whole


def damage(client) -> None:
    with Session(client.app.state.engine) as session, session.begin():
        session.add(AppSetting(key="run", value={"hour": "late", "weekday": SECRET_TEXT},
                               updated_at=datetime(2026, 12, 1, 0, 0), updated_by="x"))


def test_get_with_a_damaged_row_is_500_with_a_clear_message(client):
    damage(client)
    r = client.get(URL)
    assert r.status_code == 500 and r.json() == {"detail": "設定資料損壞，請聯絡維護人員（重新儲存設定可取代）", "code": "settings.damaged"}
    assert SECRET_TEXT not in r.text


def test_damaged_row_is_logged_once_per_distinct_message(client):
    damage(client)
    for _ in range(3):
        assert client.get(URL).status_code == 500
    assert len(activity(client, "settings_damaged")) == 1              # not one row per page load
    with Session(client.app.state.engine) as session, session.begin():  # a different damage is a new message
        row = session.get(AppSetting, "run")
        row.value = {"hour": "other", "weekday": 1}
    assert client.get(URL).status_code == 500
    assert len(activity(client, "settings_damaged")) == 2
    assert client.get(URL).status_code == 500
    assert len(activity(client, "settings_damaged")) == 2


def test_negative_monthly_limit_is_logged_once_not_per_page_load(client):
    """The settings row loads fine but the budget check raises: the memo must not be cleared in between."""
    with Session(client.app.state.engine) as session, session.begin():
        session.add(AppSetting(key="run", value={"monthly_ai_budget_usd": -1},
                               updated_at=datetime(2026, 12, 1, 0, 0), updated_by="x"))
    for _ in range(3):
        assert client.get(URL).status_code == 500
    assert len(activity(client, "settings_damaged")) == 1


def test_damaged_again_after_a_repair_is_logged_again(client):
    damage(client)
    assert client.get(URL).status_code == 500
    assert put(client, body_from(get_defaults_body(), updated_at=None)).status_code == 200
    assert client.get(URL).status_code == 200                           # readable: the memo is cleared
    with Session(client.app.state.engine) as session, session.begin():
        session.get(AppSetting, "run").value = {"hour": "late", "weekday": SECRET_TEXT}
    assert client.get(URL).status_code == 500
    assert len(activity(client, "settings_damaged")) == 2


def test_put_replaces_a_damaged_row_and_says_so(client):
    damage(client)
    good = body_from(get_defaults_body(), updated_at=None)
    r = put(client, good)
    assert r.status_code == 200, r.text
    assert r.json()["schedule"]["hour"] == 3 and r.json()["updated_at"]
    assert client.get(URL).status_code == 200                          # the page works again
    [row] = activity(client, "settings_update")
    assert "損壞" in row.reason and SECRET_TEXT not in row.reason


def get_defaults_body() -> dict:
    return {"schedule": {"enabled": False, "weekday": 0, "hour": 3, "minute": 0, "timezone": "Asia/Taipei"},
            "limits": {"monthly_ai_budget_usd": 10.0, "max_searches_per_run": 150, "max_cost_usd_per_run": 3.0},
            "topics": [], "updated_at": None}


def test_run_now_with_a_damaged_row_is_500_with_the_same_message(live):
    damage(live)
    r = run_now(live)
    assert r.status_code == 500 and r.json() == {"detail": "設定資料損壞，請聯絡維護人員（重新儲存設定可取代）", "code": "settings.damaged"}
    assert live.app.state.spawn.calls == []


def test_two_saves_in_one_millisecond_get_different_stamps(client, monkeypatch):
    first = put(client, body_from(get(client))).json()
    monkeypatch.setattr(client.app.state, "clock", lambda: 1_800_000_000.0)       # a clock that stands still
    stamps = {first["updated_at"]}
    for _ in range(3):
        state = get(client)
        stamps.add(put(client, body_from(state)).json()["updated_at"])
    assert len(stamps) == 4
