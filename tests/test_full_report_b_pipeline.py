"""Full report, part B: the new pipeline step 完整報告, between the relevance filter and the summary (contract
section 5; the contract itself is at the top of tests/test_full_report_b.py).

The whole pipeline runs with fakes: a fake search client, a fake AI client, and a real PoliteFetcher on a fake web.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir import db, pipeline
from mir.pipeline import run_pipeline
from tests import test_pipeline as tp
from tests.full_report_b_support import (PDF_MARK, Web, add_report, fetcher, get, page, pdf, pdf_bytes,  # noqa: F401
                                         pdf_dir, sha256, stored_files)

STEPS = ["讀關鍵字", "搜尋", "擷取", "日期檢查", "篩選", "完整報告", "摘要", "品質檢查"]
SAMPLED_STEPS = ["讀關鍵字", "搜尋", "擷取", "日期檢查", "篩選", "完整報告", "品質檢查（摘要前）", "摘要（抽樣）", "品質檢查"]
KEYS = ("keywords", "search", "extract", "dates", "relevance", "fullreport", "summary", "quality")
SAMPLED_KEYS = ("keywords", "search", "extract", "dates", "relevance", "fullreport", "quality", "summary", "quality")
A, B, C = "https://news.example/a", "https://news.example/b", "https://news.example/c"
A_PDF, B_PDF = "https://news.example/files/a.pdf", "https://news.example/files/b.pdf"
TEXTS = {
    A: "Time-sensitive networking is moving from pilot lines into regular factory production this year. ",
    B: "Private wireless networks are being installed in ports, mines and chemical plants across Asia. ",
    C: "A switch vendor opened a new service centre for railway customers in northern Europe. ",
}
# the PDF of the fake web has this title on its first page: it is the report of A, and only of A
TITLES = {A: "OT security white paper", B: "Private wireless networks study", C: "Railway service centre opened"}


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'frb-pipeline.db').as_posix()}"))


def html(url: str, extra: str = "") -> str:
    """A page with its own article text (three different pages are not near duplicates of each other)."""
    body = TEXTS[url] * 6
    return f"<html><head><title>Page</title></head><body><article><h1>Report</h1><p>{body}</p>{extra}</article></body></html>"


def verdict(content_type: str = "full_report", relevance: str = "高") -> str:
    return json.dumps({"relevance": relevance, "reason": "測試", "topic_ids": ["MT-01"], "product_lines": ["SW"],
                       "report_type": "研究報告", "content_type": content_type}, ensure_ascii=False)


SAME = json.dumps({"verdict": "same", "reason": "封面就是這份報告"}, ensure_ascii=False)


def found(*urls: str) -> tp.FakeTavily:
    return tp.FakeTavily([{"results": [
        {"url": url, "title": TITLES[url], "content": f"snippet {url[-1]}",
         "published_date": "2026-03-04"} for url in urls]}])


def run(engine, tavily, llm_client, web: Web, **kw):
    return run_pipeline(["MT-01"], engine=engine, config=tp.CONFIG, search_settings=tp.SEARCH_SETTINGS,
                        search_client=tavily, llm_client=llm_client, fetcher=fetcher(web), today=tp.TODAY, **kw)


def by_url(engine) -> dict[str, db.Report]:
    with Session(engine, expire_on_commit=False) as session:
        return {r.url: r for r in session.scalars(select(db.Report))}


def log(engine, run_id: str) -> list:
    return list(reversed(db.recent_activity(500, run_id=run_id, engine=engine)))


def three_reports(data: bytes) -> tuple[Web, tp.FakeLLM]:
    """A: Full Report with a PDF that downloads. B: Full Report whose PDF link is gone. C: News."""
    web = Web({A: page(html(A, '<a href="/files/a.pdf">Full study (PDF)</a>')),
               B: page(html(B, '<a href="/files/b.pdf">Full study (PDF)</a>')),
               C: page(html(C)),
               A_PDF: pdf(data)})
    # the fourth cheap answer: the PDF that was downloaded for A is the report
    ai = tp.FakeLLM([verdict(), verdict(), verdict("news"), SAME], [tp.SUMMARY, tp.SUMMARY, tp.SUMMARY])
    return web, ai


# ======================================================================
# FP-27: the step, its place, its rows
# ======================================================================

def test_fp27_the_step_lists_have_the_new_step_after_the_relevance_filter():
    assert pipeline.STEP_KEYS == KEYS and pipeline.SAMPLED_STEP_KEYS == SAMPLED_KEYS
    assert list(pipeline.STEP_NAMES) == STEPS and list(pipeline.SAMPLED_STEP_NAMES) == SAMPLED_STEPS


def test_fp27_the_pipeline_downloads_the_pdf_before_the_summary_and_goes_on_after_a_failure(engine, pdf_dir):
    data = pdf_bytes("pipeline")
    web, ai = three_reports(data)
    s = run(engine, found(A, B, C), ai, web)

    assert [x.name for x in s.steps] == STEPS and [x.key for x in s.steps] == list(KEYS)
    assert all(x.error is None and not x.skipped for x in s.steps), [(x.name, x.error) for x in s.steps]
    steps = {x.name: x for x in s.steps}
    step = steps["完整報告"]
    assert (step.count, step.failed, step.cost_usd) == (2, 1, 0)             # two Full Reports, one could not be got
    assert "免費下載 1" in step.detail and "取得失敗 1" in step.detail
    assert step.params.get("free") == 1 and step.params.get("failed") == 1
    assert not any(step.params.get(name) for name in ("form_required", "paid", "unknown"))
    assert steps["摘要"].count == 3 and steps["摘要"].failed == 0             # the failed download stopped nothing
    assert s.cost_usd == pytest.approx(steps["篩選"].cost_usd + steps["摘要"].cost_usd)

    reports = by_url(engine)
    a, b, c = reports[A], reports[B], reports[C]
    assert a.report_access == "free" and a.pdf_sha256 == sha256(data) and a.pdf_url == A_PDF
    assert a.status == db.STATUS_SUMMARIZED and a.summary_basis == "report_pdf"
    assert b.report_access == "failed" and "HTTP 404" in b.report_error and b.pdf_sha256 is None
    assert b.status == db.STATUS_SUMMARIZED and b.summary_basis == db.BASIS_FULL_TEXT       # from its page
    assert c.report_access is None and c.status == db.STATUS_SUMMARIZED and c.summary_basis == db.BASIS_FULL_TEXT
    assert stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]
    assert web.methods() == {"GET"} and web.fetched() == [A, B, C, A_PDF, B_PDF]

    assert a.pdf_checked_sha256 == a.pdf_sha256
    assert steps["摘要"].params["pdf_same"] == 1 and "相符 1、不符 0" in steps["摘要"].detail
    prompts = [call["messages"][0]["content"] for call in ai.beta.messages.calls]
    assert len(prompts) == 3
    assert sum(PDF_MARK in text for text in prompts) == 1                    # one summary was written from the PDF
    assert not any(PDF_MARK in call["messages"][0]["content"] for call in ai.messages.calls[:3])   # not the filter
    assert PDF_MARK in ai.messages.calls[3]["messages"][0]["content"]        # only the question whether it is the report


def test_fp27_every_report_has_a_row_between_the_filter_and_the_summary(engine, pdf_dir):
    web, ai = three_reports(pdf_bytes("rows"))
    s = run(engine, found(A, B, C), ai, web)
    rows = log(engine, s.run_id)
    steps = [r.step for r in rows]
    assert steps.count("pipeline_step") == 8 and steps.count("pipeline_run") == 1
    assert steps.count("fullreport") == 2 and steps.count("fullreport_run") == 1
    per_report = [r for r in rows if r.step == "fullreport"]
    ids = {url: r.id for url, r in by_url(engine).items()}
    ok_row = next(r for r in per_report if f"report_id={ids[A]}" in r.reason)
    bad_row = next(r for r in per_report if f"report_id={ids[B]}" in r.reason)
    assert ok_row.status == "ok" and "access=free" in ok_row.reason
    assert bad_row.status == "error" and "HTTP 404" in bad_row.error and "access=failed" in bad_row.reason
    assert not [r for r in per_report if f"report_id={ids[C]}" in r.reason]  # News: no row, it is not handled
    position = {name: [i for i, step in enumerate(steps) if step == name] for name in set(steps)}
    assert max(position["filter_run"]) < min(position["fullreport"])
    assert max(position["fullreport"]) < position["fullreport_run"][0] < min(position["summarize_run"])
    codes = [r.reason_code for r in rows if r.step == "pipeline_step"]
    assert codes == [f"activity.pipeline_step.{key}" for key in KEYS]


def test_fp27_a_failed_download_is_counted_but_is_not_a_step_error(engine, pdf_dir):
    web = Web({B: page(html(B, '<a href="/files/b.pdf">Full study (PDF)</a>'))})
    ai = tp.FakeLLM([verdict()], [tp.SUMMARY])
    s = run(engine, found(B), ai, web)
    steps = {x.name: x for x in s.steps}
    assert steps["完整報告"].error is None and steps["完整報告"].failed == 1 and steps["完整報告"].count == 1
    assert not steps["摘要"].skipped and steps["摘要"].count == 1 and not steps["品質檢查"].skipped
    [step_row] = [r for r in log(engine, s.run_id)
                  if r.step == "pipeline_step" and r.reason_code == "activity.pipeline_step.fullreport"]
    assert step_row.error is None and step_row.status == "ok"
    assert (step_row.result_count, step_row.kept_count) == (1, 0) and not step_row.cost_usd


def test_fp27_the_step_is_skipped_when_the_search_found_nothing_new(engine, pdf_dir):
    web = Web({})
    ai = tp.FakeLLM([], [])
    s = run(engine, tp.FakeTavily([{"results": []}]), ai, web)
    assert [x.name for x in s.steps] == STEPS
    step = {x.name: x for x in s.steps}["完整報告"]
    assert step.skipped and step.detail == "沒有新報告" and step.skip_why == "no_new" and step.count == 0
    assert web.requests == [] and stored_files(pdf_dir) == []
    rows = log(engine, s.run_id)
    assert not [r for r in rows if r.step in ("fullreport", "fullreport_run")]
    skipped = [json.loads(r.reason_params) for r in rows if r.reason_code == "activity.pipeline_step_skipped"]
    assert {"step": "fullreport", "why": "no_new"} in skipped


def test_fp27_the_step_is_skipped_after_an_earlier_step_failed(engine, pdf_dir):
    class Broken:
        def search(self, **_):
            raise type("InvalidAPIKeyError", (Exception,), {})("bad key")
    s = run(engine, Broken(), tp.FakeLLM([], []), Web({}))
    steps = {x.name: x for x in s.steps}
    assert [x.name for x in s.steps] == STEPS and steps["搜尋"].error
    assert steps["完整報告"].skipped and steps["完整報告"].skip_why == "previous_failed"


def test_fp27_only_reports_of_this_run_are_handled_unless_all_pending_is_asked(engine, pdf_dir):
    """A Full Report left over from an earlier run, never tried."""
    left_over = add_report(engine, "https://old.example/wp", links=(), filtered_at=None)
    web = Web({C: page(html(C))})
    s = run(engine, found(C), tp.FakeLLM([verdict("news"), verdict()], [tp.SUMMARY, tp.SUMMARY]), web)
    assert {x.name: x for x in s.steps}["完整報告"].count == 0
    assert get(engine, left_over).report_access is None
    again = run(engine, tp.FakeTavily([{"results": []}]),
                tp.FakeLLM([verdict(), verdict()], [tp.SUMMARY, tp.SUMMARY]), Web({}), all_pending=True)
    step = {x.name: x for x in again.steps}["完整報告"]
    assert not step.skipped and step.count == 1 and "未確認 1" in step.detail and step.params.get("unknown") == 1
    assert get(engine, left_over).report_access == "unknown"


def test_fp27_the_sampled_run_has_the_step_too(engine, pdf_dir):
    data = pdf_bytes("sampled")
    web = Web({A: page(html(A, '<a href="/files/a.pdf">Full study (PDF)</a>')), A_PDF: pdf(data)})
    ai = tp.FakeLLM([verdict(), SAME], [tp.SUMMARY])
    s = run(engine, found(A), ai, web, summarize_min_relevance="高", summarize_max_per_topic=1,
            summarize_budget=0.5, max_cost=1.0, max_searches=5)
    assert [x.name for x in s.steps] == SAMPLED_STEPS and [x.key for x in s.steps] == list(SAMPLED_KEYS)
    assert all(x.error is None for x in s.steps), [(x.name, x.error) for x in s.steps]
    a = by_url(engine)[A]
    assert a.report_access == "free" and a.summary_basis == "report_pdf" and a.status == db.STATUS_SUMMARIZED
    codes = [r.reason_code for r in log(engine, s.run_id) if r.step == "pipeline_step"]
    assert codes == [f"activity.pipeline_step.{key}" for key in SAMPLED_KEYS]


def test_fp27_the_run_total_counts_the_failed_download(engine, pdf_dir):
    web = Web({B: page(html(B, '<a href="/files/b.pdf">Full study (PDF)</a>'))})
    s = run(engine, found(B), tp.FakeLLM([verdict()], [tp.SUMMARY]), web)
    [run_row] = [r for r in log(engine, s.run_id) if r.step == "pipeline_run"]
    assert s.failed == 1 and "完整報告: 1, failed 1" in run_row.reason
    assert json.loads(run_row.reason_params)["steps"] == 8


# ======================================================================
# FP-30: what the dashboard needs to name the step in both languages
# ======================================================================

def test_fp30_the_step_row_carries_a_code_and_numbers_the_dashboard_can_translate(engine, pdf_dir):
    web, ai = three_reports(pdf_bytes("codes"))
    s = run(engine, found(A, B, C), ai, web)
    [row] = [r for r in log(engine, s.run_id) if r.reason_code == "activity.pipeline_step.fullreport"]
    params = json.loads(row.reason_params)
    assert params.get("free") == 1 and params.get("failed") == 1
    assert all(isinstance(value, (int, float)) for value in params.values())  # numbers only: no URL, no file name
    assert row.reason.startswith("完整報告 | ")                                # the Chinese text is still written
    low = (row.reason_params or "").lower()
    assert "http" not in low and ".pdf" not in low
