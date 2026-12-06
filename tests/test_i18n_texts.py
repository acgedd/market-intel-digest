"""i18n, backend side, part 4: other texts the backend computes and the page shows (docs/features/i18n.feature L-08, L-04).

Contract (QA, see tests/i18n_codes.py; i18n_plan.md 3.4 names no fields for these):
- every `warnings` list (report detail, curation list items, newsletter generate) has a parallel `warning_codes`
  list of {"code", "params"} with the same length; the old `warnings` strings stay;
- a `check_note` (newsletter draft, English version) has `check_note_code` and `check_note_params` next to it;
- settings: `topics_error_code`, and `runs[].message_code` / `message_params`;
- report detail: `duplicate_reason_code/params`, `status_reason_code/params`, `reader_reason_flag_code/params`.
Where the old text is one fixed sentence, the code's Chinese wording (WARNING_CODES etc.) filled with the params must be
exactly that text: the code and the text say the same thing.

Written before the code: fails until the backend sends the codes. No network, no cost, temporary SQLite only.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from mir import newsletter
from tests.i18n_codes import (CODE_PATTERN, NOTE_CODES, REASON_CODES, RUN_MESSAGE_CODES, TOPICS_ERROR_CODE,
                              WARNING_CODES)
from tests.test_curate_api import CSRF, account, add_report, make_client, mir_db  # noqa: F401
from tests.test_newsletter import answer
from tests.test_newsletter_api import add_eligible, adopt, free_lock, put_generate, with_ai  # noqa: F401
from tests.test_settings_api import KEYWORDS, URL, client, get, live, no_keys, run_now  # noqa: F401


def assert_code_object(entry: dict) -> None:
    assert set(entry) == {"code", "params"}, entry
    assert isinstance(entry["code"], str) and CODE_PATTERN.match(entry["code"]), entry
    assert isinstance(entry["params"], dict), entry


def assert_parallel_warnings(obj: dict) -> list[dict]:
    warnings, codes = obj["warnings"], obj.get("warning_codes")
    assert isinstance(codes, list) and len(codes) == len(warnings), obj
    for text, entry in zip(warnings, codes):
        assert_code_object(entry)
        assert entry["code"] in WARNING_CODES, entry
        assert WARNING_CODES[entry["code"]].format(**entry["params"]) == text, (text, entry)
    return codes


# ---------- warnings ----------

def test_l08_report_detail_warnings_have_parallel_codes(client):
    add_report(client, 1, cited_numbers='{"a": 1}', key_points="{broken", readers="{broken", key_numbers="[1]")
    body = client.get("/api/reports/1").json()
    assert len(body["warnings"]) == 4, body["warnings"]
    codes = assert_parallel_warnings(body)
    assert {c["code"] for c in codes} == {"warning.field_unreadable", "warning.field_not_list", "warning.items_unreadable"}
    assert {c["params"]["field"] for c in codes} == {"cited_numbers", "key_points", "readers", "key_numbers"}


def test_l08_report_detail_without_warnings_has_an_empty_code_list(client):
    add_report(client, 1)
    body = client.get("/api/reports/1").json()
    assert body["warnings"] == [] and body["warning_codes"] == []


def test_l08_english_version_warnings_in_the_detail_have_codes(client):
    add_report(client, 1, summary_en="English summary.", readers_en="{broken")
    body = client.get("/api/reports/1").json()
    assert body["warnings"], "a broken readers_en must warn"
    codes = assert_parallel_warnings(body)
    assert {c["params"]["field"] for c in codes} == {"readers_en"}


def test_l08_curation_list_item_warnings_have_parallel_codes(client):
    add_report(client, 1, readers="{broken")
    [item] = client.get("/api/curation/reports").json()["items"]
    assert item["warnings"] == ["readers 格式錯誤，無法讀取"]
    codes = assert_parallel_warnings(item)
    assert codes == [{"code": "warning.field_unreadable", "params": {"field": "readers"}}]


def test_l08_curation_list_item_without_warnings_has_an_empty_code_list(client):
    add_report(client, 1)
    [item] = client.get("/api/curation/reports").json()["items"]
    assert item["warnings"] == [] and item["warning_codes"] == []


def test_l08_newsletter_generate_warning_for_a_report_without_a_link_has_a_code(client, monkeypatch):
    monkeypatch.setattr(newsletter, "has_api_key", lambda: True)
    add_eligible(client, 1, url="ftp://example.com/r1")
    adopt(client, 1)
    with_ai(client, answer((1,)))
    r = put_generate(client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["warnings"] == ["#1 沒有可用的原文連結（網址不是 http/https）"]
    assert assert_parallel_warnings(body) == [{"code": "warning.no_source_link", "params": {"report_id": 1}}]


# ---------- check notes ----------

def test_l08_newsletter_check_note_has_code_and_params(client, monkeypatch):
    monkeypatch.setattr(newsletter, "has_api_key", lambda: True)
    add_eligible(client, 1)
    adopt(client, 1)
    with_ai(client, answer((1, 99)), answer((1, 99)))
    draft = put_generate(client).json()["reader"]["draft"]
    assert draft["check"] == "needs_review" and "報告編號應該是" in draft["check_note"]
    assert isinstance(draft["check_note_code"], str) and CODE_PATTERN.match(draft["check_note_code"]), draft
    assert isinstance(draft["check_note_params"], dict), draft
    assert draft["check_note_code"] == "newsletter.check.wrong_ids"
    assert NOTE_CODES[draft["check_note_code"]].format(**draft["check_note_params"]) in draft["check_note"]
    again = [x for x in client.get("/api/newsletter").json()["readers"] if x["key"] == "rd"][0]["draft"]
    assert again["check_note_code"] == draft["check_note_code"] and again["check_note_params"] == draft["check_note_params"]


def test_l08_newsletter_draft_without_a_note_has_null_code(client, monkeypatch):
    monkeypatch.setattr(newsletter, "has_api_key", lambda: True)
    add_eligible(client, 1)
    adopt(client, 1)
    with_ai(client, answer((1,)))
    draft = put_generate(client).json()["reader"]["draft"]
    assert draft["check_note"] is None
    assert draft["check_note_code"] is None and draft["check_note_params"] is None


def english_client(client, monkeypatch, *texts):
    from mir import summarize_en
    from tests.test_summarize_en import FakeClient, add_api_report
    monkeypatch.setattr(summarize_en, "has_api_key", lambda: True)
    add_api_report(client, 1)
    client.app.state.llm_client = FakeClient(*texts)


def test_l08_english_version_check_note_readers_mismatch_has_code_and_params(client, monkeypatch):
    from tests.test_summarize_en import answer as english_answer
    english_client(client, monkeypatch, english_answer(readers=("主管",)), english_answer(readers=("主管",)))
    r = client.put("/api/reports/1/english", json={}, headers=CSRF)
    assert r.status_code == 200, r.text
    english = r.json()["english"]
    assert english["check"] == "needs_review" and "讀者應該是 主管、PM、業務、研發" in english["check_note"]
    assert english["check_note_code"] == "english.check.readers_mismatch"
    assert english["check_note_params"] == {"wanted": "主管、PM、業務、研發", "got": "主管"}
    assert NOTE_CODES[english["check_note_code"]].format(**english["check_note_params"]) in english["check_note"]
    saved = client.get("/api/reports/1").json()["english"]
    assert saved["check_note_code"] == english["check_note_code"] and saved["check_note_params"] == english["check_note_params"]


def test_l08_english_version_check_note_too_long_has_code_and_params(client, monkeypatch):
    from tests.test_summarize_en import answer as english_answer
    long = "MarketsGroup reports growth. " + "word " * 200
    english_client(client, monkeypatch, english_answer(long), english_answer(long))
    english = client.put("/api/reports/1/english", json={}, headers=CSRF).json()["english"]
    assert english["check_note_code"] == "english.check.too_long"
    assert english["check_note_params"]["max"] == 180 and isinstance(english["check_note_params"]["words"], int)
    assert NOTE_CODES[english["check_note_code"]].format(**english["check_note_params"]) in english["check_note"]


def test_l08_english_version_without_a_note_has_null_code(client, monkeypatch):
    from tests.test_summarize_en import answer as english_answer
    english_client(client, monkeypatch, english_answer())
    english = client.put("/api/reports/1/english", json={}, headers=CSRF).json()["english"]
    assert english["check_note"] is None
    assert english["check_note_code"] is None and english["check_note_params"] is None


# ---------- settings ----------

def test_l08_settings_topics_error_has_a_code(client):
    from mir.keywords import KeywordFileError

    def broken():
        raise KeywordFileError("bad file")
    client.app.state.keyword_loader = broken
    state = client.get(URL).json()
    assert state["topics_error"] and state["topics_error_code"] == TOPICS_ERROR_CODE
    assert "bad file" not in json.dumps(state, ensure_ascii=False)


def test_l08_settings_without_a_topics_error_has_a_null_code(client):
    state = get(client)
    assert state["topics_error"] is None and state["topics_error_code"] is None


def test_l08_settings_run_message_has_a_code(live):
    def broken(_row_id):
        raise OSError("cannot start")
    live.app.state.spawn = broken
    assert run_now(live).status_code == 500
    [row] = live.get(URL).json()["runs"]
    assert row["status"] == "error" and "cannot start" in row["message"]
    assert row["message_code"] in RUN_MESSAGE_CODES, row
    assert (row["message_params"] or {}) == {}                   # the OS text stays in `message`, not in params


def test_l08_settings_run_without_a_message_has_null_codes(live):
    from sqlalchemy.orm import Session
    from mir.db import ScheduledRun
    with Session(live.app.state.engine) as session, session.begin():
        session.add(ScheduledRun(trigger="schedule", status="ok", pid=1, started_at=datetime(2026, 12, 1, 3, 0), message=None))
    [row] = live.get(URL).json()["runs"]
    assert row["message"] is None and row["message_code"] is None and row["message_params"] is None


def test_l08_settings_run_with_an_old_message_and_no_code_keeps_the_text(live):
    from sqlalchemy.orm import Session
    from mir.db import ScheduledRun
    with Session(live.app.state.engine) as session, session.begin():
        session.add(ScheduledRun(trigger="schedule", status="ok", pid=1, started_at=datetime(2026, 12, 1, 3, 0),
                                 message="一段沒有代碼的舊訊息"))
    [row] = live.get(URL).json()["runs"]
    assert row["message"] == "一段沒有代碼的舊訊息"
    assert row["message_code"] is None and row["message_params"] is None


# ---------- report detail: duplicate_reason, status_reason, reader_reason_flag ----------

CASES = [
    ("duplicate_reason", "標題相似 0.91、內容重疊 0.85", "quality.duplicate.title_and_overlap",
     {"title_similarity": "0.91", "overlap": "0.85"}, {"duplicate_of": 2}),
    ("duplicate_reason", "內容重疊 0.85", "quality.duplicate.overlap", {"overlap": "0.85"}, {"duplicate_of": 2}),
    ("duplicate_reason", "同一組近似重複", "quality.duplicate.same_group", {}, {"duplicate_of": 2}),
    ("status_reason", "發布超過 12 個月", "status.too_old", {"months": 12}, {"status": "excluded"}),
    ("status_reason", "發布超過 12 個月（展會保留當屆與前一屆）", "status.too_old_event", {"months": 12}, {"status": "excluded"}),
    ("status_reason", "社群網站，依設定排除", "status.excluded_domain", {}, {"status": "excluded"}),
    ("status_reason", "AI 判定無關：unrelated blog post", "status.ai_irrelevant", {"ai_reason": "unrelated blog post"},
     {"status": "filtered_out"}),
    ("reader_reason_flag", "重寫後仍有禁用句：業務：值得關注", "reader_reason.banned_left", {"hits": "業務：值得關注"}, {}),
]


@pytest.mark.parametrize("field, text, code, params, extra", CASES,
                         ids=[c[2] for c in CASES])
def test_l08_detail_reason_texts_have_codes(client, field, text, code, params, extra):
    add_report(client, 1, **{field: text}, **extra)
    body = client.get("/api/reports/1").json()
    assert body[field] == text                                   # the old text stays
    assert body[f"{field}_code"] == code
    assert (body[f"{field}_params"] or {}) == params
    assert REASON_CODES[code].format(**params) == text           # the code says what the text says


@pytest.mark.parametrize("field", ["duplicate_reason", "status_reason", "reader_reason_flag"])
def test_l08_detail_reason_without_a_text_has_null_codes(client, field):
    add_report(client, 1)
    body = client.get("/api/reports/1").json()
    assert body[field] is None
    assert body[f"{field}_code"] is None and body[f"{field}_params"] is None


@pytest.mark.parametrize("field", ["duplicate_reason", "status_reason", "reader_reason_flag"])
def test_l08_detail_reason_with_an_unknown_text_keeps_the_text_and_has_no_code(client, field):
    add_report(client, 1, **{field: "一段系統不認得的舊說明"})
    body = client.get("/api/reports/1").json()
    assert body[field] == "一段系統不認得的舊說明"
    assert body[f"{field}_code"] is None and body[f"{field}_params"] is None
