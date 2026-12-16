"""Full report, part B: hardening against pages and PDFs made to hurt (the contract is at the top of
tests/test_full_report_b.py; these tests add nothing to it for a normal page or PDF).

1. find_report_links / detect_form do a bounded amount of work on any HTML: the caps hold inside the loops, only
   the first part of a very large page is read.
2. The cost cap of one report (FP-21) decides with an estimate that looks at the text: a character that is not
   ASCII counts as 1.5 tokens, so a long Chinese PDF cannot slip under the cap. The English version has the same
   guard.
3. The text of a PDF is cleaned before it is stored, and a result that cannot be stored is one failed report:
   the run goes on (FP-27).
"""

from __future__ import annotations

import dataclasses
import time
from contextlib import contextmanager

import pytest
from sqlalchemy.orm import Session

from mir import db, extract, fullreport, llm, summarize, summarize_en
from mir.db import EXTRACT_OK
from tests import test_summarize as ts
from tests import test_summarize_en as en
from tests.full_report_b_support import (PDF_URL, RUN_ID, Web, add_report, fr_settings, frs, get, link,  # noqa: F401
                                         make_engine, pdf, pdf_bytes, pdf_dir, rows, run, sha256, stored_files)
from tests.test_full_report_b_summary import COST_NOTE, PDF_MARK, SHA, WEB_MARK
from tests.test_full_report_b_summary import add as add_summary_report
from tests.test_full_report_b_summary import run as run_summary

BASE = "https://vendor.example/news/report"
SITE = "https://vendor.example"


@pytest.fixture
def engine(tmp_path):
    return make_engine(tmp_path)


# ======================================================================
# 1. bounded work on someone else's HTML
# ======================================================================

def html(body: str) -> bytes:
    return f"<html><body>{body}</body></html>".encode()


def test_fp02_links_after_the_fifth_pdf_link_are_not_even_looked_at(frs, monkeypatch):
    looked_at = []
    real = extract._link_target
    monkeypatch.setattr(extract, "_link_target", lambda href, base: looked_at.append(href) or real(href, base))
    body = html("".join(f'<a href="/files/r{i}.pdf">Report {i}</a>' for i in range(4000)))
    found = extract.find_report_links(body, BASE, frs)
    assert [x["url"] for x in found] == [f"{SITE}/files/r{i}.pdf" for i in range(5)]
    assert len(looked_at) == 5


def test_fp02_only_so_many_links_of_one_page_are_looked_at(frs, monkeypatch):
    monkeypatch.setattr(extract, "MAX_SCAN_ELEMENTS", 50)
    plain = "".join(f'<a href="/about/{i}">About {i}</a>' for i in range(60))
    body = html(plain + '<a href="/files/late.pdf">Download</a>')
    assert extract.find_report_links(body, BASE, frs) == []                 # the 61st link is past the bound
    monkeypatch.setattr(extract, "MAX_SCAN_ELEMENTS", 100)
    assert [x["url"] for x in extract.find_report_links(body, BASE, frs)] == [f"{SITE}/files/late.pdf"]


def test_fp02_a_page_link_past_the_cap_does_not_have_its_text_read(frs, monkeypatch):
    read = []
    real = extract._TextBudget.text_of
    monkeypatch.setattr(extract._TextBudget, "text_of", lambda self, el: read.append(1) or real(self, el))
    body = html("".join(f'<a href="/get/{i}">Download the white paper {i}</a>' for i in range(300))
                + '<a href="/files/last.pdf">PDF</a>')
    found = extract.find_report_links(body, BASE, frs)
    assert [x["kind"] for x in found] == ["pdf", "page", "page", "page", "page"]     # same answer as before
    assert found[0]["url"] == f"{SITE}/files/last.pdf" and found[1]["url"] == f"{SITE}/get/0"
    assert len(read) == 6                                                             # 5 pages and the PDF


def test_fp02_the_text_read_from_nested_links_is_bounded(frs, monkeypatch):
    """Nested elements repeat their text in every ancestor: the scan stops when its text budget is used up."""
    monkeypatch.setattr(extract, "MAX_SCAN_TEXT_CHARS", 5000)
    nested = "".join(f'<div><a href="/p/{i}">{"x" * 500} ' for i in range(100)) + "</a></div>" * 100
    body = html(nested + '<a href="/files/late.pdf">Download</a>')
    budget_calls = []
    real = extract._TextBudget.text_of
    monkeypatch.setattr(extract._TextBudget, "text_of", lambda self, el: budget_calls.append(1) or real(self, el))
    extract.find_report_links(body, BASE, frs)
    assert len(budget_calls) <= 5


def test_fp02_only_the_first_part_of_a_very_large_page_is_read(frs, monkeypatch):
    monkeypatch.setattr(extract, "MAX_SCAN_HTML_BYTES", 2000)
    early, late = '<a href="/files/early.pdf">Download</a>', '<a href="/files/late.pdf">Download</a>'
    body = html(early + "<p>" + "filler " * 1000 + "</p>" + late)
    assert [x["url"] for x in extract.find_report_links(body, BASE, frs)] == [f"{SITE}/files/early.pdf"]
    form_late = html("<p>" + "filler " * 1000 + '</p><form><input type="email" name="email"></form>')
    assert extract.detect_form(form_late, frs) is None
    assert extract.MAX_SCAN_HTML_BYTES == 2000


def test_fp02_the_real_bound_on_the_page_size_is_far_below_the_download_limit():
    assert extract.MAX_SCAN_HTML_BYTES <= 2 * 1024 * 1024


def test_fp02_a_cut_in_the_middle_of_a_character_keeps_the_page_readable(frs, monkeypatch):
    start = '<html><body><a href="/files/a.pdf">下載白皮書</a><p>'.encode()
    monkeypatch.setattr(extract, "MAX_SCAN_HTML_BYTES", len(start) + 100)
    for shift in range(4):                              # the cut falls on each byte of a 3-byte character
        body = start + b"x" * shift + "報告".encode() * 400
        part = extract._scan_part(body)
        part.decode("utf-8")                            # must not raise
        assert len(body[:extract.MAX_SCAN_HTML_BYTES]) - len(part) <= 3
        assert extract.find_report_links(body, BASE, frs)[0]["text"] == "下載白皮書"


def test_fp04_form_fields_and_buttons_stop_at_their_caps(frs, monkeypatch):
    named = []
    real = extract._field_name
    monkeypatch.setattr(extract, "_field_name", lambda el: named.append(1) or real(el))
    inputs = "".join(f'<input type="text" name="field{i}">' for i in range(3000))
    buttons = "".join(f"<button>Download now {i}</button>" for i in range(3000))
    body = html(f'<form><input type="email" name="email">{inputs}</form>{buttons}')
    found = extract.detect_form(body, frs)
    assert found["signals"] == ["form"]
    assert found["fields"] == ["email"] + [f"field{i}" for i in range(19)]
    assert found["cta"] == [f"Download now {i}" for i in range(5)]
    assert len(named) == 20


def test_fp04_many_forms_with_the_same_fields_are_not_compared_over_and_over(frs):
    """10,000 forms and 10,000 buttons: checked against sets, and stopped at the bound on elements."""
    forms = '<form><input type="email" name="email"><input name="company"></form>' * 10000
    buttons = "".join(f"<button>Download {i % 3}</button>" for i in range(10000))
    started = time.perf_counter()
    found = extract.detect_form(html(forms + buttons), frs)
    assert time.perf_counter() - started < 20           # generous: it takes a fraction of a second
    assert found["fields"] == ["email", "company"] and found["signals"] == ["form"]
    assert set(found["cta"]) <= {"Download 0", "Download 1", "Download 2"}


def test_fp04_a_normal_page_gives_what_it_gave_before(frs):
    body = html('<script src="//js.hsforms.net/forms/v2.js"></script>'
                '<form><input type="hidden" name="t"><input type="email" id="email"><input name="company">'
                '<select name="country"></select><input type="submit" value="Send"></form>'
                '<form role="search"><input type="email" name="q"></form>'
                '<a href="#">Get your copy</a><button> Download   the\nwhite paper </button>'
                '<a href="/files/r.pdf">Download</a>')
    assert extract.detect_form(body, frs) == {"signals": ["HubSpot", "form"], "fields": ["email", "company", "country"],
                                              "cta": ["Get your copy", "Download the white paper"]}
    assert extract.find_report_links(body, BASE, frs) == [
        {"url": f"{SITE}/files/r.pdf", "text": "Download", "kind": "pdf"}]


# ======================================================================
# 2. FP-21: the cap decides with an estimate that looks at the text
# ======================================================================

PER_TOKEN = llm.PRICES[llm.SONNET][0] / 1_000_000


def test_fp21_the_estimate_counts_a_character_that_is_not_ascii_as_one_and_a_half_tokens():
    s = ts.SETTINGS
    english, chinese = "a" * 10_000, "報" * 10_000
    assert summarize.estimate_text_cost_usd(english, s) == pytest.approx(summarize.estimate_input_cost_usd(10_000, s))
    assert summarize.estimate_text_cost_usd(chinese, s) == pytest.approx(10_000 * 1.5 * PER_TOKEN)
    mixed = english + chinese
    assert summarize.estimate_text_cost_usd(mixed, s) == pytest.approx((10_000 / 2.5 + 15_000) * PER_TOKEN)
    assert summarize.estimate_text_cost_usd("", s) == 0


def test_fp21_the_text_aware_estimate_is_never_below_the_plain_formula():
    for chars_per_token in (0.001, 0.5, 2.5, 10.0):
        s = dataclasses.replace(ts.SETTINGS, chars_per_token=chars_per_token)
        for text in ("plain english text " * 50, "中文報告內容" * 50, "half 一半 " * 50, "\udcff\x00é" * 10):
            assert (summarize.estimate_text_cost_usd(text, s)
                    >= summarize.estimate_input_cost_usd(len(text), s) * (1 - 1e-9))


def test_fp21_a_long_chinese_pdf_is_stopped_by_the_cap_though_the_plain_formula_lets_it_pass(engine):
    """With the defaults the plain formula puts 300,000 characters at US$0.36, under the cap of US$0.5; as
    Chinese text they are about 450,000 tokens (US$1.35). The cap decides with the second amount."""
    settings = ts.SETTINGS
    chinese = "工業乙太網路交換器市場持續成長。" * 20_000                      # 320,000 characters, cut to 300,000
    assert summarize.estimate_input_cost_usd(settings.max_report_chars, settings) < settings.max_cost_usd_per_report
    rid = add_summary_report(engine, report_text=chinese, web=ts.SOURCE + " " + WEB_MARK)
    client = ts.FakeClient(ts.output())
    s = run_summary(engine, client)
    r = get(engine, rid)
    sent = client.calls[0]["messages"][0]["content"]
    assert "工業乙太網路交換器" not in sent and WEB_MARK in sent
    assert r.summary_basis == db.BASIS_FULL_TEXT and r.report_text_used_chars is None
    assert COST_NOTE.match(r.report_error), r.report_error
    assert s.counts["ok"] == 1 and len(client.calls) == 1
    assert (r.report_access, r.pdf_sha256) == ("free", SHA) and r.report_text == chinese     # the PDF stays


def test_fp21_an_english_pdf_of_the_same_length_is_still_read(engine):
    english = ts.SOURCE + " " + PDF_MARK + " " + "Managed switches are discussed chapter by chapter. " * 6000
    assert len(english) > ts.SETTINGS.max_report_chars
    rid = add_summary_report(engine, report_text=english)
    client = ts.FakeClient(ts.output())
    run_summary(engine, client)
    r = get(engine, rid)
    assert r.summary_basis == "report_pdf" and r.report_error is None
    assert r.report_text_used_chars == ts.SETTINGS.max_report_chars
    assert PDF_MARK in client.calls[0]["messages"][0]["content"]


def english_pdf_report(engine, pdf_text: str) -> int:
    rid = en.add(engine, basis="report_pdf", text="A page that only announces the report.")
    with Session(engine) as session, session.begin():
        r = session.get(db.Report, rid)
        r.content_type, r.report_text, r.pdf_sha256, r.report_text_used_chars = "full_report", pdf_text, SHA, len(pdf_text)
    return rid


def write_english(engine, rid, client, summarize_settings):
    @contextmanager
    def write_session():
        with Session(engine, expire_on_commit=False) as session, session.begin():
            yield session
    return summarize_en.write_english(rid, settings=en.SETTINGS, max_input_chars=30000, engine=engine,
                                      write_engine=engine, write_session=write_session, by="client",
                                      client=client, now=lambda: en.NOW, summarize_settings=summarize_settings)


def test_fp21_the_english_version_has_the_same_guard_before_it_sends_pdf_text(engine):
    rid = english_pdf_report(engine, f"{en.SOURCE} {PDF_MARK} " + "報告全文" * 200)
    client = en.FakeClient(en.answer())
    tight = dataclasses.replace(ts.SETTINGS, max_cost_usd_per_report=0.0001)
    with pytest.raises(summarize_en.NotReady) as refused:
        write_english(engine, rid, client, tight)
    assert refused.value.code == "english.report_too_costly" and "單份上限" in str(refused.value)
    assert client.calls == []                                                   # nothing was sent, nothing was paid
    assert en.report(engine, rid).summary_en is None
    [row] = en.steps(engine, "summarize_en_result")                             # a refusal is never silent
    assert row.status == "error" and f"report_id={rid}" in row.reason and "單份上限" in row.error


def test_fp21_under_the_cap_the_english_version_of_a_pdf_summary_is_written_as_before(engine):
    rid = english_pdf_report(engine, f"{en.SOURCE} {PDF_MARK}")
    client = en.FakeClient(en.answer())
    result = en.run(engine, rid, client)                    # no summary settings given: the project's file
    assert result.generated and result.check == "ok" and PDF_MARK in client.calls[0]["messages"][0]["content"]


# ======================================================================
# 3. FP-27: a PDF whose text cannot be stored never stops the run
# ======================================================================

BAD_TEXT = "Industrial \x00Ethernet \udcff report \ud83d text. " * 20


def test_storable_text_drops_nul_and_replaces_what_is_not_utf8():
    cleaned = fullreport.storable(BAD_TEXT)
    cleaned.encode("utf-8")                                  # must not raise
    assert "\x00" not in cleaned and "\udcff" not in cleaned and "\ud83d" not in cleaned
    assert cleaned.startswith("Industrial Ethernet ? report ? text.")
    assert fullreport.storable("正常的文字 and plain text 😀") == "正常的文字 and plain text 😀"


def test_fp27_the_text_of_a_pdf_is_cleaned_before_it_is_stored(engine, frs, pdf_dir, monkeypatch):
    data = pdf_bytes("odd-text")
    monkeypatch.setattr(fullreport, "parse_pdf_isolated", lambda body, url, settings: extract.Outcome(
        EXTRACT_OK, text=BAD_TEXT, final_url=url, content_type="pdf", pages=3))
    first = add_report(engine, f"{SITE}/news/1", links=[link()], title="Industrial Ethernet report")
    s = run(engine, Web({PDF_URL: pdf(data)}), frs)         # must not raise
    r = get(engine, first)
    assert s.counts["free"] == 1 and r.report_access == "free" and r.pdf_sha256 == sha256(data)
    assert r.report_text == fullreport.storable(BAD_TEXT) and "\x00" not in r.report_text
    assert stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]


def test_fp27_a_result_that_cannot_be_stored_is_one_failed_report_and_the_run_goes_on(engine, frs, pdf_dir,
                                                                                    monkeypatch):
    bad, good = f"{SITE}/files/bad.pdf", f"{SITE}/files/good.pdf"
    data = pdf_bytes("after-the-store-error")
    first = add_report(engine, f"{SITE}/news/1", links=[link(bad)])
    second = add_report(engine, f"{SITE}/news/2", links=[link(good)])
    real_store = fullreport._store

    def store(engine_, report_id, result):
        if report_id == first and result.pdf is not None:
            raise ValueError("store-refused-4417\nsecond line with the values")
        return real_store(engine_, report_id, result)
    monkeypatch.setattr(fullreport, "_store", store)
    s = run(engine, Web({bad: pdf(pdf_bytes("unstorable")), good: pdf(data)}), frs)      # must not raise
    a, b = get(engine, first), get(engine, second)
    assert s.report_ids == [first, second]
    assert (s.counts["failed"], s.counts["free"], s.saved) == (1, 1, 1)
    assert a.report_access == "failed" and a.pdf_sha256 is None and a.report_text is None
    assert "store-refused-4417" in a.report_error and "second line" not in a.report_error
    assert a.access_evidence.startswith("取得失敗：")
    assert b.report_access == "free" and b.pdf_sha256 == sha256(data)
    [error_row] = [r for r in rows(engine, "fullreport") if r.status == "error"]
    assert f"report_id={first}" in error_row.reason and "store-refused-4417" in error_row.error
    assert len(rows(engine, "fullreport_run")) == 1
    # tried once: the next run without --redo leaves it alone
    assert run(engine, Web({}), frs, run_id="fr2").report_ids == []


def test_fp27_a_report_the_database_refuses_twice_is_logged_and_the_run_goes_on(engine, frs, pdf_dir, monkeypatch):
    good = f"{SITE}/files/good.pdf"
    first = add_report(engine, f"{SITE}/news/1", links=())
    second = add_report(engine, f"{SITE}/news/2", links=[link(good)])
    real_store = fullreport._store

    def store(engine_, report_id, result):
        if report_id == first:
            raise RuntimeError("database-says-no-9902")
        return real_store(engine_, report_id, result)
    monkeypatch.setattr(fullreport, "_store", store)
    s = run(engine, Web({good: pdf(pdf_bytes("second"))}), frs)                           # must not raise
    assert s.report_ids == [first, second] and (s.counts["failed"], s.counts["free"]) == (1, 1)
    assert get(engine, second).report_access == "free"
    [error_row] = [r for r in rows(engine, "fullreport") if r.status == "error"]
    assert f"report_id={first}" in error_row.reason and "database-says-no-9902" in error_row.error
