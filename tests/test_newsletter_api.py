"""s22 Task B3: the newsletter API routes (GET /api/newsletter, PUT .../generate, PUT .../{key}).

Fake Claude client and temporary SQLite only: no network, no cost, no real .env or data.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from mir import db, newsletter
from mir.api.database import write_session
from mir.settings import load_newsletter_settings
from tests.test_curate_api import (CSRF, account, activity, add_report, make_client,  # noqa: F401
                                   mir_db)
from tests.test_newsletter import answer, api_error
from tests.test_summarize_en import FakeClient

GENERATE = "/api/newsletter/{}/generate"
EDIT = "/api/newsletter/{}"
NEWSLETTER_STEPS = ("newsletter", "newsletter_result", "newsletter_edit")


def readers_json(**scores: int) -> str:
    return json.dumps([{"reader": n, "score": scores.get(n, 1), "reason": f"{n} 的理由"}
                       for n in ("業務", "研發", "PM", "主管")], ensure_ascii=False)


def add_eligible(client, rid: int, *, scores=None, **fields) -> None:
    """A summarized report, ready for the newsletter (research score 3 unless told otherwise)."""
    base = dict(summary_check="ok", readers=readers_json(**(scores or {"研發": 3})), primary_reader=None)
    base.update(fields)
    add_report(client, rid, **base)


def adopt(client, rid: int, value: str = "adopted") -> None:
    r = client.put(f"/api/reports/{rid}/decision", json={"decision": value}, headers=CSRF)
    assert r.status_code == 200, r.text


def put_generate(client, key: str = "rd", **kwargs):
    return client.put(GENERATE.format(key), json={}, headers=CSRF, **kwargs)


def state(client) -> dict:
    r = client.get("/api/newsletter")
    assert r.status_code == 200, r.text
    return r.json()


def reader(client, key: str) -> dict:
    return next(x for x in state(client)["readers"] if x["key"] == key)


def with_ai(client, *texts: str) -> FakeClient:
    client.app.state.llm_client = FakeClient(*texts)
    return client.app.state.llm_client


@pytest.fixture
def client(make_client):
    return make_client()


@pytest.fixture(autouse=True)
def free_lock():
    """The one-at-a-time lock is process-wide: a failing test must not leave it taken for the next."""
    yield
    if newsletter._one_at_a_time.locked():
        newsletter._one_at_a_time.release()


# ---------- login, cross-site checks, JSON ----------

def test_get_requires_login(make_client):
    client = make_client(log_in=False)
    r = client.get("/api/newsletter")
    assert r.status_code == 401 and r.json() == {"detail": "請先登入", "code": "auth.not_logged_in"}


@pytest.mark.parametrize("method, url, body", [
    ("PUT", GENERATE.format("rd"), {}),
    ("PUT", EDIT.format("rd"), {"markdown": "# x", "updated_at": "2026-12-01T00:00:00.000Z"}),
])
def test_put_requires_login(make_client, method, url, body):
    client = make_client(log_in=False)
    r = client.request(method, url, json=body, headers=CSRF)
    assert r.status_code == 401


@pytest.mark.parametrize("url, body", [
    (GENERATE.format("rd"), {}),
    (EDIT.format("rd"), {"markdown": "# x", "updated_at": "2026-12-01T00:00:00.000Z"}),
])
@pytest.mark.parametrize("headers", [{}, {"Origin": "https://evil.example"},
                                     {**CSRF, "Origin": "https://evil.example"}])
def test_put_requires_csrf_header(client, url, body, headers):
    add_eligible(client, 1)
    adopt(client, 1)
    ai = with_ai(client, answer((1,)))
    before = len(activity(client, *NEWSLETTER_STEPS))
    r = client.put(url, json=body, headers=headers)
    assert r.status_code == 403
    assert ai.calls == [] and len(activity(client, *NEWSLETTER_STEPS)) == before


@pytest.mark.parametrize("url, body", [
    (GENERATE.format("rd"), {}),
    (EDIT.format("rd"), {"markdown": "# x", "updated_at": "2026-12-01T00:00:00.000Z"}),
])
@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data"])
def test_put_requires_json(client, url, body, content_type):
    ai = with_ai(client, answer((1,)))
    r = client.put(url, content=json.dumps(body), headers={**CSRF, "Content-Type": content_type})
    assert r.status_code == 415
    assert ai.calls == []


@pytest.mark.parametrize("url, body", [
    (GENERATE.format("rd"), {"extra": 1}),
    (EDIT.format("rd"), {"markdown": "# x", "updated_at": "2026-12-01T00:00:00.000Z", "extra": 1}),
    (EDIT.format("rd"), {"markdown": "# x"}),
])
def test_body_is_strict(client, url, body):
    ai = with_ai(client, answer((1,)))
    assert client.put(url, json=body, headers=CSRF).status_code == 422
    assert ai.calls == []


# ---------- GET ----------

def test_get_lists_planned_and_excluded(client):
    add_eligible(client, 1, scores={"研發": 3, "業務": 2}, published_at=datetime(2026, 11, 1))
    add_eligible(client, 2, scores={"研發": 2})
    add_eligible(client, 3, status="new", summary=None)                     # adopted, no summary yet
    add_eligible(client, 4)                                                  # not adopted
    for rid in (1, 2, 3):
        adopt(client, rid)
    body = state(client)
    assert body["adopted_total"] == 3
    assert [x["key"] for x in body["readers"]] == ["sales", "rd", "pm", "ceo"]
    assert [x["reader"] for x in body["readers"]] == ["業務", "研發", "PM", "主管"]
    rd = body["readers"][1]
    assert rd["title"] == "研發（R&D）"
    assert rd["planned"] == [{"id": 1, "title": "Report 1", "score": 3}, {"id": 2, "title": "Report 2", "score": 2}]
    assert rd["draft"] is None
    assert body["readers"][0]["planned"] == [{"id": 1, "title": "Report 1", "score": 2}]
    assert body["readers"][2]["planned"] == [] and body["readers"][3]["planned"] == []
    assert body["excluded"] == [{"id": 3, "title": "Report 3", "reason": "還沒有摘要", "reader": None,
                                  "code": "newsletter.excluded.not_summarized", "params": {}}]
    assert "Report 4" not in json.dumps(body)


def test_get_issue_date_is_taiwan_date_from_the_clock(make_client):
    """16:30 UTC is already the next day in Taiwan (UTC+8), the same rule as generate."""
    fixed = datetime(2026, 12, 1, 16, 30, tzinfo=UTC).timestamp()
    client = make_client()
    client.app.state.clock = lambda: fixed
    assert state(client)["issue_date"] == "2026-12-02"


def test_get_empty_database(client):
    body = state(client)
    assert body["adopted_total"] == 0 and body["excluded"] == []
    assert all(x["planned"] == [] and x["draft"] is None for x in body["readers"])


def test_get_never_returns_extracted_text(client):
    add_eligible(client, 1, extracted_text="SECRET-FULL-TEXT")
    adopt(client, 1)
    with_ai(client, answer((1,)))
    assert put_generate(client).status_code == 200
    assert "SECRET-FULL-TEXT" not in client.get("/api/newsletter").text


# ---------- generate ----------

def test_generate_then_get_shows_draft(client):
    add_eligible(client, 1, scores={"研發": 3}, title="Adopted report")
    add_eligible(client, 2, scores={"研發": 3}, title="Never adopted", url="https://secret.example/x")
    adopt(client, 1)
    ai = with_ai(client, answer((1,)))
    r = put_generate(client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["warnings"] == [] and body["reader"]["key"] == "rd"
    draft = body["reader"]["draft"]
    assert draft["check"] == "ok" and draft["check_note"] is None
    assert draft["edited"] is False and draft["stale"] is False
    assert draft["generated_at"].endswith("Z") and draft["updated_at"].endswith("Z")
    assert len(draft["updated_at"].split(".")[-1]) == 4            # 3 digits of milliseconds + Z
    assert "Adopted report" in draft["markdown"]
    assert "Never adopted" not in draft["markdown"] and "secret.example" not in draft["markdown"]
    assert len(ai.calls) == 1
    again = reader(client, "rd")
    assert again == body["reader"]
    assert [x["key"] for x in state(client)["readers"]] == ["sales", "rd", "pm", "ceo"]
    assert [r.step for r in activity(client, "newsletter_result")] == ["newsletter_result"]


def test_generate_uses_the_app_clock_for_the_issue_date(make_client):
    fixed = datetime(2026, 12, 1, 18, 0, tzinfo=UTC).timestamp()      # Taiwan: 2026-12-02 02:00
    client = make_client()
    client.app.state.clock = lambda: fixed
    add_eligible(client, 1)
    adopt(client, 1)
    with_ai(client, answer((1,)))
    draft = put_generate(client).json()["reader"]["draft"]
    assert draft["markdown"].startswith("# 研發（R&D）電子報（2026-12-02）")
    assert state(client)["issue_date"] == "2026-12-02"


def test_generate_empty_reader_makes_no_ai_call(client):
    ai = with_ai(client)
    r = put_generate(client, "sales")
    assert r.status_code == 200
    draft = r.json()["reader"]["draft"]
    assert "本期沒有適合這類讀者的採用報告。" in draft["markdown"] and draft["check"] == "ok"
    assert ai.calls == []


def test_generate_flags_needs_review(client):
    add_eligible(client, 1)
    adopt(client, 1)
    with_ai(client, answer((1, 99)), answer((1, 99)))
    draft = put_generate(client).json()["reader"]["draft"]
    assert draft["check"] == "needs_review" and "報告編號應該是" in draft["check_note"]


def test_stale_after_adoption_changes(client):
    add_eligible(client, 1, scores={"研發": 3})
    add_eligible(client, 2, scores={"研發": 3})
    adopt(client, 1)
    with_ai(client, answer((1,)))
    assert put_generate(client).status_code == 200
    assert reader(client, "rd")["draft"]["stale"] is False
    adopt(client, 2)                                                  # a new adopted report for the 研發 reader
    rd = reader(client, "rd")
    assert [p["id"] for p in rd["planned"]] == [1, 2]
    assert rd["draft"]["stale"] is True
    adopt(client, 2, "undecided")
    assert reader(client, "rd")["draft"]["stale"] is False


def test_unknown_reader_404(client):
    ai = with_ai(client, answer((1,)))
    before = len(activity(client, *NEWSLETTER_STEPS))
    for key in ("boss", "RD", "業務", "0"):
        r = client.put(GENERATE.format(key), json={}, headers=CSRF)
        assert r.status_code == 404, key
        r = client.put(EDIT.format(key), json={"markdown": "x", "updated_at": "z"}, headers=CSRF)
        assert r.status_code == 404, key
    assert ai.calls == [] and len(activity(client, *NEWSLETTER_STEPS)) == before


def test_busy_409(client):
    add_eligible(client, 1)
    adopt(client, 1)
    ai = with_ai(client, answer((1,)))
    assert newsletter._one_at_a_time.acquire(blocking=False)
    try:
        r = put_generate(client)
    finally:
        newsletter._one_at_a_time.release()
    assert r.status_code == 409 and "另一份電子報正在產生" in r.json()["detail"]
    assert ai.calls == []
    assert reader(client, "rd")["draft"] is None
    # a refusal is in the activity log, and the lock is free again afterwards
    assert [x.error is not None for x in activity(client, "newsletter_result")] == [True]
    with_ai(client, answer((1,)))
    assert put_generate(client).status_code == 200


def test_over_budget_429(client):
    add_eligible(client, 1)
    adopt(client, 1)
    db.log_activity("newsletter", cost_usd=2.0, engine=client.app.state.engine)
    ai = with_ai(client, answer((1,)))
    r = put_generate(client)
    assert r.status_code == 429 and "上限" in r.json()["detail"]
    assert ai.calls == []
    rows = activity(client, "newsletter_result")
    assert len(rows) == 1 and rows[0].error and rows[0].status == "error"


def test_no_key_501(client, monkeypatch):
    monkeypatch.setattr(newsletter, "has_api_key", lambda: False)
    add_eligible(client, 1)
    adopt(client, 1)
    assert client.app.state.llm_client is None
    r = put_generate(client)
    assert r.status_code == 501 and "API key" in r.json()["detail"]
    rows = activity(client, "newsletter_result")
    assert len(rows) == 1 and rows[0].error


def test_ai_failure_502_and_lock_released(client):
    add_eligible(client, 1)
    adopt(client, 1)
    client.app.state.llm_client = FakeClient(on_call=api_error)
    r = put_generate(client)
    assert r.status_code == 502 and r.json()["detail"].startswith("電子報產生失敗")
    assert reader(client, "rd")["draft"] is None
    assert any(x.error for x in activity(client, "newsletter_result"))
    with_ai(client, answer((1,)))                                       # the next request is not stuck on 409
    assert put_generate(client).status_code == 200


def test_broken_settings_file_answers_500(client, monkeypatch):
    """Settings are read on first use: a broken config stops only the newsletter, with a logged 500."""
    def boom():
        raise RuntimeError("bad config")
    monkeypatch.setattr("mir.api.routes_newsletter.load_newsletter_settings", boom)
    client.app.state.newsletter_settings = None
    r = client.get("/api/newsletter")
    assert r.status_code == 500 and "內部錯誤" in r.json()["detail"]


# ---------- edit ----------

def generated(client, *, rid: int = 1) -> dict:
    add_eligible(client, rid)
    adopt(client, rid)
    with_ai(client, answer((rid,)))
    r = put_generate(client)
    assert r.status_code == 200, r.text
    return r.json()["reader"]["draft"]


def test_edit_saves_and_marks_edited(client):
    draft = generated(client)
    r = client.put(EDIT.format("rd"), json={"markdown": "# 我改過的\n", "updated_at": draft["updated_at"]},
                   headers=CSRF)
    assert r.status_code == 200, r.text
    saved = r.json()["reader"]["draft"]
    assert set(r.json()) == {"reader"}
    assert saved["markdown"] == "# 我改過的\n" and saved["edited"] is True
    assert saved["updated_at"] != draft["updated_at"] and saved["generated_at"] == draft["generated_at"]
    assert reader(client, "rd")["draft"] == saved
    rows = activity(client, "newsletter_edit")
    assert len(rows) == 1 and rows[0].error is None and "reader=研發" in rows[0].reason


def test_edit_conflict_409(client):
    """Two tabs hold the same copy: the second save gets 409 and the first one's text stays."""
    draft = generated(client)
    first = client.put(EDIT.format("rd"), json={"markdown": "tab one", "updated_at": draft["updated_at"]},
                       headers=CSRF)
    assert first.status_code == 200
    second = client.put(EDIT.format("rd"), json={"markdown": "tab two", "updated_at": draft["updated_at"]},
                        headers=CSRF)
    assert second.status_code == 409 and "別處更新" in second.json()["detail"]
    assert reader(client, "rd")["draft"]["markdown"] == "tab one"
    third = client.put(EDIT.format("rd"),
                       json={"markdown": "tab two, after reload", "updated_at": first.json()["reader"]["draft"]["updated_at"]},
                       headers=CSRF)
    assert third.status_code == 200


def test_edit_conflict_after_regenerate(client):
    draft = generated(client)
    with_ai(client, answer((1,)))
    assert put_generate(client).status_code == 200
    r = client.put(EDIT.format("rd"), json={"markdown": "old tab", "updated_at": draft["updated_at"]},
                   headers=CSRF)
    assert r.status_code == 409


def test_edit_too_long_422(client):
    draft = generated(client)
    r = client.put(EDIT.format("rd"),
                   json={"markdown": "x" * (newsletter.MAX_MARKDOWN_CHARS + 1), "updated_at": draft["updated_at"]},
                   headers=CSRF)
    assert r.status_code == 422
    assert r.json()["detail"] == f"內容太長（超過 {newsletter.MAX_MARKDOWN_CHARS} 字），沒有儲存"
    assert reader(client, "rd")["draft"]["markdown"] == draft["markdown"]
    ok = client.put(EDIT.format("rd"),
                    json={"markdown": "x" * newsletter.MAX_MARKDOWN_CHARS, "updated_at": draft["updated_at"]},
                    headers=CSRF)
    assert ok.status_code == 200


def test_edit_without_draft_404(client):
    r = client.put(EDIT.format("rd"), json={"markdown": "x", "updated_at": "2026-12-01T00:00:00.000Z"}, headers=CSRF)
    assert r.status_code == 404


def test_refused_edits_write_no_activity_row(client):
    """Like the s21 PUT routes: a refused write (409, 404) is only the HTTP answer; nothing is logged."""
    draft = generated(client)
    before = len(activity(client, *NEWSLETTER_STEPS))
    assert client.put(EDIT.format("rd"), json={"markdown": "x", "updated_at": "old"}, headers=CSRF).status_code == 409
    assert client.put(EDIT.format("pm"), json={"markdown": "x", "updated_at": draft["updated_at"]},
                      headers=CSRF).status_code == 404
    assert len(activity(client, *NEWSLETTER_STEPS)) == before


def test_regenerate_resets_edit(client):
    draft = generated(client)
    client.put(EDIT.format("rd"), json={"markdown": "mine", "updated_at": draft["updated_at"]}, headers=CSRF)
    assert reader(client, "rd")["draft"]["edited"] is True
    with_ai(client, answer((1,)))
    again = put_generate(client).json()["reader"]["draft"]
    assert again["edited"] is False and again["markdown"] != "mine"


def test_generating_while_saved_edit_arrives_does_not_overwrite(client):
    """An edit saved while the AI is still writing wins: generate answers 409 and keeps the edit."""
    draft = generated(client)
    app = client.app
    saved = {}

    def edit_meanwhile():
        out = newsletter.save_edit("rd", "typed meanwhile", draft["updated_at"], engine=app.state.engine,
                                   write_session=lambda: write_session(app.state.write_engine), by="other tab",
                                   settings=load_newsletter_settings())
        saved["draft"] = out["reader"]["draft"]

    client.app.state.llm_client = FakeClient(answer((1,)), on_call=edit_meanwhile)
    r = put_generate(client)
    assert saved["draft"]["markdown"] == "typed meanwhile"
    assert r.status_code == 409
    assert reader(client, "rd")["draft"]["markdown"] == "typed meanwhile"


# ---------- routes ----------

def test_trailing_slash_404(client):
    draft = generated(client)
    before = len(activity(client, *NEWSLETTER_STEPS))
    assert client.get("/api/newsletter/").status_code == 404
    assert client.put("/api/newsletter/rd/", json={"markdown": "x", "updated_at": draft["updated_at"]},
                      headers=CSRF).status_code == 404
    assert client.put("/api/newsletter/rd/generate/", json={}, headers=CSRF).status_code == 404
    assert len(activity(client, *NEWSLETTER_STEPS)) == before


def test_no_other_methods(client):
    for method in ("POST", "DELETE", "PATCH"):
        assert client.request(method, "/api/newsletter", json={}, headers=CSRF).status_code == 405
        assert client.request(method, "/api/newsletter/rd", json={}, headers=CSRF).status_code == 405
    assert client.get("/api/newsletter/rd").status_code == 405
    assert client.get("/api/newsletter/rd/generate").status_code == 405
