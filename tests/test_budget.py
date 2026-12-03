"""s23 Task S1: monthly AI budget (budget.py, the check in llm._call, English and newsletter 429).

Fake clients and temporary SQLite only: no network, no cost.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from mir import budget, db, llm, newsletter, summarize_en
from mir.llm import MonthlyBudgetExceeded, call_haiku, call_sonnet
from tests import test_filter as tf
from tests import test_pipeline as tp
from tests import test_summarize as ts
from tests.test_llm import FakeClient as LlmFakeClient
from tests.test_llm import fake_response
from tests.test_newsletter import add as add_newsletter_report
from tests.test_newsletter import answer as newsletter_answer
from tests.test_newsletter import generate as generate_newsletter
from tests.test_summarize_en import FakeClient as EnglishFakeClient
from tests.test_summarize_en import add as add_english_report
from tests.test_summarize_en import answer as english_answer
from tests.test_summarize_en import run as run_english

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'budget.db').as_posix()}"))


def spend(engine, cost: float, *, source: str | None = "claude-sonnet-5-5", step: str = "summarize",
          when: datetime | None = None) -> None:
    """One activity_log row with a cost; `when` is UTC (naive or aware)."""
    with Session(engine) as session, session.begin():
        row = db.ActivityLog(step=step, source=source, cost_usd=cost)
        if when is not None:
            row.created_at = when.replace(tzinfo=None)
        session.add(row)


def set_limit(engine, usd: float) -> None:
    with Session(engine) as session, session.begin():
        session.add(db.AppSetting(key=db.RUN_SETTINGS_KEY, value={"monthly_ai_budget_usd": usd},
                                  updated_at=datetime(2026, 12, 1)))


# ---------- what counts ----------

def test_month_spent_counts_only_ai_call_rows(engine):
    when = datetime(2026, 12, 5, 3, 0)
    spend(engine, 0.5, source="claude-haiku-5-5", step="filter", when=when)
    spend(engine, 1.0, source="claude-sonnet-5-5", step="summarize", when=when)
    spend(engine, 1.5, source=None, step="pipeline_step", when=when)       # aggregate row: same money again
    spend(engine, 0.5, source=None, step="filter_run", when=when)
    assert budget.month_spent_usd(engine, NOW) == pytest.approx(1.5)


def test_fallback_model_rows_count_too(engine):
    spend(engine, 0.25, source="claude-sonnet-5", when=datetime(2026, 12, 5))
    assert budget.month_spent_usd(engine, NOW) == pytest.approx(0.25)


def test_month_start_taiwan():
    now = datetime(2026, 11, 30, 16, 30, tzinfo=UTC)         # 2026-12-01 00:30 in Taiwan
    assert budget.month_start_utc(now) == datetime(2026, 11, 30, 16, 0)
    assert budget.month_start_utc(datetime(2026, 11, 30, 15, 59, tzinfo=UTC)) == datetime(2026, 10, 31, 16, 0)


def test_previous_month_rows_are_not_counted(engine):
    now = datetime(2026, 11, 30, 16, 30, tzinfo=UTC)
    spend(engine, 3.0, when=datetime(2026, 11, 30, 15, 59))      # Taiwan 11/30 23:59: last month
    spend(engine, 0.7, when=datetime(2026, 11, 30, 16, 0))       # Taiwan 12/01 00:00: this month
    assert budget.month_spent_usd(engine, now) == pytest.approx(0.7)


def test_limit_from_app_settings_over_config(engine):
    assert budget.monthly_limit_usd(engine) == 10.0               # no row: config/schedule.toml
    set_limit(engine, 5.0)
    assert budget.monthly_limit_usd(engine) == 5.0


def test_limit_falls_back_to_config_on_a_database_without_the_table(tmp_path):
    from sqlalchemy import create_engine
    engine = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    db.Base.metadata.create_all(engine, tables=[db.ActivityLog.__table__])     # a database from before s23
    assert budget.monthly_limit_usd(engine) == 10.0
    assert budget.budget_status(engine, NOW) == {"month_spent_usd": 0.0, "monthly_limit_usd": 10.0,
                                                 "exceeded": False}


def test_budget_status(engine):
    set_limit(engine, 2.0)
    spend(engine, 1.5, when=datetime(2026, 12, 5))
    assert budget.budget_status(engine, NOW) == {"month_spent_usd": 1.5, "monthly_limit_usd": 2.0,
                                                 "exceeded": False}
    spend(engine, 0.5, when=datetime(2026, 12, 6))
    status = budget.budget_status(engine, NOW)
    assert status["exceeded"] is True and status["month_spent_usd"] == pytest.approx(2.0)


# ---------- llm._call ----------

def test_llm_refuses_when_over_budget(engine):
    spend(engine, 10.0, when=datetime.now(UTC))
    client = LlmFakeClient(fake_response())
    with pytest.raises(MonthlyBudgetExceeded, match="本月 AI 花費 US\\$10.00 已達上限 US\\$10，停止呼叫 AI"):
        call_haiku("hi", step="filter", run_id="r1", keyword_id="MT-01", client=client, engine=engine)
    assert client.messages.calls == [] and client.beta.messages.calls == []
    [stop] = [r for r in db.recent_activity(engine=engine) if r.step == "budget_stop"]
    assert stop.status == "error" and "停止呼叫 AI" in stop.error
    assert "10.00" in stop.reason and (stop.run_id, stop.keyword_id) == ("r1", "MT-01")
    assert stop.input_tokens is None and stop.cost_usd is None


def test_llm_refusal_is_an_llm_error_and_covers_sonnet(engine):
    spend(engine, 10.0, when=datetime.now(UTC))
    client = LlmFakeClient(fake_response())
    with pytest.raises(llm.LLMError):
        call_sonnet("hi", step="summarize", client=client, engine=engine)
    assert client.beta.messages.calls == []


def test_budget_stop_rows_do_not_add_to_the_spend(engine):
    spend(engine, 10.0, when=datetime.now(UTC))
    for _ in range(2):
        with pytest.raises(MonthlyBudgetExceeded):
            call_haiku("hi", step="filter", client=LlmFakeClient(fake_response()), engine=engine)
    assert budget.month_spent_usd(engine) == pytest.approx(10.0)


def test_llm_allows_under_budget(engine):
    spend(engine, 9.99, when=datetime.now(UTC))
    client = LlmFakeClient(fake_response())
    assert call_haiku("hi", step="filter", client=client, engine=engine).text == "OK"
    assert len(client.messages.calls) == 1
    assert not [r for r in db.recent_activity(engine=engine) if r.step == "budget_stop"]


def test_llm_stops_once_this_calls_cost_reaches_the_limit(engine):
    set_limit(engine, 0.0001)
    client = LlmFakeClient(fake_response(input_tokens=5000, output_tokens=500))
    call_haiku("hi", step="filter", client=client, engine=engine)         # 0 spent: goes out
    with pytest.raises(MonthlyBudgetExceeded):
        call_haiku("hi", step="filter", client=client, engine=engine)     # the first call's row now counts
    assert len(client.messages.calls) == 1


# ---------- English version and newsletter: 429 ----------

def test_english_over_monthly_budget_429(engine):
    rid = add_english_report(engine)
    spend(engine, 10.0, when=datetime.now(UTC))
    client = EnglishFakeClient(english_answer())
    with pytest.raises(summarize_en.OverBudget, match="本月 AI 花費") as err:
        run_english(engine, rid, client, now=datetime.now(UTC))
    assert err.value.status == 429 and client.calls == []
    refused = [r for r in db.recent_activity(50, engine=engine) if r.step == "summarize_en_result"]
    assert len(refused) == 1 and refused[0].status == "error" and "OverBudget" in refused[0].reason


def test_english_budget_reached_mid_call_is_429(engine, monkeypatch):
    rid = add_english_report(engine)

    def refuse(*args, **kwargs):
        raise MonthlyBudgetExceeded("本月 AI 花費 US$10.00 已達上限 US$10，停止呼叫 AI")
    monkeypatch.setattr(summarize_en, "call_sonnet", refuse)
    with pytest.raises(summarize_en.OverBudget) as err:
        run_english(engine, rid, EnglishFakeClient(), now=datetime.now(UTC))
    assert err.value.status == 429
    assert [r for r in db.recent_activity(50, engine=engine) if r.step == "summarize_en_result"][0].error


def test_english_no_rewrite_once_the_monthly_cap_is_reached(engine):
    rid = add_english_report(engine)
    set_limit(engine, 0.0001)
    wrong = english_answer("The market will reach USD 9.9 billion by 2030 according to MarketsGroup.")
    client = EnglishFakeClient(wrong, wrong)
    result = run_english(engine, rid, client, now=datetime.now(UTC))
    assert len(client.calls) == 1 and result.check == "needs_review"
    with Session(engine) as session:
        assert "已達本月 AI 花費上限，沒有重寫" in session.get(db.Report, rid).summary_en_check_note


def test_newsletter_over_monthly_budget_429(engine):
    add_newsletter_report(engine, 1)
    spend(engine, 10.0, when=datetime.now(UTC))
    client = EnglishFakeClient(newsletter_answer())
    with pytest.raises(newsletter.OverBudget, match="本月 AI 花費") as err:
        generate_newsletter(engine, "rd", client, now=datetime.now(UTC))
    assert err.value.status == 429 and client.calls == []
    refused = [r for r in db.recent_activity(50, engine=engine) if r.step == "newsletter_result"]
    assert len(refused) == 1 and refused[0].status == "error" and "OverBudget" in refused[0].reason


def test_newsletter_budget_reached_mid_call_is_429(engine, monkeypatch):
    add_newsletter_report(engine, 1)

    def refuse(*args, **kwargs):
        raise MonthlyBudgetExceeded("本月 AI 花費 US$10.00 已達上限 US$10，停止呼叫 AI")
    monkeypatch.setattr(newsletter, "call_sonnet", refuse)
    with pytest.raises(newsletter.OverBudget) as err:
        generate_newsletter(engine, "rd", EnglishFakeClient(), now=datetime.now(UTC))
    assert err.value.status == 429 and not newsletter._one_at_a_time.locked()
    failed = [r for r in db.recent_activity(50, engine=engine) if r.step == "newsletter_result"]
    assert len(failed) == 1 and failed[0].status == "error"


def test_newsletter_no_rewrite_once_the_monthly_cap_is_reached(engine):
    add_newsletter_report(engine, 1)
    set_limit(engine, 0.0001)
    client = EnglishFakeClient(newsletter_answer(summary="市場 US$9.9 億。"), newsletter_answer())
    generate_newsletter(engine, "rd", client, now=datetime.now(UTC))
    assert len(client.calls) == 1
    with Session(engine, expire_on_commit=False) as session:
        row = session.get(db.NewsletterDraft, "研發")
    assert row.check == "needs_review" and "已達本月 AI 花費上限，沒有重寫" in row.check_note


# ---------- filter and summarize: one stop, not one error per report ----------

def budget_stops(engine) -> list:
    return [r for r in db.recent_activity(500, engine=engine) if r.step == "budget_stop"]


def steps_of(engine, step) -> list:
    return [r for r in db.recent_activity(500, engine=engine) if r.step == step]


def test_filter_stops_once_at_the_monthly_cap(engine):
    ids = [tf.add_report(engine, title=t) for t in "abc"]
    set_limit(engine, 0.0001)                          # the first call (about US$0.0002) reaches it
    client = tf.FakeClient(tf.verdict(), tf.verdict(), tf.verdict())
    s = tf.run(engine, client)
    assert len(client.messages.calls) == 1 and len(s.rows) == 1
    assert s.stopped_for_budget and s.monthly_budget_stop
    assert len(budget_stops(engine)) == 1
    with Session(engine) as session:
        first, second, third = (session.get(db.Report, i) for i in ids)
    assert first.relevance_level == "高" and first.filter_error is None
    assert second.filter_error is None and third.filter_error is None
    assert second.relevance_level is None and third.relevance_level is None      # still waiting
    stop = [r for r in steps_of(engine, "filter_run") if r.error]
    assert len(stop) == 1 and "本月" in stop[0].error and "尚有 2 篇未篩選" in stop[0].reason
    assert not [r for r in steps_of(engine, "filter_result") if r.error]


def test_summarize_stops_once_at_the_monthly_cap(engine):
    ids = [ts.add(engine, title=t) for t in "abc"]
    set_limit(engine, 0.001)                           # the first call (about US$0.014) reaches it
    client = ts.FakeClient(ts.output(), ts.output(), ts.output())
    s = ts.run(engine, client)
    assert len(client.calls) == 1 and len(s.rows) == 1
    assert s.stopped_for_budget and s.monthly_budget_stop
    assert len(budget_stops(engine)) == 1
    with Session(engine) as session:
        first, second, third = (session.get(db.Report, i) for i in ids)
    assert first.status == "summarized"
    assert second.summary_error is None and third.summary_error is None
    assert second.status == "new" and third.status == "new"
    stop = [r for r in steps_of(engine, "summarize_run") if r.error]
    assert len(stop) == 1 and "本月" in stop[0].error and "尚有 2 篇未摘要" in stop[0].reason
    assert not [r for r in steps_of(engine, "summarize_result") if r.error]


def test_summarize_keeps_the_first_answer_when_the_rewrite_hits_the_cap(engine):
    rid = ts.add(engine)
    set_limit(engine, 0.001)
    bad = ts.output(summary="市場規模約 58 億美元。" * 5)
    client = ts.FakeClient(bad, ts.output())
    s = ts.run(engine, client)
    assert len(client.calls) == 1 and len(s.rows) == 1 and s.rows[0].error is None
    with Session(engine) as session:
        r = session.get(db.Report, rid)
    assert r.status == "summarized" and r.summary_error is None
    assert r.summary_check == "needs_review"
    assert "已達本月 AI 花費上限，沒有重寫" in r.summary_check_note and "58" in r.summary_check_note
    assert len(budget_stops(engine)) == 1


def test_pipeline_shows_the_monthly_stop(engine):
    tavily = tp.FakeTavily([{"results": [
        {"url": "https://news.example/a", "title": "TSN Report", "content": "snippet a",
         "published_date": "2026-03-04"},
        {"url": "https://news.example/b", "title": "TSN Report 2", "content": "snippet b",
         "published_date": "2026-03-05"}]}])
    ok = tp.httpx.Response(200, text=tp.ARTICLE, headers={"content-type": "text/html"})
    fetcher = tp.fake_fetcher({"https://news.example/a": ok, "https://news.example/b": ok})
    set_limit(engine, 0.0001)
    client = tp.FakeLLM([tp.verdict("高"), tp.verdict("高")], [tp.SUMMARY, tp.SUMMARY])
    s = tp.run(engine, tavily, client, fetcher)
    steps = {x.name: x for x in s.steps}
    assert steps["篩選"].error == "達到本月 AI 花費上限，停止"
    assert len(client.messages.calls) == 1


# ---------- a bad saved limit is an error, not a silent default ----------

@pytest.mark.parametrize("bad", [-1, "10", True, [5]])
def test_bad_saved_limit_raises(engine, bad):
    set_limit(engine, bad)
    with pytest.raises(ValueError, match="monthly_ai_budget_usd"):
        budget.monthly_limit_usd(engine)


def test_llm_stops_and_logs_when_the_saved_limit_is_bad(engine):
    set_limit(engine, -1)
    client = LlmFakeClient(fake_response())
    with pytest.raises(llm.LLMError) as err:
        call_haiku("hi", step="filter", client=client, engine=engine)
    assert not isinstance(err.value, MonthlyBudgetExceeded) and "monthly_ai_budget_usd" in str(err.value)
    assert client.messages.calls == []
    [stop] = budget_stops(engine)
    assert stop.status == "error" and "monthly_ai_budget_usd" in stop.error


def test_english_reports_a_bad_saved_limit_without_calling_the_ai(engine):
    rid = add_english_report(engine)
    set_limit(engine, -1)
    client = EnglishFakeClient(english_answer())
    with pytest.raises(summarize_en.EnglishError, match="monthly_ai_budget_usd") as err:
        run_english(engine, rid, client, now=datetime.now(UTC))
    assert err.value.status == 502 and client.calls == []


def test_newsletter_reports_a_bad_saved_limit_without_calling_the_ai(engine):
    add_newsletter_report(engine, 1)
    set_limit(engine, -1)
    client = EnglishFakeClient(newsletter_answer())
    with pytest.raises(newsletter.NewsletterError, match="monthly_ai_budget_usd") as err:
        generate_newsletter(engine, "rd", client, now=datetime.now(UTC))
    assert err.value.status == 502 and client.calls == []


def test_missing_saved_limit_uses_the_config_default(engine):
    with Session(engine) as session, session.begin():
        session.add(db.AppSetting(key=db.RUN_SETTINGS_KEY, value={"hour": 4}, updated_at=datetime(2026, 12, 1)))
    assert budget.monthly_limit_usd(engine) == 10.0
