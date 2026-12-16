"""Single entry point for Claude calls. Other modules must not import anthropic.

- call_haiku():  claude-haiku-5-5, cheap relevance filtering
- call_sonnet(): claude-sonnet-5-5, summaries / classification / newsletters

Every call (success or failure) writes one activity_log row with tokens and an
estimated cost. Prompts come from src/mir/prompts/*.md via load_prompt().

Run `python -m mir.llm` for a minimal Haiku call that checks the API key.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from dataclasses import dataclass
from typing import Any

import anthropic
from dotenv import load_dotenv

from mir.budget import BUDGET_CODE, budget_status, exceeded_message, exceeded_params
from mir.db import PROJECT_ROOT, init_db, log_activity
from mir.prompts import load_prompt

HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-5"

# USD per 1M tokens: (input, output, cache_read). Source: Anthropic price list
# as of 2026-11. Cache writes are billed at 1.25x input.
PRICES: dict[str, tuple[float, float, float]] = {
    HAIKU: (0.10, 0.50, 0.01),
    SONNET: (2.00, 10.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 0.20),  # server-side fallback model
    "claude-opus-5-5": (4.00, 20.00, 0.20),
}
# Haiku 5.5 charges more when the prompt exceeds 100K tokens.
HAIKU_LONG_PROMPT_THRESHOLD = 100_000
HAIKU_LONG_PROMPT_PRICES = (0.50, 2.50, 0.05)
CACHE_WRITE_MULTIPLIER = 1.25


class LLMError(RuntimeError):
    """Claude call failed or was refused. Already logged to activity_log."""


class LLMUnavailable(LLMError):
    """The service could not be used (no connection, too many requests, a server error, the key, an account without
    credit or the saved budget limit): the request itself was not the reason, and the same request may work later."""


class MonthlyBudgetExceeded(LLMError):
    """This month's AI spending reached the limit; the call was not sent. Logged as step budget_stop.
    `params` (i18n): spent and limit in US$, for the dashboard's own sentence."""
    code = BUDGET_CODE
    params: dict | None = None


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str            # model that actually answered (may differ after a fallback)
    stop_reason: str | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float
    cache_savings_usd: float = 0.0   # vs. sending the cached part at the normal input price

    @property
    def truncated(self) -> bool:
        return self.stop_reason == "max_tokens"


_client: anthropic.Anthropic | None = None


# 低 needs no topic id (filter rejects 高/中 without one, and the fake AI cannot know the test topics); uploads
# are summarized whatever the relevance (D3), so this also walks the U-08 path.
FAKE_VERDICT = json.dumps({"relevance": "低", "reason": "fake AI（測試用）", "topic_ids": [],
                           "product_lines": [], "report_type": "研究報告", "content_type": "news"},
                           ensure_ascii=False)
FAKE_IDENTITY = json.dumps({"verdict": "same", "reason": "fake AI（測試用）"}, ensure_ascii=False)
FAKE_SUMMARY = json.dumps({
    "summary": "這是測試用假 AI 產生的摘要，不含任何資料型數字。",
    "key_points": ["測試重點一", "測試重點二", "測試重點三"],
    "cited_numbers": [],
    "readers": [{"reader": "業務", "score": 1, "reason": "測試用理由"},
                {"reader": "研發", "score": 3, "reason": "測試用理由"},
                {"reader": "PM", "score": 1, "reason": "測試用理由"},
                {"reader": "主管", "score": 1, "reason": "測試用理由"}],
    "primary_reader": "研發"}, ensure_ascii=False)


class _FakeMessages:
    def __init__(self, text: str):
        self._text = text

    def create(self, **kwargs):
        schema = kwargs.get("output_config", {}).get("format", {}).get("schema", {})
        text = FAKE_IDENTITY if "verdict" in schema.get("properties", {}) else self._text     # is the PDF the report
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)], model=None, stop_reason="end_turn",
            stop_details=None, usage=SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0,
                                                     cache_creation_input_tokens=0))


class FakeAIClient:
    """MIR_FAKE_AI=1 (end-to-end tests only): canned valid answers, cost 0, no network."""

    def __init__(self):
        self.messages = _FakeMessages(FAKE_VERDICT)
        self.beta = SimpleNamespace(messages=_FakeMessages(FAKE_SUMMARY))


def fake_ai_enabled(db_path: str | os.PathLike | None = None) -> bool:
    """The single gate for the fake AI: False unless MIR_FAKE_AI=1; when it is 1 the safety conditions are checked
    every time and a misconfiguration raises LLMError (never silently falls back to the real AI or to fake
    answers). db_path: the database actually opened (default: MIR_DB_PATH)."""
    if os.environ.get("MIR_FAKE_AI", "").strip() != "1":
        return False
    _check_fake_ai_allowed(db_path)
    return True


def _check_fake_ai_allowed(db_path: str | os.PathLike | None = None) -> None:
    """The fake AI may only run against a throw-away database in the OS temp folder, never with a real key."""
    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
        raise LLMError("MIR_FAKE_AI=1 不能和 ANTHROPIC_API_KEY 一起用：請清空 ANTHROPIC_API_KEY")
    raw = str(db_path).strip() if db_path else os.environ.get("MIR_DB_PATH", "").strip()
    temp = Path(tempfile.gettempdir()).resolve()
    if not raw or not Path(raw).resolve().is_relative_to(temp):
        raise LLMError("MIR_FAKE_AI=1 只能用在系統暫存資料夾裡的資料庫：請把 MIR_DB_PATH 設到暫存資料夾")
    if os.environ.get("MIR_WEB_DIST", "").strip():
        raise LLMError("MIR_FAKE_AI=1 不能用在正式模式：請不要設定 MIR_WEB_DIST")


def get_client() -> anthropic.Anthropic:
    """Lazily build the client. The key comes from .env and is never printed."""
    global _client
    if fake_ai_enabled():
        return FakeAIClient()           # type: ignore[return-value]
    if _client is None:
        load_dotenv(PROJECT_ROOT / ".env")
        _client = anthropic.Anthropic()
    return _client


def has_api_key() -> bool:
    """True when ANTHROPIC_API_KEY is set (environment or .env). The key itself is never returned."""
    load_dotenv(PROJECT_ROOT / ".env")
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def estimate_cost(model: str, input_tokens: int, output_tokens: int,
                  cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> float:
    if model not in PRICES:
        raise ValueError(f"沒有 {model} 的價格，請在 llm.PRICES 加上")
    price_in, price_out, price_cache_read = PRICES[model]
    total_prompt = input_tokens + cache_read_tokens + cache_write_tokens
    if model == HAIKU and total_prompt > HAIKU_LONG_PROMPT_THRESHOLD:
        price_in, price_out, price_cache_read = HAIKU_LONG_PROMPT_PRICES
    cost = (
        input_tokens * price_in
        + cache_write_tokens * price_in * CACHE_WRITE_MULTIPLIER
        + cache_read_tokens * price_cache_read
        + output_tokens * price_out
    ) / 1_000_000
    return round(cost, 8)


def cache_savings(model: str, cache_read_tokens: int, cache_write_tokens: int) -> float:
    """US$ saved by prompt caching compared with no caching (can be negative on a
    cache write that is never read again)."""
    if model not in PRICES or not (cache_read_tokens or cache_write_tokens):
        return 0.0
    price_in, _, price_cache_read = PRICES[model]
    saved = (cache_read_tokens * (price_in - price_cache_read)
             - cache_write_tokens * price_in * (CACHE_WRITE_MULTIPLIER - 1)) / 1_000_000
    return round(saved, 8)


def _text_of(response: Any) -> str:
    return "".join(b.text for b in response.content if getattr(b, "type", None) == "text").strip()


def _call(
    *,
    model: str,
    step: str,
    prompt: str,
    system: str | None,
    max_tokens: int,
    effort: str | None,
    json_schema: dict | None,
    cache_system: bool,
    run_id: str | None,
    keyword_id: str | None,
    client: anthropic.Anthropic | None,
    engine,
    timeout: float | None = None,
    max_retries: int | None = None,
) -> LLMResult:
    # Monthly budget (s23): checked before anything is sent, so every caller is stopped the same way.
    try:
        status = budget_status(engine)
    except ValueError as exc:       # a damaged saved limit: do not guess, stop and say why
        message = f"無法確認本月 AI 花費上限：{exc}"
        log_activity("budget_stop", source=model, run_id=run_id, keyword_id=keyword_id, engine=engine,
                     reason="設定頁存的每月上限不能用", reason_code="activity.budget_limit_unusable",
                     error=message)
        raise LLMUnavailable(message) from exc
    if status["exceeded"]:
        message = exceeded_message(status)
        log_activity("budget_stop", source=model, run_id=run_id, keyword_id=keyword_id, engine=engine,
                     reason=f"本月已花 US${status['month_spent_usd']:.2f}，上限 US${status['monthly_limit_usd']:g}",
                     reason_code="activity.budget_stop", reason_params=exceeded_params(status),
                     error=message)
        stopped = MonthlyBudgetExceeded(message)
        stopped.params = exceeded_params(status)
        raise stopped
    client = client or get_client()
    if timeout is not None and hasattr(client, "with_options"):
        # a caller that holds a lock or a cost cap must not wait 10 minutes with silent retries
        client = client.with_options(timeout=timeout, max_retries=2 if max_retries is None else max_retries)
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system and cache_system:
        # Prompt caching: the fixed system prompt (rules, examples, workbook tables)
        # is cached; only the per-report user message changes between calls.
        params["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    elif system:
        params["system"] = system
    output_config: dict[str, Any] = {}
    if effort:
        output_config["effort"] = effort
    if json_schema:
        # Structured outputs: the reply is guaranteed to be JSON matching the schema.
        output_config["format"] = {"type": "json_schema", "schema": json_schema}
    if output_config:
        params["output_config"] = output_config

    log_ctx = {"run_id": run_id, "keyword_id": keyword_id, "engine": engine}
    try:
        if model == SONNET:
            # Server-side fallback: if Sonnet 5.5 declines, the API retries on a
            # suitable model inside the same call.
            response = client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                **params,
            )
        else:
            response = client.messages.create(**params)
    except anthropic.APIError as exc:
        log_activity(step, source=model, error=exc, **log_ctx)
        code = getattr(exc, "status_code", None)        # None: no answer at all (connection, timeout)
        no_credit = "credit balance" in str(exc).lower()        # an empty account answers with HTTP 400
        unavailable = code is None or code >= 500 or code in (401, 403, 408, 409, 429) or no_credit
        kind = LLMUnavailable if unavailable else LLMError
        raise kind(f"{model} 呼叫失敗：{type(exc).__name__}") from exc

    usage = response.usage
    served_by = getattr(response, "model", None) or model
    input_tokens = usage.input_tokens or 0
    output_tokens = usage.output_tokens or 0
    cache_read = getattr(usage, "cache_read_input_tokens", None) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", None) or 0
    price_model = served_by if served_by in PRICES else model
    cost = estimate_cost(price_model, input_tokens, output_tokens, cache_read, cache_write)

    reason = f"stop_reason={response.stop_reason}"
    if served_by != model:
        reason += f"; answered by fallback {served_by}"
    error = None
    if response.stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        category = getattr(details, "category", None) if details else None
        error = f"refusal (category={category})"
    elif response.stop_reason == "max_tokens":
        reason += "; output truncated, raise max_tokens"

    savings = cache_savings(price_model, cache_read, cache_write)
    if cache_read or cache_write:
        reason += f"; cache read={cache_read} write={cache_write} saved=US${savings:.6f}"
    log_activity(
        step, source=served_by, reason=reason,
        input_tokens=input_tokens + cache_read + cache_write,
        output_tokens=output_tokens, cache_read_tokens=cache_read, cache_write_tokens=cache_write,
        cost_usd=cost, error=error, **log_ctx,
    )
    if error:
        raise LLMError(f"{served_by} 拒絕回答：{error}")

    return LLMResult(
        text=_text_of(response), model=served_by, stop_reason=response.stop_reason,
        input_tokens=input_tokens, output_tokens=output_tokens,
        cache_read_tokens=cache_read, cache_write_tokens=cache_write, cost_usd=cost,
        cache_savings_usd=savings,
    )


def call_haiku(prompt: str, *, step: str, system: str | None = None,
               max_tokens: int = 4096, effort: str | None = "low",
               json_schema: dict | None = None, cache_system: bool = False,
               run_id: str | None = None, keyword_id: str | None = None,
               client: anthropic.Anthropic | None = None, engine=None) -> LLMResult:
    """Haiku 5.5 for cheap, high-volume work (relevance filtering).

    json_schema: optional JSON Schema; the reply text is then JSON matching it.
    cache_system: cache the system prompt (use when it is the same for many calls).
    """
    return _call(model=HAIKU, step=step, prompt=prompt, system=system,
                 max_tokens=max_tokens, effort=effort, json_schema=json_schema,
                 cache_system=cache_system, run_id=run_id,
                 keyword_id=keyword_id, client=client, engine=engine)


def call_sonnet(prompt: str, *, step: str, system: str | None = None,
                max_tokens: int = 16000, effort: str | None = None,
                json_schema: dict | None = None, cache_system: bool = False,
                run_id: str | None = None, keyword_id: str | None = None,
                client: anthropic.Anthropic | None = None, engine=None,
                timeout: float | None = None, max_retries: int | None = None) -> LLMResult:
    """Sonnet 5.5 for summaries, classification, newsletters.

    timeout / max_retries: optional limits for this call (seconds; SDK retries).
    """
    return _call(model=SONNET, step=step, prompt=prompt, system=system,
                 max_tokens=max_tokens, effort=effort, json_schema=json_schema,
                 cache_system=cache_system, run_id=run_id,
                 keyword_id=keyword_id, client=client, engine=engine,
                 timeout=timeout, max_retries=max_retries)


def main() -> int:
    """Minimal Haiku call to confirm the API key works."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    init_db()
    try:
        result = call_haiku(load_prompt("ping"), step="llm_ping", max_tokens=256)
    except LLMError as exc:
        print(f"失敗：{exc}（詳細錯誤已寫入 activity_log）", file=sys.stderr)
        return 1
    print(f"模型：{result.model}")
    print(f"回覆：{result.text}")
    print(f"tokens：輸入 {result.input_tokens}、輸出 {result.output_tokens}")
    print(f"估計費用：US${result.cost_usd:.6f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
