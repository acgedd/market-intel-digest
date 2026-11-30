"""English version of a summary (summarize_en.py, PUT /api/reports/{id}/english).

Fake Claude client and temporary SQLite only: no network, no cost.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from mir import db, llm, summarize_en
from mir.settings import EnglishSettings, load_english_settings
from mir.summarize import reset_summary
from tests.test_curate_api import CSRF, account, make_client, mir_db  # noqa: F401  (fixtures)

SOURCE = ("The industrial Ethernet switch market was valued at USD 4.2 billion in 2025 and is expected "
          "to grow at a CAGR of 7.2% through 2030. Asia Pacific held 41% of revenue.")
SETTINGS = EnglishSettings(prompt_version="summarize_en_v1", effort="medium", max_output_tokens=4000,
                           max_cost_usd_per_day=1.0)
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
READERS_ZH = [{"reader": "主管", "score": 3, "reason": "市場規模 4.2 billion 美元。"},
              {"reader": "PM", "score": 2, "reason": "亞太占 41%。"},
              {"reader": "業務", "score": 1, "reason": "沒有客戶資訊。"},
              {"reader": "研發", "score": 1, "reason": "沒有技術內容。"}]


def answer(summary: str | None = None, *, readers=("主管", "PM", "業務", "研發"), points=None) -> str:
    summary = summary or ("MarketsGroup reports the industrial Ethernet switch market at USD 4.2 billion "
                          "in 2025, growing at a CAGR of 7.2% through 2030.")
    return json.dumps({
        "summary": summary,
        "key_points": points or ["Market size USD 4.2 billion in 2025.", "CAGR 7.2% through 2030.",
                                 "Asia Pacific holds 41% of revenue."],
        "readers": [{"reader": r, "reason": f"Specific reason for {r} citing 41% share."} for r in readers],
    })


class FakeMessages:
    def __init__(self, texts, on_call=None):
        self.texts, self.calls, self.on_call = list(texts), [], on_call

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.on_call:
            self.on_call()
        text = self.texts.pop(0)
        stop = "max_tokens" if text == "TRUNCATED" else "end_turn"
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="{}" if stop == "max_tokens" else text)],
            model=llm.SONNET, stop_reason=stop, stop_details=None,
            usage=SimpleNamespace(input_tokens=3000, output_tokens=800,
                                  cache_read_input_tokens=0, cache_creation_input_tokens=0))


class FakeClient:
    def __init__(self, *texts, on_call=None):
        self.beta = SimpleNamespace(messages=FakeMessages(texts, on_call))

    @property
    def calls(self):
        return self.beta.messages.calls


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'en.db').as_posix()}"))


def add(engine, *, status="summarized", basis="full_text", readers=READERS_ZH, text=SOURCE,
        extract_status="ok") -> int:
    with Session(engine) as session, session.begin():
        r = db.Report(url=f"https://a.com/{status}/{basis}/{len(readers)}/{extract_status}", title="Switch market",
                      source_domain="a.com", keyword_id="MT-01", published_at=date(2026, 6, 1),
                      extract_status=extract_status, extracted_text=text, snippet="Snippet: CAGR 7.2%.",
                      relevance_level="高", status=status, summary="工業乙太網路交換器市場 4.2 billion 美元。",
                      summary_basis=basis, readers=json.dumps(readers, ensure_ascii=False),
                      primary_reader="主管", summarized_at=datetime(2026, 11, 1))
        session.add(r)
        session.flush()
        return r.id


def run(engine, rid, client, *, settings=SETTINGS, now=NOW):
    @contextmanager
    def write_session():
        with Session(engine, expire_on_commit=False) as session, session.begin():
            yield session
    return summarize_en.write_english(rid, settings=settings, max_input_chars=30000, engine=engine,
                                      write_engine=engine, write_session=write_session, by="client",
                                      client=client, now=lambda: now)


def report(engine, rid) -> db.Report:
    with Session(engine, expire_on_commit=False) as session:
        return session.get(db.Report, rid)


def steps(engine, step) -> list:
    return [r for r in reversed(db.recent_activity(200, engine=engine)) if r.step == step]


# ---------- writing ----------

def test_writes_english_from_the_source_and_logs_cost(engine):
    rid = add(engine)
    client = FakeClient(answer())
    result = run(engine, rid, client)
    assert result.generated and result.check == "ok" and result.problems == []
    r = report(engine, rid)
    assert r.summary_en.startswith("MarketsGroup reports")
    assert json.loads(r.key_points_en)[0] == "Market size USD 4.2 billion in 2025."
    assert [x["reader"] for x in json.loads(r.readers_en)] == ["主管", "PM", "業務", "研發"]
    assert r.summary_en_check == "ok" and r.summary_en_check_note is None
    assert r.summary_en_prompt_version == "summarize_en_v1" and r.summary_en_at is not None
    assert r.summary == "工業乙太網路交換器市場 4.2 billion 美元。"       # the Chinese summary is untouched
    call = client.calls[0]
    prompt = call["messages"][0]["content"]
    assert SOURCE in prompt and "- 主管 (Executives): score 3, primary reader" in prompt
    assert "- 研發 (R&D): score 1" in prompt
    assert "English summary" in call["system"][0]["text"]
    assert call["output_config"]["format"]["schema"] == summarize_en.ENGLISH_SCHEMA
    assert len(steps(engine, "summarize_en")) == 1 and steps(engine, "summarize_en")[0].cost_usd > 0
    done = steps(engine, "summarize_en_result")
    assert len(done) == 1 and done[0].error is None and "by client" in done[0].reason
    assert done[0].cost_usd == pytest.approx(result.cost_usd)


def test_second_request_returns_the_saved_version_without_an_ai_call(engine):
    rid = add(engine)
    run(engine, rid, FakeClient(answer()))
    client = FakeClient()                              # no answers: a call would fail
    result = run(engine, rid, client)
    assert not result.generated and client.calls == [] and result.cost_usd == 0


def test_number_not_in_source_is_rewritten_once(engine):
    rid = add(engine)
    client = FakeClient(answer("The market will reach USD 9.9 billion by 2030 according to MarketsGroup."),
                        answer())
    result = run(engine, rid, client)
    assert len(client.calls) == 2 and result.check == "ok"
    retry = client.calls[1]["messages"][0]["content"]
    assert "數字「9.9」不在原文中" in retry


def test_still_wrong_after_rewrite_is_kept_for_review(engine):
    rid = add(engine)
    wrong = answer("The market will reach USD 9.9 billion by 2030 according to MarketsGroup.")
    result = run(engine, rid, FakeClient(wrong, wrong))
    r = report(engine, rid)
    assert result.check == "needs_review" and r.summary_en_check == "needs_review"
    assert "數字「9.9」不在原文中" in r.summary_en_check_note


def test_readers_must_match_the_chinese_summary(engine):
    rid = add(engine)
    result = run(engine, rid, FakeClient(answer(readers=("主管",)), answer(readers=("主管",))))
    assert result.check == "needs_review"
    assert "讀者應該是 主管、PM、業務、研發" in report(engine, rid).summary_en_check_note


def test_summary_over_the_word_limit_is_a_problem(engine):
    rid = add(engine)
    long = "MarketsGroup reports growth. " + "word " * 200
    result = run(engine, rid, FakeClient(answer(long), answer(long)))
    assert any("超過 180 字" in p for p in result.problems)


def test_snippet_only_summary_gets_the_english_label(engine):
    rid = add(engine, basis="snippet_only", extract_status="failed")
    short = answer("MarketsGroup says the market grows at a CAGR of 7.2% in the snippet.",
                   points=["CAGR 7.2%.", "Short snippet.", "No more data."])
    client = FakeClient(short, short)
    result = run(engine, rid, client)
    assert report(engine, rid).summary_en.startswith(summarize_en.SNIPPET_LABEL_EN)
    # checked against the snippet only: the reasons' 41% is not in it
    assert "search snippet only" in client.calls[0]["messages"][0]["content"]
    assert result.problems == ["數字「41」不在原文中"]


def test_redoing_the_chinese_summary_clears_the_english_one(engine):
    rid = add(engine)
    run(engine, rid, FakeClient(answer()))
    reset_summary([rid], engine=engine)
    r = report(engine, rid)
    assert r.summary_en is None and r.readers_en is None and r.summary_en_check is None


# ---------- refusals: nothing written, no AI call ----------

def test_missing_report_and_unsummarized_report(engine):
    with pytest.raises(summarize_en.NotFound):
        run(engine, 999, FakeClient())
    rid = add(engine, status="new")
    with pytest.raises(summarize_en.NotReady, match="還沒有中文摘要"):
        run(engine, rid, FakeClient())
    rid = add(engine, readers=[])
    with pytest.raises(summarize_en.NotReady, match="不完整"):
        run(engine, rid, FakeClient())


def test_cost_limit_counts_the_last_24_hours(engine):
    rid = add(engine)
    db.log_activity("summarize_en", cost_usd=0.6, engine=engine)
    db.log_activity("summarize_en", cost_usd=0.5, engine=engine)
    client = FakeClient(answer())
    with pytest.raises(summarize_en.OverBudget, match="US\\$1.10"):
        run(engine, rid, client, now=datetime.now(UTC))
    assert client.calls == [] and report(engine, rid).summary_en is None
    # a day later the same spending no longer counts
    result = run(engine, rid, client, now=datetime.now(UTC) + timedelta(hours=25))
    assert result.generated


def test_no_api_key_on_the_server(engine, monkeypatch):
    rid = add(engine)
    monkeypatch.setattr(summarize_en, "has_api_key", lambda: False)
    with pytest.raises(summarize_en.NoApiKey):
        run(engine, rid, None)


def test_one_at_a_time(engine):
    rid = add(engine)
    assert summarize_en._one_at_a_time.acquire(blocking=False)
    try:
        with pytest.raises(summarize_en.Busy):
            run(engine, rid, FakeClient(answer()))
    finally:
        summarize_en._one_at_a_time.release()


def test_truncated_answer_is_an_error_and_logged(engine):
    rid = add(engine)
    with pytest.raises(summarize_en.EnglishError, match="截斷"):
        run(engine, rid, FakeClient("TRUNCATED"))
    assert report(engine, rid).summary_en is None
    assert steps(engine, "summarize_en_result")[0].status == "error"


def test_chinese_summary_changed_meanwhile_is_not_saved(engine):
    rid = add(engine)

    def change():
        with Session(engine) as session, session.begin():
            session.get(db.Report, rid).summary = "新的中文摘要。"
    with pytest.raises(summarize_en.EnglishError, match="被更新"):
        run(engine, rid, FakeClient(answer(), on_call=change))
    assert report(engine, rid).summary_en is None


def test_config_has_the_english_table():
    s = load_english_settings()
    assert s.prompt_version == "summarize_en_v1" and s.max_cost_usd_per_day == 1.0


# ---------- API ----------

def add_api_report(client, rid=1, **fields):
    base = dict(id=rid, url=f"https://example.com/r{rid}", title=f"Report {rid}", status="summarized",
                summary=f"Summary {rid}", summary_basis="full_text", extract_status="ok", extracted_text=SOURCE,
                readers=json.dumps(READERS_ZH, ensure_ascii=False), relevance_level="高", keyword_id="MT-08",
                source_domain="example.com", created_at=datetime(2026, 11, rid, 10, 0),
                summarized_at=datetime(2026, 11, 2))
    base.update(fields)
    with Session(client.app.state.engine) as session, session.begin():
        session.add(db.Report(**base))


def test_api_writes_once_and_detail_shows_it(make_client):  # noqa: F811
    client = make_client()
    add_api_report(client)
    fake = FakeClient(answer())
    client.app.state.llm_client = fake
    detail = client.get("/api/reports/1").json()
    assert detail["english"] is None and detail["english_available"] is True
    r = client.put("/api/reports/1/english", json={}, headers=CSRF)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["generated"] is True and body["english"]["check"] == "ok" and body["cost_usd"] > 0
    assert body["english"]["readers"][0] == {"reader": "主管", "reason": "Specific reason for 主管 citing 41% share."}
    detail = client.get("/api/reports/1").json()["english"]
    assert detail["summary"].startswith("MarketsGroup") and detail["generated_at"].endswith("Z")
    again = client.put("/api/reports/1/english", json={}, headers=CSRF).json()
    assert again["generated"] is False and len(fake.calls) == 1


def test_api_write_rules(make_client):  # noqa: F811
    client = make_client()
    add_api_report(client)
    client.app.state.llm_client = FakeClient(answer())
    assert make_client(log_in=False).put("/api/reports/1/english", json={}, headers=CSRF).status_code == 401
    assert client.put("/api/reports/1/english", json={}).status_code == 403          # no X-MIR-Request
    assert client.put("/api/reports/1/english", json={"lang": "en"}, headers=CSRF).status_code == 422
    assert client.app.state.llm_client.calls == []


def test_api_error_statuses(make_client, monkeypatch):  # noqa: F811
    client = make_client()
    add_api_report(client, 1)
    add_api_report(client, 2, status="new")
    assert client.put("/api/reports/2/english", json={}, headers=CSRF).status_code == 409
    monkeypatch.setattr(summarize_en, "has_api_key", lambda: False)
    r = client.put("/api/reports/1/english", json={}, headers=CSRF)
    assert r.status_code == 501 and "API key" in r.json()["detail"]
    client.app.state.llm_client = FakeClient(answer())
    db.log_activity("summarize_en", cost_usd=2.0, engine=client.app.state.engine)
    r = client.put("/api/reports/1/english", json={}, headers=CSRF)
    assert r.status_code == 429 and "上限" in r.json()["detail"]


# ---------- review fixes ----------

def test_saved_version_is_returned_even_while_another_is_being_written(engine):
    rid = add(engine)
    run(engine, rid, FakeClient(answer()))
    assert summarize_en._one_at_a_time.acquire(blocking=False)
    try:
        assert run(engine, rid, FakeClient()).generated is False       # no 409 for a saved one
    finally:
        summarize_en._one_at_a_time.release()


def test_refusals_are_logged(engine, monkeypatch):
    rid = add(engine)
    monkeypatch.setattr(summarize_en, "has_api_key", lambda: False)
    with pytest.raises(summarize_en.NoApiKey):
        run(engine, rid, None)
    row = steps(engine, "summarize_en_result")[-1]
    assert row.status == "error" and "API key" in row.error and "refused (NoApiKey)" in row.reason
    db.log_activity("summarize_en", cost_usd=5.0, engine=engine)
    with pytest.raises(summarize_en.OverBudget):
        run(engine, rid, FakeClient(answer()), now=datetime.now(UTC))
    assert "上限" in steps(engine, "summarize_en_result")[-1].error


def test_no_rewrite_once_the_first_call_reached_the_cap(engine):
    rid = add(engine)
    wrong = answer("The market will reach USD 9.9 billion by 2030 according to MarketsGroup.")
    cheap = EnglishSettings("summarize_en_v1", "medium", 4000, max_cost_usd_per_day=0.01)
    client = FakeClient(wrong, wrong)
    result = run(engine, rid, client, settings=cheap, now=datetime.now(UTC))
    assert len(client.calls) == 1 and result.check == "needs_review"
    assert "已達每日花費上限，沒有重寫" in report(engine, rid).summary_en_check_note


def test_calls_use_a_short_timeout_and_one_retry(engine):
    rid = add(engine)
    client = FakeClient(answer())
    options = []

    def with_options(**kw):
        options.append(kw)
        return client
    client.with_options = with_options
    run(engine, rid, client)
    assert options == [{"timeout": summarize_en.CALL_TIMEOUT_SECONDS, "max_retries": 1}]
