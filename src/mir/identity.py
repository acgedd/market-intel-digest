"""Is the PDF that was downloaded for a report really that report? One cheap AI call (Haiku) per file.

The word rules of title_match.py decide which download is kept at all. They cannot tell a report from a product
overview, an executive summary, last year's edition or a paper that only cites the report: those use the same words.
So before the text of a downloaded PDF is sent to the expensive model and the summary is called 全文, this step asks
whether the PDF is the full report that the page presents.

- "same": remembered for this file (reports.pdf_checked_sha256), so it is asked once.
- "different" and "unsure": the PDF does not count and is taken away from the report (fullreport.reject_pdf).
- no usable answer: nothing is decided, the question is asked again next time.

Not asked for a PDF the client uploaded and for a report whose own address is the PDF (the download step marks that
one as checked). The caller (summarize.py) acts on the answer and writes the activity row; the call itself is logged
by llm.py like every other (step "report_identity") and counts in the monthly cap.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from mir.db import EXTRACT_OK, Report
from mir.llm import LLMResult, call_haiku
from mir.prompts import load_prompt, neutralize_tags
from mir.settings import SummarizeSettings
from mir.title_match import url_words

STEP_CALL = "report_identity"               # one row per AI call (written by llm.py)
STEP_RESULT = "report_identity_result"      # one row per answer, with what was done (summarize.py)
PDF_SOURCE_DOWNLOAD = "download"
SAME, DIFFERENT, UNSURE, NO_ANSWER = "same", "different", "unsure", "no_answer"

PAGE_CHARS = 1000
PDF_CHARS = 3000
FIELD_CHARS = 300
MAX_OUTPUT_TOKENS = 2000
NOT_KNOWN = "（不明）"


class IdentityVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["same", "different", "unsure"]
    reason: str = Field(min_length=1)


SCHEMA = {
    "type": "object",
    "properties": {"verdict": {"type": "string", "enum": [SAME, DIFFERENT, UNSURE]}, "reason": {"type": "string"}},
    "required": ["verdict", "reason"], "additionalProperties": False}


class UnusableAnswer(ValueError):
    """The AI answered, but not in a way that can be used. The call was paid for: cost_usd."""

    def __init__(self, message: str, cost_usd: float):
        super().__init__(message)
        self.cost_usd = cost_usd


def is_settled(r: Report) -> bool:
    """Nothing has to be asked about the saved PDF: it was not downloaded by the system (the client uploaded it), or
    this very file was already found to be the report."""
    return r.pdf_source != PDF_SOURCE_DOWNLOAD or (r.pdf_sha256 is not None and r.pdf_checked_sha256 == r.pdf_sha256)


def _field(text: str | None) -> str:
    return neutralize_tags(" ".join((text or "").split())[:FIELD_CHARS]) or NOT_KNOWN


def build_prompt(r: Report, version: str) -> str:
    page = r.extracted_text if r.extract_status == EXTRACT_OK and (r.extracted_text or "").strip() else r.snippet
    return load_prompt(
        f"{version}_input",
        title=_field(r.title), publisher=_field(r.publisher or r.source_domain),
        page=neutralize_tags((page or "").strip()[:PAGE_CHARS]) or NOT_KNOWN,
        file_name=_field(url_words(r.pdf_url or "").rsplit("/", 1)[-1]), link_text=_field(r.pdf_link_text),
        pdf_title=_field(r.pdf_title), pdf_pages=str(r.pdf_pages or NOT_KNOWN),
        pdf_text=neutralize_tags((r.report_text or "").strip()[:PDF_CHARS]) or NOT_KNOWN)


def ask(r: Report, settings: SummarizeSettings, *, engine, client=None,
        run_id: str | None = None) -> tuple[LLMResult, IdentityVerdict]:
    """Ask about the saved PDF of one report. Raises LLMError (MonthlyBudgetExceeded included) or UnusableAnswer."""
    version = settings.identity_prompt_version
    result = call_haiku(build_prompt(r, version), step=STEP_CALL, system=load_prompt(version), effort="low",
                        max_tokens=MAX_OUTPUT_TOKENS, json_schema=SCHEMA, cache_system=True, run_id=run_id,
                        keyword_id=r.keyword_id, client=client, engine=engine)
    if result.truncated:
        raise UnusableAnswer("AI 回答被截斷", result.cost_usd)
    try:
        return result, IdentityVerdict.model_validate(json.loads(result.text))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise UnusableAnswer(f"AI 回答的格式不對：{type(exc).__name__}", result.cost_usd) from exc
