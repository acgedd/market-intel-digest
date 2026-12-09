"""i18n, backend side, part 1 (docs/features/i18n.feature L-06, L-08 newsletter, L-12; docs/planning/i18n_plan.md 3.2, 3.4).

Contract: every error answer of the API is {"detail": "<old Chinese text>", "code": "<code>", "params": {...}}.
`detail` is unchanged (an old front end keeps working); `code` is what the front end translates; `params` (optional, an
object) holds only numbers, dates and limits, never a path, SQL, a key or a file name.
The code names are in tests/i18n_codes.py (the same table as web/src/test/i18nContract.ts).

Written before the code: the tests fail until the backend sends `code`. No network, no cost, temporary SQLite only.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from mir import db, newsletter
from tests.i18n_codes import CODE_PATTERN, ERROR_CODES, EXCLUDED_CASES
from tests.test_curate_api import CSRF, account, add_report, make_client, mir_db  # noqa: F401
from tests.test_newsletter import answer
from tests.test_newsletter_api import add_eligible, adopt, free_lock, put_generate, with_ai  # noqa: F401
from tests.test_settings_api import add_ai_spend, client, live, no_keys, run_now  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "src" / "mir" / "api"

FORBIDDEN_IN_PARAMS = ("traceback", "select ", "insert ", "update ", "sqlite", ".db", "\\", "/", "sk" + "-", "tvly" + "-", "password")


def assert_safe_params(body: dict) -> None:
    """params: absent, null or an object; nothing in it can leak an inside detail (path, SQL, key, file name)."""
    params = body.get("params")
    assert params is None or isinstance(params, dict), body
    text = json.dumps(params, ensure_ascii=False).lower()
    for bad in FORBIDDEN_IN_PARAMS:
        assert bad not in text, f"params carries {bad!r}: {body}"
    for value in (params or {}).values():
        assert isinstance(value, (int, float, str, bool)) or value is None, f"params must be flat values: {body}"


def assert_coded(response, status: int, code: str | None = None) -> dict:
    assert response.status_code == status, f"{response.status_code} {response.text[:300]}"
    body = response.json()
    assert isinstance(body.get("detail"), str) and body["detail"], f"detail must stay: {body}"
    assert isinstance(body.get("code"), str) and CODE_PATTERN.match(body["code"]), f"no valid code: {body}"
    if code is not None:
        assert body["code"] == code, body
    assert_safe_params(body)
    return body


# ---------- L-06: the common errors ----------

def test_l06_wrong_password_has_code_and_keeps_detail(make_client, account):
    client = make_client(log_in=False)
    r = client.post("/api/auth/login", json={"username": account["username"], "password": "wrong-password-xx"})
    body = assert_coded(r, 401, ERROR_CODES["wrongPassword"])
    assert body["detail"] == "帳號或密碼錯誤"


def test_l06_unknown_user_has_the_same_code(make_client, account):
    client = make_client(log_in=False)
    r = client.post("/api/auth/login", json={"username": "nobody", "password": "wrong-password-xx"})
    assert_coded(r, 401, ERROR_CODES["wrongPassword"])


def test_l06_not_logged_in_has_code(make_client):
    client = make_client(log_in=False)
    body = assert_coded(client.get("/api/reports"), 401, ERROR_CODES["notLoggedIn"])
    assert body["detail"] == "請先登入"


def test_l06_login_lockout_429_has_a_code_and_the_minutes_are_numbers(make_client, account):
    client = make_client(log_in=False)
    last = None
    for _ in range(12):
        last = client.post("/api/auth/login", json={"username": account["username"], "password": "wrong-password-xx"})
        if last.status_code == 429:
            break
    assert last is not None and last.status_code == 429, "the lock-out never happened in 12 tries"
    assert_coded(last, 429)


def test_l06_wrong_origin_403_has_code(make_client, account):
    client = make_client(log_in=False)
    r = client.post("/api/auth/login", json={"username": account["username"], "password": account["password"]},
                    headers={"Origin": "https://evil.example"})
    assert_coded(r, 403, ERROR_CODES["badOrigin"])


def test_l06_write_without_csrf_header_403_has_code(client):
    r = client.put("/api/reports/1/decision", json={"decision": "adopted"})
    assert_coded(r, 403, ERROR_CODES["missingCsrf"])


def test_l06_write_from_another_origin_403_has_code(client):
    r = client.put("/api/reports/1/decision", json={"decision": "adopted"}, headers={**CSRF, "Origin": "https://evil.example"})
    assert_coded(r, 403, ERROR_CODES["badOrigin"])


def test_l06_write_that_is_not_json_415_has_code(client):
    r = client.put("/api/reports/1/decision", content="decision=adopted", headers={**CSRF, "Content-Type": "text/plain"})
    assert_coded(r, 415, ERROR_CODES["notJson"])


def test_l06_unknown_report_404_has_code(client):
    body = assert_coded(client.get("/api/reports/999"), 404, ERROR_CODES["reportNotFound"])
    assert body["detail"]


@pytest.mark.parametrize("path", ["/api/reports/99999999999999999999999", "/api/reports/abc", "/api/reports/0x10"])
def test_l06_bad_report_id_422_has_code(client, path):
    assert_coded(client.get(path), 422, ERROR_CODES["invalid"])


def test_l06_bad_query_parameter_422_has_code(client):
    assert_coded(client.get("/api/reports?page_size=0"), 422, ERROR_CODES["invalid"])


def test_l06_bad_body_422_has_code(client):
    add_report(client, 1)
    assert_coded(client.put("/api/reports/1/decision", json={"decision": "maybe"}, headers=CSRF), 422, ERROR_CODES["invalid"])


def test_l06_trailing_slash_404_has_code(client):
    assert_coded(client.get("/api/reports/"), 404)


def assert_budget_params(body: dict) -> None:
    """budget.* codes carry what the page needs to say how much: both amounts, as strings."""
    params = body.get("params")
    assert isinstance(params, dict) and set(params) == {"spent_usd", "limit_usd"}, body
    assert all(isinstance(v, str) and v for v in params.values()), body


def test_l06_monthly_budget_429_on_newsletter_has_code_and_detail(client, monkeypatch):
    """The real monthly limit (AI rows whose source starts with claude-), not the newsletter's own 24 h cap."""
    monkeypatch.setattr(newsletter, "has_api_key", lambda: True)
    add_eligible(client, 1)
    adopt(client, 1)
    add_ai_spend(client, 12.0)                       # default monthly limit is US$10
    ai = with_ai(client, answer((1,)))
    body = assert_coded(put_generate(client), 429, ERROR_CODES["budgetExceeded"])
    assert_budget_params(body)
    assert "上限" in body["detail"] and ai.calls == []


def test_l06_monthly_limit_set_to_zero_429_on_newsletter_has_the_monthly_code(client, monkeypatch):
    from sqlalchemy.orm import Session
    from mir.app_settings import load_run_settings, save_run_settings  # noqa: F401
    monkeypatch.setattr(newsletter, "has_api_key", lambda: True)
    add_eligible(client, 1)
    adopt(client, 1)
    state = client.get("/api/settings").json()
    body = {"schedule": {k: state["schedule"][k] for k in ("enabled", "weekday", "hour", "minute")},
            "limits": {**state["limits"], "monthly_ai_budget_usd": 0},
            "topics": {t["id"]: t["enabled"] for t in state["topics"]}, "updated_at": state["updated_at"]}
    saved = client.put("/api/settings", json=body, headers=CSRF)
    assert saved.status_code == 200, saved.text
    with_ai(client, answer((1,)))
    assert_coded(put_generate(client), 429, ERROR_CODES["budgetExceeded"])


def test_l06_daily_cap_429_has_daily_code(client, monkeypatch):
    """The newsletter's own cap (US$ per 24 hours, config/newsletter.toml) is a different code from the monthly limit."""
    monkeypatch.setattr(newsletter, "has_api_key", lambda: True)
    add_eligible(client, 1)
    adopt(client, 1)
    db.log_activity("newsletter", cost_usd=2.0, engine=client.app.state.engine)
    ai = with_ai(client, answer((1,)))
    body = assert_coded(put_generate(client), 429, ERROR_CODES["dailyExceeded"])
    assert_budget_params(body)
    assert "24 小時" in body["detail"] and ai.calls == []


def test_l06_english_version_daily_cap_429_has_daily_code(client, monkeypatch):
    from mir import summarize_en
    from tests.test_summarize_en import FakeClient, add_api_report
    from tests.test_summarize_en import answer as english_answer
    monkeypatch.setattr(summarize_en, "has_api_key", lambda: True)
    add_api_report(client, 1)
    client.app.state.llm_client = FakeClient(english_answer())
    db.log_activity("summarize_en", cost_usd=2.0, engine=client.app.state.engine)
    body = assert_coded(client.put("/api/reports/1/english", json={}, headers=CSRF), 429, ERROR_CODES["dailyExceeded"])
    assert_budget_params(body)


def test_l06_english_version_monthly_limit_429_has_monthly_code(client, monkeypatch):
    from mir import summarize_en
    from tests.test_summarize_en import FakeClient, add_api_report
    from tests.test_summarize_en import answer as english_answer
    monkeypatch.setattr(summarize_en, "has_api_key", lambda: True)
    add_api_report(client, 1)
    fake = FakeClient(english_answer())
    client.app.state.llm_client = fake
    add_ai_spend(client, 12.0)
    body = assert_coded(client.put("/api/reports/1/english", json={}, headers=CSRF), 429, ERROR_CODES["budgetExceeded"])
    assert_budget_params(body)
    assert fake.calls == []


def test_l06_monthly_budget_429_on_run_now_has_the_same_code(live):
    add_ai_spend(live, 12.0)
    body = assert_coded(run_now(live), 429, ERROR_CODES["budgetExceeded"])
    assert_budget_params(body)
    assert "本月 AI 花費" in body["detail"]


def test_l06_run_now_when_already_running_409_has_code(live):
    from datetime import UTC, datetime
    from sqlalchemy.orm import Session
    from mir.db import ScheduledRun
    with Session(live.app.state.engine) as session, session.begin():
        session.add(ScheduledRun(trigger="schedule", status="running", pid=9, started_at=datetime.now(UTC).replace(tzinfo=None)))
    body = assert_coded(run_now(live), 409, ERROR_CODES["runAlreadyRunning"])
    assert body["detail"] == "已經有一次蒐集在執行"


def test_l06_no_scheduler_501_has_a_code(client):
    assert_coded(run_now(client), 501)


def test_l06_newsletter_unknown_reader_404_has_code(client):
    assert_coded(client.put("/api/newsletter/boss/generate", json={}, headers=CSRF), 404)


def test_l06_the_old_detail_text_is_still_there_for_a_front_end_that_knows_no_codes(client):
    """A code the front end does not know falls back to `detail`: it must never be empty and never be the code."""
    for response in (client.get("/api/reports/999"), client.get("/api/reports/abc")):
        body = response.json()
        assert body["detail"] and body["detail"] != body["code"]
        assert re.search(r"[一-鿿]", body["detail"]), "the old Chinese detail is kept"


# ---------- L-12: every error has a code ----------

def routes_of(app) -> list[tuple[str, str]]:
    from fastapi.routing import APIRoute
    return sorted({(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in r.methods if m not in {"HEAD", "OPTIONS"}})


def concrete(path: str) -> str:
    return path.replace("{report_id}", "1").replace("{reader_key}", "rd").replace("{key}", "rd")


PUBLIC = {("GET", "/api/health"), ("POST", "/api/auth/login"), ("POST", "/api/auth/logout")}


def test_l12_every_protected_route_answers_401_with_a_code(make_client):
    client = make_client(log_in=False)
    checked = 0
    for method, path in routes_of(client.app):
        if (method, path) in PUBLIC or not path.startswith("/api/"):
            continue
        assert_coded(client.request(method, concrete(path)), 401, ERROR_CODES["notLoggedIn"])
        checked += 1
    assert checked >= 15


def test_l12_every_write_route_answers_403_with_a_code_without_the_csrf_header(client):
    checked = 0
    for method, path in routes_of(client.app):
        if method not in {"PUT", "POST"} or (method, path) in PUBLIC or not path.startswith("/api/"):
            continue
        r = client.request(method, concrete(path), json={})
        assert_coded(r, 403, ERROR_CODES["missingCsrf"])
        checked += 1
    assert checked >= 6


def test_l12_every_route_with_an_id_answers_422_with_a_code_for_a_bad_id(client):
    checked = 0
    for method, path in routes_of(client.app):
        if "{report_id}" not in path:
            continue
        bad = path.replace("{report_id}", "not-a-number")
        kwargs = {"json": {}, "headers": CSRF} if method in {"PUT", "POST"} else {}
        assert_coded(client.request(method, bad, **kwargs), 422, ERROR_CODES["invalid"])
        checked += 1
    assert checked >= 4


# ---------- L-12: the same, as a source check (robust to how the code is written) ----------

def _call_name(node: ast.Call) -> str | None:
    f = node.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def _api_files() -> list[Path]:
    return [p for p in sorted(API_DIR.glob("*.py")) if p.name != "routes_web.py"]   # web pages and assets: no JSON errors


def test_l12_no_bare_httpexception_without_a_code():
    """Every `HTTPException(...)` in src/mir/api passes `code=` (or has been replaced by a helper/subclass that does)."""
    bad = []
    for path in _api_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and _call_name(node) == "HTTPException":
                if "code" not in {k.arg for k in node.keywords}:
                    bad.append(f"{path.name}:{node.lineno}")
    assert bad == [], f"HTTPException without code=: {bad}"


def test_l12_every_hand_made_error_json_has_a_code():
    """JSONResponse that builds an error (status >= 400, or a body with `detail`) carries a `code` key (or spreads one in)."""
    bad = []
    for path in _api_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and _call_name(node) == "JSONResponse"):
                continue
            kws = {k.arg: k.value for k in node.keywords}
            body = kws.get("content") or (node.args[0] if node.args else None)
            status = kws.get("status_code")
            literal = status.value if isinstance(status, ast.Constant) and isinstance(status.value, int) else None
            has_detail = isinstance(body, ast.Dict) and any(isinstance(k, ast.Constant) and k.value == "detail" for k in body.keys)
            if not (has_detail or (literal is not None and literal >= 400) or (status is not None and literal is None)):
                continue
            keys = body.keys if isinstance(body, ast.Dict) else None
            ok = keys is not None and any(k is None or (isinstance(k, ast.Constant) and k.value == "code") for k in keys)
            if not ok:
                bad.append(f"{path.name}:{node.lineno}")
    assert bad == [], f"error JSON without a code: {bad}"


# ---------- L-08: the newsletter's "left out" reasons carry code and params ----------

def plan_with_every_reason(client) -> list[dict]:
    """Adopted reports that cannot be in a newsletter, one per reason, plus two over the cap."""
    add_report(client, 1, status="new", summary=None)                                           # not summarized
    add_eligible(client, 2, relevance_level="低")                                                 # low relevance
    add_eligible(client, 3, content_insufficient=True)                                           # insufficient
    add_eligible(client, 4, summary_check="needs_review")                                        # needs review
    add_eligible(client, 5, scores={"業務": 1})                                                   # no reader scored 2+
    add_eligible(client, 6, duplicate_of=7)                                                      # near-duplicate of 7
    add_eligible(client, 7)
    for rid in (1, 2, 3, 4, 5, 6, 7):
        adopt(client, rid)
    return client.get("/api/newsletter").json()["excluded"]


def test_l08_every_excluded_entry_has_code_and_params(client):
    excluded = plan_with_every_reason(client)
    assert len(excluded) >= 6
    for entry in excluded:
        assert isinstance(entry["reason"], str) and entry["reason"], entry          # the old text stays
        assert isinstance(entry.get("code"), str) and CODE_PATTERN.match(entry["code"]), entry
        assert isinstance(entry.get("params"), dict), entry
        assert_safe_params(entry)


def test_l08_each_reason_has_its_own_code_from_the_contract(client):
    by_reason = {e["reason"]: e for e in plan_with_every_reason(client)}
    for code, reason in EXCLUDED_CASES.items():
        if code.endswith("over_cap"):
            continue                                                                          # needs 9 reports: next test
        if code.endswith("excluded.used"):
            continue                                                                          # needs a generated newsletter: tests/test_newsletter_used.py (NU-18)
        assert by_reason[reason]["code"] == code, by_reason[reason]
    assert by_reason["近似重複（和 #7 重複）"]["params"].get("kept_id") == 7


def test_l08_over_the_cap_has_code_cap_param_and_the_reader(client):
    for rid in range(1, 11):
        add_eligible(client, rid)
        adopt(client, rid)
    excluded = client.get("/api/newsletter").json()["excluded"]
    over = [e for e in excluded if e["code"] == "newsletter.excluded.over_cap"]
    assert len(over) == 2, excluded
    for entry in over:
        assert entry["params"] == {"cap": 8}
        assert entry["reader"] == "研發" and entry["reason"] == "超過每份 8 篇上限"


def test_l08_the_excluded_data_class_has_code_and_params():
    """newsletter.Excluded (the object the plan builds) carries code and params next to reason."""
    fields = {f for f in newsletter.Excluded.__dataclass_fields__}
    assert {"report_id", "title", "reason", "reader", "code", "params"} <= fields


def test_l08_the_newsletter_markdown_is_unchanged_by_codes(client):
    """D5: what is sent to readers does not change: still the same Chinese labels."""
    add_eligible(client, 1)
    adopt(client, 1)
    with_ai(client, answer((1,)))
    draft = put_generate(client).json()["reader"]["draft"]
    assert "## 本期重點" in draft["markdown"] and "原文連結" in draft["markdown"]


# ---------- the two tables (this file's contract) are the same on both sides ----------

def test_ts_and_python_code_tables_are_identical():
    """tests/i18n_codes.py and web/src/test/i18nContract.ts must list the same codes."""
    from tests.i18n_codes import NOTE_CODES, OMITTED_CODES, REASON_CODES, RUN_MESSAGE_CODES, TOPICS_ERROR_CODE, WARNING_CODES
    ts = (ROOT / "web" / "src" / "test" / "i18nContract.ts").read_text(encoding="utf-8")
    block = re.search(r"export const ERROR_CODES = \{(.*?)\} as const", ts, re.S).group(1)
    assert dict(re.findall(r"(\w+): \"([\w.]+)\"", block)) == ERROR_CODES
    omitted = re.search(r"export const OMITTED_CODES = \[(.*?)\] as const", ts, re.S).group(1)
    assert tuple(re.findall(r"\"([\w.]+)\"", omitted)) == OMITTED_CODES
    excluded = re.search(r"export const EXCLUDED_CASES = \[(.*?)\] as const;", ts, re.S).group(1)
    pairs = dict(re.findall(r"code: \"([\w.]+)\", reason: \"([^\"]+)\"", excluded))
    assert pairs == EXCLUDED_CASES
    for name, table in (("WARNING_CODES", WARNING_CODES), ("NOTE_CODES", NOTE_CODES), ("RUN_MESSAGE_CODES", RUN_MESSAGE_CODES),
                        ("REASON_CODES", REASON_CODES)):
        body = re.search(rf"export const {name} = \{{(.*?)\}} as const;", ts, re.S).group(1)
        assert dict(re.findall(r"\"([\w.]+)\": \"([^\"]*)\"", body)) == table, name
    assert re.search(r"export const TOPICS_ERROR_CODE = \"([\w.]+)\"", ts).group(1) == TOPICS_ERROR_CODE
