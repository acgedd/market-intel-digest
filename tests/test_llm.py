"""Tests for mir.llm with a fake client (no network, no cost)."""

from types import SimpleNamespace

import anthropic
import pytest

from mir import db, llm
from mir.llm import LLMError, call_haiku, call_sonnet, estimate_cost
from mir.prompts import load_prompt

try:
    import httpx2 as _http
except ImportError:  # older SDKs use httpx
    import httpx as _http


def fake_response(text="OK", model=llm.HAIKU, stop_reason="end_turn",
                  input_tokens=100, output_tokens=10, cache_read=0, cache_write=0,
                  stop_details=None):
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""),
                 SimpleNamespace(type="text", text=text)],
        model=model,
        stop_reason=stop_reason,
        stop_details=stop_details,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                              cache_read_input_tokens=cache_read,
                              cache_creation_input_tokens=cache_write),
    )


class FakeMessages:
    def __init__(self, response=None, exc=None):
        self.response, self.exc, self.calls = response, exc, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc:
            raise self.exc
        return self.response


class FakeClient:
    def __init__(self, response=None, exc=None):
        self.messages = FakeMessages(response, exc)
        self.beta = SimpleNamespace(messages=FakeMessages(response, exc))


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'llm.db').as_posix()}"))


def test_haiku_returns_text_and_logs(engine):
    client = FakeClient(fake_response(input_tokens=1000, output_tokens=200))
    result = call_haiku("hi", step="filter", run_id="r1", keyword_id="MT-01",
                        client=client, engine=engine)
    assert result.text == "OK"
    assert result.model == llm.HAIKU
    sent = client.messages.calls[0]
    assert sent["model"] == "claude-haiku-5-5"
    assert sent["output_config"] == {"effort": "low"}

    [row] = db.recent_activity(engine=engine)
    assert (row.step, row.source, row.keyword_id, row.run_id) == ("filter", llm.HAIKU, "MT-01", "r1")
    assert (row.input_tokens, row.output_tokens) == (1000, 200)
    assert row.cost_usd == pytest.approx((1000 * 0.10 + 200 * 0.50) / 1e6)
    assert row.status == "ok"


def test_sonnet_uses_fallback_beta(engine):
    client = FakeClient(fake_response(model=llm.SONNET))
    result = call_sonnet("summarize", step="summary", client=client, engine=engine)
    sent = client.beta.messages.calls[0]
    assert sent["model"] == "claude-sonnet-5-5"
    assert sent["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in sent["betas"]
    assert client.messages.calls == []
    assert result.model == llm.SONNET


def test_fallback_model_recorded(engine):
    client = FakeClient(fake_response(model="claude-sonnet-5"))
    result = call_sonnet("x", step="summary", client=client, engine=engine)
    [row] = db.recent_activity(engine=engine)
    assert result.model == "claude-sonnet-5"
    assert row.source == "claude-sonnet-5"
    assert "fallback" in row.reason


def test_refusal_logged_and_raised(engine):
    details = SimpleNamespace(category="cyber", explanation="...")
    client = FakeClient(fake_response(stop_reason="refusal", stop_details=details))
    with pytest.raises(LLMError, match="拒絕"):
        call_haiku("x", step="filter", client=client, engine=engine)
    [row] = db.recent_activity(engine=engine)
    assert row.status == "error"
    assert "cyber" in row.error
    assert row.cost_usd is not None  # refused calls still cost money


def test_truncation_flagged(engine):
    client = FakeClient(fake_response(stop_reason="max_tokens"))
    result = call_haiku("x", step="filter", client=client, engine=engine)
    assert result.truncated
    [row] = db.recent_activity(engine=engine)
    assert "truncated" in row.reason


def test_api_error_logged_and_raised(engine):
    exc = anthropic.APIConnectionError(request=_http.Request("POST", "https://api.anthropic.com"))
    client = FakeClient(exc=exc)
    with pytest.raises(LLMError, match="呼叫失敗"):
        call_haiku("x", step="filter", client=client, engine=engine)
    [row] = db.recent_activity(engine=engine)
    assert row.status == "error"
    assert "APIConnectionError" in row.error


def test_system_prompt_and_effort_passed(engine):
    client = FakeClient(fake_response(model=llm.SONNET))
    call_sonnet("x", step="s", system="You are...", effort="medium", client=client, engine=engine)
    sent = client.beta.messages.calls[0]
    assert sent["system"] == "You are..."
    assert sent["output_config"] == {"effort": "medium"}


def test_estimate_cost_rates():
    assert estimate_cost(llm.SONNET, 1_000_000, 1_000_000) == pytest.approx(12.0)
    assert estimate_cost(llm.HAIKU, 1_000_000, 0) == pytest.approx(0.50)  # >100K prompt tier
    assert estimate_cost(llm.HAIKU, 50_000, 0) == pytest.approx(0.005)
    assert estimate_cost(llm.SONNET, 0, 0, cache_read_tokens=1_000_000) == pytest.approx(0.10)
    assert estimate_cost(llm.SONNET, 0, 0, cache_write_tokens=1_000_000) == pytest.approx(2.5)


def test_estimate_cost_unknown_model():
    with pytest.raises(ValueError, match="價格"):
        estimate_cost("claude-unknown", 1, 1)


def test_load_prompt():
    assert "OK" in load_prompt("ping")


def test_load_prompt_substitution(tmp_path, monkeypatch):
    from mir import prompts
    monkeypatch.setattr(prompts, "PROMPT_DIR", tmp_path)
    (tmp_path / "t.md").write_text('Topic: $topic {"json": true}', encoding="utf-8")
    assert load_prompt("t", topic="TSN") == 'Topic: TSN {"json": true}'
    with pytest.raises(KeyError):
        load_prompt("t", other="x")


def test_load_prompt_missing():
    with pytest.raises(FileNotFoundError):
        load_prompt("does-not-exist")


def test_cache_system_sends_cache_control_and_logs_cache_tokens(engine):
    client = FakeClient(fake_response(input_tokens=100, output_tokens=10, cache_read=5000))
    result = call_haiku("hi", step="filter", system="RULES", cache_system=True,
                        client=client, engine=engine)
    sent = client.messages.calls[0]["system"]
    assert sent == [{"type": "text", "text": "RULES", "cache_control": {"type": "ephemeral"}}]
    row = db.recent_activity(engine=engine)[0]
    assert row.cache_read_tokens == 5000 and row.cache_write_tokens == 0
    assert row.input_tokens == 5100
    assert result.cache_savings_usd == pytest.approx(5000 * (0.10 - 0.01) / 1_000_000)


def test_system_without_cache_is_plain_string(engine):
    client = FakeClient(fake_response())
    call_haiku("hi", step="t", system="RULES", client=client, engine=engine)
    assert client.messages.calls[0]["system"] == "RULES"


def test_cache_savings_negative_on_write_only():
    assert llm.cache_savings(llm.HAIKU, 0, 1_000_000) == pytest.approx(-0.025)
    assert llm.cache_savings(llm.HAIKU, 0, 0) == 0.0
