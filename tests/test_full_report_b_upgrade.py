"""Full report, part B, second round of review fixes ([R2] in the contract at the top of tests/test_full_report_b.py):
what happens after a PDF was saved.

1. A PDF that arrives after the summary: the summary is written again from it, and replaced only on success.
2. --redo finds another PDF for a report that has a summary.
3. Duplicates, the cost note and old files.
"""

from __future__ import annotations

import dataclasses
import json
import os
import time
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from mir import curation, db, fullreport, quality, summarize
from mir.settings import load_fullreport_settings, load_summarize_settings
from tests import test_full_report_b_summary as fs
from tests import test_pipeline as tp
from tests import test_quality as tq
from tests import test_summarize as ts
from tests.full_report_b_support import (PDF_URL, Web, add_report, curate, get, link, make_engine, pdf,  # noqa: F401
                                         pdf_bytes, pdf_dir, rows, run, sha256, stored_files)
from tests.test_curate_api import account, client, make_client, mir_db  # noqa: F401  (fixtures)
from tests.test_full_report_b_api import add_pdf_report, detail, set_report

SITE = "https://vendor.example"


@pytest.fixture
def engine(tmp_path):
    return make_engine(tmp_path)


@pytest.fixture(scope="module")
def project():
    return load_fullreport_settings()


def set_fields(engine, rid: int, **fields) -> None:
    with Session(engine) as session, session.begin():
        for name, value in fields.items():
            setattr(session.get(db.Report, rid), name, value)


# ======================================================================
# 1. a PDF that arrives after the summary
# ======================================================================

WEB_SUMMARY = dict(status="summarized", summary="依網頁介紹寫的舊摘要。", summary_basis="full_text", summary_check="ok",
                   key_points='["舊重點"]', readers='[{"reader": "業務", "reason": "舊理由"}]', cited_numbers="[]",
                   key_numbers='[{"type": "x", "value": "1", "quote": "q"}]', primary_reader="業務", summary_en="Old English",
                   summary_prompt_version="summarize_v1", library="Public source", category="Technology")
SUMMARY_FIELDS = (*WEB_SUMMARY, "summarized_at", "summary_error", "report_error", "report_text_used_chars")
FAILS = ts.output(summary="讀者認為這份報告的實用度提高 33%，市場持續成長。" * 3)       # 33 is not in the PDF


def waiting(engine, n: int = 0, **fields) -> int:
    """A report summarized from its page whose PDF arrived later."""
    return fs.add(engine, title=f"Switch market {n}", **(WEB_SUMMARY | fields))


def snapshot(engine, rid: int) -> dict:
    r = fs.get(engine, rid)
    return {name: getattr(r, name) for name in SUMMARY_FIELDS}


def test_fp18_a_pdf_that_arrived_later_leads_to_a_summary_from_it(engine):
    rid = waiting(engine)
    curate(engine, rid, decision="adopted", user_category="Competitors")
    ai = ts.FakeClient(ts.output())
    s = fs.run(engine, ai)
    r = fs.get(engine, rid)
    assert len(ai.calls) == 1 and fs.PDF_MARK in fs.prompt(ai)
    assert r.summary_basis == "report_pdf" and "舊" not in r.summary + r.key_points + r.readers
    assert r.summary_pdf_sha256 == fs.SHA and r.report_text_used_chars == len(fs.PDF_TEXT)
    assert r.summary_en is None and r.summary_check == "ok"
    assert json.loads(r.key_numbers) != json.loads(WEB_SUMMARY["key_numbers"])
    assert (s.upgraded, s.full_text_waiting) == ([rid], 0) and s.counts["ok"] == 1
    with Session(engine) as session:                       # the client's own choices are untouched
        row = session.get(db.ReportCuration, rid)
        assert (row.decision, row.user_category) == ("adopted", "Competitors")
    assert fs.run(engine, ts.FakeClient()).rows == []      # done once


@pytest.mark.parametrize("fields", [
    {"relevance_level": "低"}, {"duplicate_of": 99}, {"status": "excluded"}, {"report_text": ""}, {"pdf_sha256": None},
    {"report_error": "預估費用 US$0.72 超過單份上限 US$0.5，沒有讀全文"}, {"summary_basis": "report_pdf"},
    {"summary_basis": "report_pdf", "summary_pdf_sha256": fs.SHA}, {"full_text_tries": 2},
], ids=["relevance", "duplicate", "excluded", "no text", "no pdf", "cost note", "no sha stored", "same pdf", "tries"])
def test_fp18_reports_that_do_not_wait_for_a_rewrite(engine, fields):
    waiting(engine, **fields)
    ai = ts.FakeClient()
    s = fs.run(engine, ai)
    assert s.rows == [] and ai.calls == [] and s.full_text_waiting == 0


def test_fp18_rewrites_come_after_new_reports_and_stop_at_the_number_per_run(engine):
    old = [waiting(engine, i) for i in range(4)]
    new = fs.add(engine, title="Fresh")
    two = dataclasses.replace(ts.SETTINGS, max_full_text_upgrades_per_run=2)
    s = fs.run(engine, ts.FakeClient(*[ts.output()] * 3), two)
    assert [r.report_id for r in s.rows] == [new, old[3], old[2]] and s.full_text_waiting == 2      # newest first
    assert fs.run(engine, ts.FakeClient(*[ts.output()] * 2), two).upgraded == [old[1], old[0]]
    last = waiting(engine, 9)
    none = dataclasses.replace(ts.SETTINGS, max_full_text_upgrades_per_run=0)
    assert fs.run(engine, ts.FakeClient(), none).rows == [] and fs.get(engine, last).summary_basis == "full_text"


def test_fp18_asking_for_reports_by_id_or_with_a_limit_rewrites_no_others(engine):
    rid = waiting(engine)
    assert fs.run(engine, ts.FakeClient(), ids=[rid]).rows == []
    new = fs.add(engine, title="Fresh")
    assert [r.report_id for r in fs.run(engine, ts.FakeClient(ts.output()), limit=1).rows] == [new]


def test_fp18_the_rewrites_stay_inside_the_cost_caps_of_the_run(engine):
    waiting(engine, 1), waiting(engine, 2)
    tight = dataclasses.replace(ts.SETTINGS, max_cost_usd_per_run=0.0000001)
    s = fs.run(engine, ts.FakeClient(ts.output(), ts.output()), tight)
    assert len(s.rows) == 1 and s.full_text_waiting == 1
    assert not s.stopped_for_budget                        # old summaries can wait: the next steps still run


def test_fp22_the_monthly_cap_leaves_the_old_summary(engine):
    rid = waiting(engine)
    before = snapshot(engine, rid)
    fs.stop_all_ai(engine)
    s = fs.run(engine, ts.FakeClient())
    assert s.monthly_budget_stop and s.rows == [] and snapshot(engine, rid) == before
    assert not fs.get(engine, rid).full_text_tries and s.full_text_waiting == 1


@pytest.mark.parametrize("answers", [["not json"], [FAILS, FAILS]], ids=["unreadable answer", "numbers not in the PDF"])
def test_fp18_a_failed_rewrite_changes_nothing_and_says_so(engine, answers):
    rid = waiting(engine)
    before = snapshot(engine, rid)
    ai = ts.FakeClient(*answers)
    s = fs.run(engine, ai)
    assert len(ai.calls) == len(answers) and snapshot(engine, rid) == before       # once per run, nothing written
    assert s.counts["error"] == 1 and s.upgraded == [] and s.full_text_waiting == 1
    [bad] = [a for a in fs.activity(engine) if a.status == "error" and f"report_id={rid}" in (a.reason or "")]
    assert "保留原本的摘要" in bad.error
    fs.run(engine, ts.FakeClient(*answers))
    assert fs.run(engine, ts.FakeClient()).rows == []                                # given up after two tries


def test_fp18_a_report_that_keeps_failing_does_not_block_the_others(engine):
    second, first = waiting(engine, 1), waiting(engine, 2)         # the newest has its turn first
    one = dataclasses.replace(ts.SETTINGS, max_full_text_upgrades_per_run=1, max_full_text_tries=5)
    fs.run(engine, ts.FakeClient("not json"), one)
    assert fs.run(engine, ts.FakeClient(ts.output()), one).upgraded == [second]
    assert fs.get(engine, first).full_text_tries == 1


def test_fp18_a_summary_that_already_needs_a_check_is_replaced_by_a_better_source(engine):
    rid = waiting(engine, summary_check="needs_review")
    fs.run(engine, ts.FakeClient(FAILS, FAILS))
    r = fs.get(engine, rid)
    assert r.summary_basis == "report_pdf" and r.summary_check == "needs_review"


def test_fp21_a_pdf_over_the_cost_cap_is_not_read_and_not_asked_again(engine):
    small, rid = waiting(engine, 1, report_text=f"{ts.SOURCE} {fs.PDF_MARK} short."), waiting(engine, 2)
    one = dataclasses.replace(fs.over_cap_settings(), max_full_text_upgrades_per_run=1)
    ai = ts.FakeClient(ts.output())
    s = fs.run(engine, ai, one)
    r = fs.get(engine, rid)
    assert r.summary == WEB_SUMMARY["summary"] and fs.COST_NOTE.match(r.report_error) and r.summary_en == "Old English"
    assert len(ai.calls) == 1 and s.upgraded == [small] and s.full_text_waiting == 0
    assert [a for a in fs.activity(engine) if "沒有讀全文" in (a.error or "") and f"report_id={rid}" in a.reason]


def test_replacing_one_summary_is_a_function_of_its_own(engine):
    """What an uploaded PDF needs: one report, any relevance, no cap of one report, errors raised to the caller."""
    rid = waiting(engine, relevance_level="低")
    before = snapshot(engine, rid)
    kw = dict(config=ts.CONFIG, settings=fs.over_cap_settings(), engine=engine, run_id="one")
    with pytest.raises(summarize.ReportTooCostly):
        summarize.write_summary_from_pdf(rid, client=ts.FakeClient(), **kw)
    with pytest.raises(summarize.OutputError):
        summarize.write_summary_from_pdf(rid, client=ts.FakeClient("no"), per_report_cap=False, **kw)
    with pytest.raises(summarize.SummaryNotReplaced) as kept:
        summarize.write_summary_from_pdf(rid, client=ts.FakeClient(FAILS, FAILS), per_report_cap=False, **kw)
    assert "33" in str(kept.value) and snapshot(engine, rid) == before
    row = summarize.write_summary_from_pdf(rid, client=ts.FakeClient(FAILS, FAILS), per_report_cap=False,
                                           accept_needs_review=True, **kw)
    assert row.check == "needs_review" and fs.get(engine, rid).summary_basis == "report_pdf"
    row = summarize.write_summary_from_pdf(rid, client=ts.FakeClient(ts.output()), per_report_cap=False, **kw)
    assert row.check == "ok" and row.cost_usd > 0 and fs.get(engine, rid).summary_check == "ok"
    first = fs.add(engine, title="Never summarized", relevance_level="低")
    summarize.write_summary_from_pdf(first, client=ts.FakeClient(ts.output()), per_report_cap=False, **kw)
    assert fs.get(engine, first).status == "summarized"
    bare = fs.add(engine, title="No PDF", report_text=None)
    for missing in (bare, 4711):
        with pytest.raises(summarize.OutputError):
            summarize.write_summary_from_pdf(missing, client=ts.FakeClient(), **kw)


def test_a_pdf_that_is_replaced_while_the_ai_writes_leaves_the_summary_marked_as_old(engine, monkeypatch):
    rid = waiting(engine)
    real = summarize._call

    def call(*args, **kw):
        set_fields(engine, rid, pdf_sha256="cd" * 32)
        return real(*args, **kw)
    monkeypatch.setattr(summarize, "_call", call)
    summarize.write_summary_from_pdf(rid, config=ts.CONFIG, settings=ts.SETTINGS, engine=engine,
                                     client=ts.FakeClient(ts.output()), run_id="swap")
    r = fs.get(engine, rid)
    assert r.summary_pdf_sha256 == fs.SHA and curation.summary_source(r, None) is None


def test_fp27_the_pipeline_says_how_many_wait_for_a_rewrite(engine, pdf_dir):
    from mir.pipeline import run_pipeline
    from tests import test_pipeline as tp
    from tests.full_report_b_support import fetcher

    texts = {"Cranes": "Harbour cranes move containers all night long. ",
             "Breweries": "Every tank is measured twice for pressure and heat. ",
             "Railways": "Signals on the northern line were renewed in spring. "}
    for title, text in texts.items():
        fs.add(engine, title=title, web=text * 8, filtered_at=db._utcnow(), **WEB_SUMMARY)
    settings = dataclasses.replace(load_summarize_settings(), max_full_text_upgrades_per_run=2)
    s = run_pipeline(["MT-01"], all_pending=True, engine=engine, config=tp.CONFIG, search_settings=tp.SEARCH_SETTINGS,
                     search_client=tp.FakeTavily([{"results": []}]), llm_client=tp.FakeLLM([], [tp.SUMMARY, tp.SUMMARY]),
                     fetcher=fetcher(Web({})), today=tp.TODAY, summarize_settings=settings)
    step = {x.key: x for x in s.steps}["summary"]
    assert step.error is None and step.count == 2 and step.params["upgraded"] == 2 and step.params["waiting"] == 1
    assert "改用全文重寫 2 篇" in step.detail and "還有 1 篇" in step.detail


# ======================================================================
# 2. --redo and the summary that is already there
# ======================================================================

def downloaded(engine, settings, data: bytes, **fields) -> int:
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(data)}), settings)
    set_fields(engine, rid, **(WEB_SUMMARY | {"summary_basis": "report_pdf", "report_text_used_chars": 100} | fields))
    return rid


def test_fp28_the_same_text_in_other_bytes_keeps_the_summary(engine, project, pdf_dir):
    old, new = pdf_bytes("z"), pdf_bytes("z", info={"Title": "stamp"})
    rid = downloaded(engine, project, old, summary_pdf_sha256=sha256(old))
    assert sha256(old) != sha256(new)
    s = run(engine, Web({PDF_URL: pdf(new)}), project, redo=True)
    r = get(engine, rid)
    assert r.summary == WEB_SUMMARY["summary"] and r.pdf_sha256 == r.summary_pdf_sha256 == sha256(new)
    assert s.waiting_for_rewrite == [] and curation.summary_source(r, None) == "report_pdf"


@pytest.mark.parametrize("known", [True, False], ids=["sha stored", "summary from before the column"])
def test_fp28_another_text_keeps_the_old_summary_until_it_is_rewritten(engine, project, pdf_dir, capsys, monkeypatch,
                                                                       known):
    old, new = pdf_bytes("old"), pdf_bytes("new")
    rid = downloaded(engine, project, old, summary_pdf_sha256=sha256(old) if known else None)
    s = run(engine, Web({PDF_URL: pdf(new)}), project, redo=True, run_id="redo")
    r = get(engine, rid)
    assert r.status == "summarized" and r.summary == WEB_SUMMARY["summary"] and r.summary_en == "Old English"
    assert r.pdf_sha256 == sha256(new) and r.summary_pdf_sha256 == sha256(old)
    assert curation.summary_source(r, None) is None and rows(engine, "summarize_reset", "redo") == []
    assert s.waiting_for_rewrite == [rid]
    with Session(engine) as session:
        assert summarize.select_for_full_text(session, ts.SETTINGS) == [rid]
    monkeypatch.setattr(fullreport, "run_fullreport", lambda **_: s)
    fullreport.main([])
    assert f"#{rid}" in capsys.readouterr().out
    set_fields(engine, rid, report_text=fs.PDF_TEXT)               # the figures the fake answer cites
    same = json.dumps({"verdict": "same", "reason": "同一份"})      # another file: asked about again
    fs.run(engine, tp.FakeLLM([same], [ts.output()]))
    r = get(engine, rid)
    assert r.summary_pdf_sha256 == sha256(new) and curation.summary_source(r, None) == "report_pdf"


def test_fp28_the_quality_check_leaves_a_summary_whose_source_is_gone(engine, project, pdf_dir):
    old, new = pdf_bytes("old"), pdf_bytes("new")
    rid = downloaded(engine, project, old, summary="市場到 2030 年達 5.8 billion 美元。")
    run(engine, Web({PDF_URL: pdf(new)}), project, redo=True)
    quality.run_quality(ts.CONFIG, tq.QUALITY, ts.SETTINGS, engine=engine)
    assert get(engine, rid).summary_check == "ok"


def test_fp18_the_detail_page_of_a_summary_from_an_earlier_pdf(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir, summary="市場規模達 5.8 billion 美元。", key_points="[]", readers="[]",
                   cited_numbers="[]", report_text_used_chars=10)
    assert detail(client, 1)["summary_source"] == "report_pdf"         # no sha stored: written before the column existed
    set_report(client, 1, summary_pdf_sha256="ab" * 32)
    body = detail(client, 1)
    assert body["summary_source"] is None and body["has_pdf"] is True and body["report_text_cut"] is False
    [evidence] = body["number_evidence"]
    assert evidence["found"] is True and evidence["omitted"] is True and evidence["source_sentence"] is None
    assert "summary_pdf_sha256" not in body


def test_fp17_the_english_version_is_not_written_from_another_pdf(engine):
    from tests import test_summarize_en as en

    rid = fs.english_report(engine, basis="report_pdf", web="A page.", report_text=f"{en.SOURCE} {fs.PDF_MARK}")
    set_fields(engine, rid, summary_pdf_sha256="cd" * 32)
    ai = en.FakeClient(en.answer())
    with pytest.raises(Exception, match="不能產生英文版"):
        en.run(engine, rid, ai)
    assert ai.calls == []


def test_fp25_the_export_does_not_call_it_full_text(client, pdf_dir):
    from tests.test_curate_api import adopt, csv_rows, export_zip, md_of, zip_texts

    add_pdf_report(client, 1, pdf_dir, summary_pdf_sha256="ab" * 32)
    adopt(client, 1)
    texts = zip_texts(export_zip(client))
    assert csv_rows(texts)[1]["摘要依據"] == "前一版 PDF 全文" and "摘要依據：前一版 PDF 全文" in md_of(texts, 1)


def test_the_key_numbers_go_with_their_summary(engine):
    rid = fs.add(engine, **WEB_SUMMARY, report_text=None, summary_pdf_sha256="ab" * 32, full_text_tries=1)
    summarize.reset_summary([rid], engine=engine)
    r = fs.get(engine, rid)
    assert r.summary is None and r.key_numbers is None and r.summary_pdf_sha256 is None and r.full_text_tries is None


# ======================================================================
# 3. duplicates, the cost note and old files
# ======================================================================

def test_fp21_the_cost_note_stays_while_the_pdf_is_the_same(engine, project, pdf_dir):
    note = "預估費用 US$0.72 超過單份上限 US$0.5，沒有讀全文"
    data, new = pdf_bytes("costly"), pdf_bytes("other")
    rid = downloaded(engine, project, data, summary_basis="full_text", report_error=note, full_text_tries=1)
    run(engine, Web({PDF_URL: pdf(data)}), project, redo=True)
    assert get(engine, rid).report_error == note and get(engine, rid).report_access == "free"
    run(engine, Web({PDF_URL: pdf(new)}), project, redo=True)
    assert get(engine, rid).report_error is None and not get(engine, rid).full_text_tries


def test_fp15_a_near_duplicate_is_not_looked_for(engine, project, pdf_dir):
    rid = add_report(engine, links=[link()], duplicate_of=77)
    web = Web({PDF_URL: pdf(pdf_bytes("dup"))})
    for kw in ({}, {"redo": True}, {"ids": [rid]}):
        s = run(engine, web, project, **kw)
        assert s.report_ids == [] and web.requests == []
    assert "重複" in s.skipped[0]


def two_copies(**second) -> list[db.Report]:
    text = "The switch market keeps growing in factories and utilities across all regions of the world. " * 5
    base = dict(title="Switch market", extract_status="ok", extracted_text=text, relevance_level="高", status="new",
                source_domain="a.com")
    return [db.Report(id=1, url="u1", **base), db.Report(id=2, url="u2", **(base | second))]


def test_fp16_the_copy_with_a_saved_pdf_is_the_one_that_is_kept():
    with_pdf = dict(pdf_sha256="ab" * 32)
    assert quality.find_duplicates(two_copies(), tq.QUALITY)[2][0] == 1                  # as before
    assert quality.find_duplicates(two_copies(**with_pdf), tq.QUALITY)[1][0] == 2
    assert quality.find_duplicates(two_copies(**with_pdf), tq.QUALITY, adopted={1})[2][0] == 1
    assert quality.find_duplicates(two_copies(**with_pdf), tq.QUALITY, adopted={1, 2})[1][0] == 2


def test_fp16_the_quality_run_knows_what_is_adopted(engine):
    with Session(engine) as session, session.begin():
        session.add_all(two_copies(pdf_sha256="ab" * 32))
        session.add(db.ReportCuration(report_id=1, decision="adopted"))
    quality.run_quality(ts.CONFIG, tq.QUALITY, ts.SETTINGS, engine=engine)
    assert get(engine, 1).duplicate_of is None and get(engine, 2).duplicate_of == 1


def age(folder: Path, data: bytes, minutes: float) -> Path:
    path = folder / f"{sha256(data)}.pdf"
    then = time.time() - minutes * 60
    os.utime(path, (then, then))
    return path


@pytest.mark.parametrize("minutes, stays", [(1, True), (60, False)])
def test_fp16_an_old_file_is_only_removed_when_nobody_can_be_saving_it(engine, project, pdf_dir, minutes, stays):
    old, new = pdf_bytes("old"), pdf_bytes("new")
    add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(old)}), project)
    age(pdf_dir, old, minutes)
    run(engine, Web({PDF_URL: pdf(new)}), project, redo=True)
    assert (f"{sha256(old)}.pdf" in stored_files(pdf_dir)) is stays


def test_fp16_saving_a_file_that_is_already_there_makes_it_young_again(engine, project, pdf_dir):
    data = pdf_bytes("again")
    add_report(engine, f"{SITE}/news/1", links=[link()])
    run(engine, Web({PDF_URL: pdf(data)}), project)
    path = age(pdf_dir, data, 60)
    add_report(engine, f"{SITE}/news/2", links=[link()])
    run(engine, Web({PDF_URL: pdf(data)}), project)
    assert time.time() - path.stat().st_mtime < 300 and path.read_bytes() == data
