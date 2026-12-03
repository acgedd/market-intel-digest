"""s23 Task S1: monthly AI budget (budget.py, the check in llm._call, English and newsletter 429).

Fake clients and temporary SQLite only: no network, no cost.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from mir import budget, db, llm, newsletter, summarize_en
from mir.llm import MonthlyBudgetExceeded, call_haiku, call_sonnet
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
