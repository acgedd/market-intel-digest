"""Full report, part B: the summary is written from the PDF text (contract section 6; the contract itself is at the
top of tests/test_full_report_b.py).

Fake Sonnet client and temporary SQLite only. No PDF file is needed here: the summary step reads reports.report_text.
"""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import date, datetime

import pytest
from sqlalchemy.orm import Session

from mir import db, llm
from mir.summarize import SNIPPET_LABEL, reset_summary, summarize_reports
from tests import test_summarize as ts
from tests import test_summarize_en as en

RUN = "s1"
WEB_MARK, PDF_MARK, TAIL_MARK = "ZQXWEBONLYMARK", "ZQXPDFONLYMARK", "ZQXPDFTAILMARK"
# the page that announces the report: no figure of the report itself, one figure of its own (33%)
WEB_TEXT = ("This page introduces our new white paper on industrial Ethernet switches. Sign up to read it. "
            f"Readers of the first edition rated it 33% more useful. {WEB_MARK} ") * 3
FILLER = "Managed switches, routers and gateways are discussed chapter by chapter without further figures. "
# the report: the figures the fake AI answer cites (ts.SOURCE), then a long body, then the last sentence
PDF_TEXT = f"{ts.SOURCE} {PDF_MARK} " + FILLER * 50 + f"The appendix lists 48 vendors. {TAIL_MARK}"
SHA = "ab" * 32
LABEL_FULL = "完整報告 PDF 全文"
COST_NOTE = re.compile(r"^預估費用 US\$\d+(\.\d+)? 超過單份上限 US\$\d+(\.\d+)?，沒有讀全文$")


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'frb-summary.db').as_posix()}"))


def add(engine, *, report_text: str | None = PDF_TEXT, web: str | None = WEB_TEXT, extract_status: str = "ok",
        title: str = "Switch market", **fields) -> int:
    """A relevant Full Report after the full-report step: with a saved PDF unless report_text is None."""
    base = dict(url=f"https://a.com/{title.replace(' ', '-')}", title=title, source_domain="a.com", keyword_id="MT-01",
                topic_ids="MT-01", published_at=date(2026, 6, 1), extract_status=extract_status, extracted_text=web,
                snippet="Snippet: CAGR 7.2% to 2030.", relevance_level="高", status="new", content_type="full_report")
    if report_text is not None:
        base.update(report_access="free", access_evidence="下載成功：https://a.com/r.pdf", pdf_url="https://a.com/r.pdf",
                    pdf_sha256=SHA, pdf_bytes=4321, pdf_pages=12, pdf_source="download",
                    pdf_fetched_at=datetime(2026, 12, 14, 3, 0), report_text=report_text,
                    pdf_checked_sha256=SHA)        # found to be the report (test_full_report_b_identity.py)
    base.update(fields)
    with Session(engine) as session, session.begin():
        r = db.Report(**base)
        session.add(r)
        session.flush()
        return r.id


def get(engine, rid: int) -> db.Report:
    with Session(engine, expire_on_commit=False) as session:
        return session.get(db.Report, rid)


def run(engine, client, settings=ts.SETTINGS, **kw):
    return summarize_reports(ts.CONFIG, settings, engine=engine, client=client, run_id=RUN, **kw)


def prompt(client, call: int = 0) -> str:
    return client.calls[call]["messages"][0]["content"]


def activity(engine) -> list:
    return list(reversed(db.recent_activity(200, run_id=RUN, engine=engine)))


# ======================================================================
# FP-17: the AI reads the PDF text; the numbers are checked against it
# ======================================================================

def test_fp17_the_summary_is_written_from_the_pdf_text_and_marked_report_pdf(engine):
    rid = add(engine)
    client = ts.FakeClient(ts.output())
    s = run(engine, client)
    r = get(engine, rid)
    sent = prompt(client)
    assert PDF_MARK in sent and TAIL_MARK in sent and WEB_MARK not in sent     # the whole PDF, none of the web page
    assert LABEL_FULL in sent and "全文前" not in sent
    assert r.status == "summarized" and r.summary_basis == db.BASIS_REPORT_PDF == "report_pdf"
    assert r.summary_check == "ok" and r.summary_check_note is None            # 5.8, 7.2, 2030 are only in the PDF
    assert r.report_text_used_chars == len(PDF_TEXT)
    assert not r.summary.startswith(SNIPPET_LABEL)
    assert s.counts["ok"] == 1 and len(client.calls) == 1
    assert r.report_text == PDF_TEXT and r.extracted_text == WEB_TEXT          # neither stored text is touched


def test_fp17_the_pdf_text_is_not_cut_at_the_web_page_limit(engine):
    """max_input_chars (2,000 in these settings) is for web pages; the PDF has its own limit."""
    assert len(PDF_TEXT) > ts.SETTINGS.max_input_chars * 2
    add(engine)
    client = ts.FakeClient(ts.output())
    run(engine, client)
    assert PDF_TEXT in prompt(client)


def test_fp17_a_number_that_is_only_on_the_web_page_is_flagged(engine):
    rid = add(engine)
    web_only = ts.output(summary="讀者認為這份報告的實用度提高 33%，市場持續成長。" * 3)
    client = ts.FakeClient(web_only, web_only)                     # the rewrite repeats it
    run(engine, client)
    r = get(engine, rid)
    assert r.summary_basis == "report_pdf" and r.summary_check == "needs_review"
    assert "「33」" in r.summary_check_note and len(client.calls) == 2
    assert all(WEB_MARK not in prompt(client, i) for i in range(2))


def test_fp17_a_number_from_the_last_page_of_the_pdf_passes(engine):
    rid = add(engine)
    client = ts.FakeClient(ts.output(points=("市場 2030 年達 5.8 billion 美元", "CAGR 7.2%", "附錄列出 48 家廠商")))
    run(engine, client)
    r = get(engine, rid)
    assert r.summary_check == "ok" and len(client.calls) == 1


def test_fp17_the_title_still_counts_as_source(engine):
    rid = add(engine, title="Switch market 2031 outlook")
    client = ts.FakeClient(ts.output(points=("市場 2030 年達 5.8 billion 美元", "CAGR 7.2%", "展望到 2031 年")))
    run(engine, client)
    assert get(engine, rid).summary_check == "ok"


def test_fp17_a_pdf_is_used_even_when_the_page_itself_could_not_be_read(engine):
    rid = add(engine, web=None, extract_status="blocked")
    client = ts.FakeClient(ts.output())
    run(engine, client)
    r = get(engine, rid)
    assert r.summary_basis == "report_pdf" and PDF_MARK in prompt(client) and "只有摘要" not in prompt(client)
    assert not r.summary.startswith(SNIPPET_LABEL) and r.summary_check == "ok"


# ======================================================================
# FP-18: without a PDF nothing changes
# ======================================================================

def test_fp18_a_full_report_without_a_pdf_is_summarized_from_the_page_as_before(engine):
    rid = add(engine, report_text=None, web=ts.SOURCE)
    client = ts.FakeClient(ts.output())
    run(engine, client)
    r = get(engine, rid)
    assert r.summary_basis == db.BASIS_FULL_TEXT and r.report_text_used_chars is None and r.summary_check == "ok"
    assert LABEL_FULL not in prompt(client) and ts.SOURCE in prompt(client)


@pytest.mark.parametrize("empty", ["", "   ", "\n\n\t"])
def test_fp18_an_empty_pdf_text_does_not_count(engine, empty):
    rid = add(engine, report_text=empty, web=ts.SOURCE)
    client = ts.FakeClient(ts.output())
    run(engine, client)
    r = get(engine, rid)
    assert r.summary_basis == db.BASIS_FULL_TEXT and r.report_text_used_chars is None
    assert LABEL_FULL not in prompt(client)


def test_fp18_a_snippet_only_report_is_as_before(engine):
    rid = add(engine, report_text=None, web=None, extract_status="restricted")
    out = ts.output(summary="市場到 2030 年，年複合成長率 7.2%。" * 3, points=("7.2%", "2030", "成長"),
                    numbers=(("7.2", "Snippet: CAGR 7.2% to 2030."),))
    run(engine, ts.FakeClient(out))
    r = get(engine, rid)
    assert r.summary_basis == db.BASIS_SNIPPET_ONLY and r.summary.startswith(SNIPPET_LABEL)
    assert r.report_text_used_chars is None


# ======================================================================
# FP-20: longer than the limit
# ======================================================================

def test_fp20_only_the_first_characters_up_to_the_limit_are_sent(engine):
    settings = dataclasses.replace(ts.SETTINGS, max_report_chars=1000)
    rid = add(engine)
    client = ts.FakeClient(ts.output())
    run(engine, client, settings)
    r = get(engine, rid)
    sent = prompt(client)
    assert f"完整報告 PDF 全文前 1000 字（全文共 {len(PDF_TEXT)} 字）" in sent
    assert PDF_MARK in sent and TAIL_MARK not in sent and WEB_MARK not in sent
    assert PDF_TEXT[:1000] in sent and PDF_TEXT[:1001] not in sent
    assert r.summary_basis == "report_pdf" and r.report_text_used_chars == 1000
    assert r.report_text == PDF_TEXT                              # the database keeps the whole text
    assert r.summary_check == "ok"


def test_fp20_a_number_after_the_cut_is_not_in_what_the_ai_read(engine):
    settings = dataclasses.replace(ts.SETTINGS, max_report_chars=1000)
    rid = add(engine)
    beyond = ts.output(points=("市場 2030 年達 5.8 billion 美元", "CAGR 7.2%", "附錄列出 48 家廠商"))
    client = ts.FakeClient(beyond, beyond)
    run(engine, client, settings)
    r = get(engine, rid)
    assert r.summary_check == "needs_review" and "「48」" in r.summary_check_note


def test_fp20_a_text_exactly_at_the_limit_is_not_called_cut(engine):
    settings = dataclasses.replace(ts.SETTINGS, max_report_chars=len(PDF_TEXT))
    rid = add(engine)
    client = ts.FakeClient(ts.output())
    run(engine, client, settings)
    assert "全文前" not in prompt(client) and TAIL_MARK in prompt(client)
    assert get(engine, rid).report_text_used_chars == len(PDF_TEXT)


def test_fp20_the_default_limit_is_300000_characters(engine):
    text = ts.SOURCE + " " + "字" * 300_100 + TAIL_MARK
    rid = add(engine, report_text=text)
    roomy = dataclasses.replace(ts.SETTINGS, max_cost_usd_per_report=5.0)
    client = ts.FakeClient(ts.output())
    run(engine, client, roomy)
    assert f"完整報告 PDF 全文前 300000 字（全文共 {len(text)} 字）" in prompt(client)
    assert TAIL_MARK not in prompt(client) and get(engine, rid).report_text_used_chars == 300_000


# ======================================================================
# FP-21: one report would cost too much
# ======================================================================

def test_fp21_the_estimate_is_characters_over_characters_per_token_at_the_sonnet_input_price():
    from mir.summarize import estimate_input_cost_usd

    per_token = llm.PRICES[llm.SONNET][0] / 1_000_000
    assert estimate_input_cost_usd(250_000, ts.SETTINGS) == pytest.approx(250_000 / 2.5 * per_token)
    assert estimate_input_cost_usd(0, ts.SETTINGS) == 0
    wide = dataclasses.replace(ts.SETTINGS, chars_per_token=5.0)
    assert estimate_input_cost_usd(250_000, wide) == pytest.approx(250_000 / 5 * per_token)
    # with the defaults, the longest text that is ever sent stays under the cap of one report
    assert estimate_input_cost_usd(ts.SETTINGS.max_report_chars, ts.SETTINGS) < ts.SETTINGS.max_cost_usd_per_report


def over_cap_settings():
    """The default cap of US$0.5 for one report, and an estimate of about US$10 for PDF_TEXT (a made-up
    characters-per-token value makes the short test text as expensive as a very long report)."""
    return dataclasses.replace(ts.SETTINGS, chars_per_token=0.001)


def test_fp21_the_test_settings_really_put_the_pdf_over_the_cap():
    from mir.summarize import estimate_input_cost_usd

    settings = over_cap_settings()
    assert settings.max_cost_usd_per_report == 0.5
    assert estimate_input_cost_usd(len(PDF_TEXT), settings) > 5


def test_fp21_over_the_cap_the_pdf_is_not_sent_and_the_page_is_summarized_instead(engine):
    rid = add(engine, web=ts.SOURCE + " " + WEB_MARK)
    client = ts.FakeClient(ts.output())
    s = run(engine, client, over_cap_settings())
    r = get(engine, rid)
    sent = prompt(client)
    assert PDF_MARK not in sent and TAIL_MARK not in sent and LABEL_FULL not in sent and WEB_MARK in sent
    assert r.status == "summarized" and r.summary_basis == db.BASIS_FULL_TEXT and r.summary_check == "ok"
    assert r.report_text_used_chars is None
    assert COST_NOTE.match(r.report_error), r.report_error
    assert s.counts["ok"] == 1 and s.counts["error"] == 0 and len(client.calls) == 1
    # the PDF is kept and can still be opened
    assert (r.report_access, r.pdf_sha256, r.pdf_pages, r.report_text) == ("free", SHA, 12, PDF_TEXT)
    noted = [a for a in activity(engine) if "沒有讀全文" in f"{a.reason or ''} {a.error or ''}"]
    assert len(noted) >= 1                                          # shown on the dashboard, not silent


def test_fp21_the_reason_names_both_amounts(engine):
    from mir.summarize import estimate_input_cost_usd

    rid = add(engine, web=ts.SOURCE)
    settings = over_cap_settings()
    run(engine, ts.FakeClient(ts.output()), settings)
    note = get(engine, rid).report_error
    estimate, cap = (float(x) for x in re.findall(r"US\$(\d+(?:\.\d+)?)", note))
    assert estimate > cap > 0
    assert estimate == pytest.approx(estimate_input_cost_usd(len(PDF_TEXT), settings), rel=0.2)
    assert cap == pytest.approx(settings.max_cost_usd_per_report, rel=0.2)


def test_fp21_without_a_readable_page_it_falls_back_to_the_search_snippet(engine):
    rid = add(engine, web=None, extract_status="restricted")
    out = ts.output(summary="市場到 2030 年，年複合成長率 7.2%。" * 3, points=("7.2%", "2030", "成長"),
                    numbers=(("7.2", "Snippet: CAGR 7.2% to 2030."),))
    client = ts.FakeClient(out)
    run(engine, client, over_cap_settings())
    r = get(engine, rid)
    assert r.summary_basis == db.BASIS_SNIPPET_ONLY and PDF_MARK not in prompt(client)
    assert COST_NOTE.match(r.report_error) and r.pdf_sha256 == SHA


def test_fp21_the_estimate_is_for_what_would_be_sent_so_a_cut_text_can_fit(engine):
    from mir.summarize import estimate_input_cost_usd

    cut = dataclasses.replace(over_cap_settings(), max_report_chars=1000)
    cap = (estimate_input_cost_usd(1000, cut) + estimate_input_cost_usd(len(PDF_TEXT), cut)) / 2
    rid = add(engine)
    client = ts.FakeClient(ts.output())
    run(engine, client, dataclasses.replace(cut, max_cost_usd_per_report=cap))
    r = get(engine, rid)
    assert r.summary_basis == "report_pdf" and r.report_text_used_chars == 1000 and r.report_error is None
    assert PDF_MARK in prompt(client)


def test_fp21_under_the_cap_nothing_is_noted(engine):
    rid = add(engine)
    run(engine, ts.FakeClient(ts.output()))
    r = get(engine, rid)
    assert r.summary_basis == "report_pdf" and r.report_error is None
    assert not [a for a in activity(engine) if "沒有讀全文" in f"{a.reason or ''} {a.error or ''}"]


def test_fp21_the_cap_is_per_report_not_per_run(engine):
    """A long report is skipped; a short one in the same run is still read in full."""
    short_text = f"{ts.SOURCE} {PDF_MARK} short edition."
    long_id = add(engine, title="Long report", web=ts.SOURCE)
    short_id = add(engine, title="Short report", report_text=short_text)
    client = ts.FakeClient(ts.output(), ts.output())
    run(engine, client, over_cap_settings())
    assert get(engine, long_id).summary_basis == db.BASIS_FULL_TEXT and get(engine, long_id).report_error
    assert get(engine, short_id).summary_basis == "report_pdf" and get(engine, short_id).report_error is None


# ======================================================================
# FP-22: the monthly AI cap
# ======================================================================

def stop_all_ai(engine) -> None:
    """Monthly cap 0 = no AI call at all (s23)."""
    with Session(engine) as session, session.begin():
        session.add(db.AppSetting(key=db.RUN_SETTINGS_KEY, value={"monthly_ai_budget_usd": 0},
                                  updated_at=datetime(2026, 12, 1)))


def test_fp22_at_the_monthly_cap_the_ai_is_not_called_and_the_report_waits(engine):
    rid = add(engine)
    stop_all_ai(engine)
    client = ts.FakeClient(ts.output())
    s = run(engine, client)
    r = get(engine, rid)
    assert client.calls == [] and s.monthly_budget_stop and s.stopped_for_budget and s.rows == []
    assert r.status == "new" and r.summary is None and r.summary_error is None
    assert r.summary_basis is None and r.report_text_used_chars is None        # nothing says 全文
    assert r.report_error is None and r.pdf_sha256 == SHA and r.report_text == PDF_TEXT
    stops = [a for a in activity(engine) if a.reason_code == "activity.summarize_monthly_stop"]
    assert len(stops) == 1 and stops[0].status == "error"


def test_fp22_the_report_is_picked_up_once_the_cap_allows_it(engine):
    rid = add(engine)
    stop_all_ai(engine)
    run(engine, ts.FakeClient(ts.output()))
    with Session(engine) as session, session.begin():
        session.get(db.AppSetting, db.RUN_SETTINGS_KEY).value = {"monthly_ai_budget_usd": 50}
    client = ts.FakeClient(ts.output())
    run(engine, client)
    r = get(engine, rid)
    assert len(client.calls) == 1 and r.summary_basis == "report_pdf" and r.report_text_used_chars == len(PDF_TEXT)


# ======================================================================
# a PDF that arrives after the summary: --redo
# ======================================================================

def test_fp18_a_summary_written_before_the_pdf_arrived_stays_until_it_is_written_again(engine):
    rid = add(engine, report_text=None, web=ts.SOURCE)
    run(engine, ts.FakeClient(ts.output()))
    assert get(engine, rid).summary_basis == db.BASIS_FULL_TEXT
    with Session(engine) as session, session.begin():              # the full-report step ran later
        r = session.get(db.Report, rid)
        r.report_text, r.pdf_sha256, r.report_access = PDF_TEXT, SHA, "free"
    untouched = ts.FakeClient(ts.output())
    assert run(engine, untouched, ids=[rid]).rows == [] and untouched.calls == []
    r = get(engine, rid)
    assert r.summary_basis == db.BASIS_FULL_TEXT and r.report_text_used_chars is None      # still 僅網頁介紹
    run(engine, untouched)                                         # a run over everything that waits
    assert get(engine, rid).summary_basis == "report_pdf" and PDF_MARK in prompt(untouched)


def test_fp17_redo_after_the_pdf_arrived_writes_the_summary_from_the_pdf(engine):
    rid = add(engine, report_text=None, web=ts.SOURCE)
    run(engine, ts.FakeClient(ts.output()))
    with Session(engine) as session, session.begin():
        r = session.get(db.Report, rid)
        r.report_text, r.pdf_sha256, r.pdf_pages, r.report_access = PDF_TEXT, SHA, 12, "free"
    assert reset_summary([rid], engine=engine) == 1
    r = get(engine, rid)
    assert r.status == "new" and r.summary is None and r.summary_basis is None
    assert (r.report_text, r.pdf_sha256, r.pdf_pages, r.report_access) == (PDF_TEXT, SHA, 12, "free")
    client = ts.FakeClient(ts.output())
    run(engine, client, ids=[rid])
    r = get(engine, rid)
    assert r.summary_basis == "report_pdf" and r.report_text_used_chars == len(PDF_TEXT) and PDF_MARK in prompt(client)


def test_reset_summary_clears_how_much_of_the_pdf_was_used_and_keeps_the_pdf(engine):
    rid = add(engine)
    run(engine, ts.FakeClient(ts.output()))
    assert get(engine, rid).report_text_used_chars == len(PDF_TEXT)
    reset_summary([rid], engine=engine)
    r = get(engine, rid)
    assert r.report_text_used_chars is None and r.summary_basis is None
    assert (r.report_text, r.pdf_sha256, r.pdf_url, r.report_access) == (PDF_TEXT, SHA, "https://a.com/r.pdf", "free")
    assert r.access_evidence == "下載成功：https://a.com/r.pdf"


# ======================================================================
# English version: same source as the Chinese summary
# ======================================================================

def english_report(engine, *, basis: str, web: str, report_text: str | None) -> int:
    rid = en.add(engine, basis=basis, text=web)
    with Session(engine) as session, session.begin():
        r = session.get(db.Report, rid)
        r.content_type, r.report_text = "full_report", report_text
        if report_text and basis == "report_pdf":
            r.pdf_sha256, r.report_text_used_chars = SHA, len(report_text)
    return rid


def test_fp17_the_english_version_of_a_pdf_summary_is_written_from_the_pdf(engine):
    pdf_text = f"{en.SOURCE} {PDF_MARK}"
    rid = english_report(engine, basis="report_pdf", web=f"A page that only announces the report. {WEB_MARK}",
                         report_text=pdf_text)
    client = en.FakeClient(en.answer())
    result = en.run(engine, rid, client)
    sent = client.calls[0]["messages"][0]["content"]
    assert PDF_MARK in sent and WEB_MARK not in sent
    assert result.generated and result.check == "ok" and result.problems == []     # 4.2, 7.2, 41 are only in the PDF
    assert en.report(engine, rid).summary_en_check == "ok"


def test_fp17_the_english_version_reads_only_as_much_of_the_pdf_as_the_summary_did(engine):
    pdf_text = f"{en.SOURCE} {PDF_MARK} " + FILLER * 20 + TAIL_MARK
    rid = english_report(engine, basis="report_pdf", web="A page that only announces the report.", report_text=pdf_text)
    used = len(en.SOURCE) + len(PDF_MARK) + 20
    with Session(engine) as session, session.begin():
        session.get(db.Report, rid).report_text_used_chars = used
    client = en.FakeClient(en.answer())
    en.run(engine, rid, client)
    sent = client.calls[0]["messages"][0]["content"]
    assert PDF_MARK in sent and TAIL_MARK not in sent


def test_fp18_the_english_version_of_a_web_summary_still_reads_the_page(engine):
    """The PDF arrived after the Chinese summary was written from the page: both languages keep the same source."""
    rid = english_report(engine, basis="full_text", web=f"{en.SOURCE} {WEB_MARK}",
                         report_text=f"A different text with 99% other figures. {PDF_MARK}")
    client = en.FakeClient(en.answer())
    result = en.run(engine, rid, client)
    sent = client.calls[0]["messages"][0]["content"]
    assert WEB_MARK in sent and PDF_MARK not in sent and result.check == "ok"


def test_the_summary_json_of_a_pdf_report_is_stored_like_any_other(engine):
    rid = add(engine)
    run(engine, ts.FakeClient(ts.output()))
    r = get(engine, rid)
    assert len(json.loads(r.key_points)) == 3 and json.loads(r.cited_numbers)[0]["number"] == "5.8"
    assert (r.library, r.category) == ("Public source", "Market Trend")
