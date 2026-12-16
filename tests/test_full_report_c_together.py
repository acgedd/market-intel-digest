"""Full report, part C: what the contract (top of tests/test_full_report_c.py) left open, and how an upload gets along
with everything else that writes a report.

1. The file of the PDF that was replaced: removed after the commit when no report uses it and it is not young.
2. One uploaded file at a time, on both upload routes (POST /api/uploads waits for a report PDF too).
3. The full-report step never touches a PDF the client uploaded.
4. The summary step leaves a report alone while its uploaded PDF is read, also when the upload arrives while the step is
   at work; the cost cap of one report never holds for such a PDF; a failed one is picked up later.
5. Two uploads to one report, the quality check at the same moment, a disk or a database that refuses.
6. The form of a download page: what it asks for is shown.
7. The check that a downloaded PDF is the report (part B, 6a): never about an uploaded PDF, and an upload wins over a
   rejection that is going on.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from mir import db, fullreport, quality, report_upload, summarize, upload
from tests import test_full_report_b_summary as fs
from tests import test_quality as tq
from tests import test_summarize as ts
from tests import test_summarize_en as en
from tests.full_report_b_support import (LANDING, PAGE, PDF_URL, Web, article, frs, link, page, pdf,  # noqa: F401
                                         pdf_bytes, pdf_dir, run, stored_files)
from tests.full_report_b_support import add_report as add_found_report
from tests.full_report_b_support import rows as step_rows
from tests.full_report_c_support import (PDF_BODY, activity_rows, assert_error, client, detail, get_report,  # noqa: F401
                                         good_pdf, hours_ago, no_real_child, rows_about, saved_pdf_fields, seed,
                                         set_report, sha_of, tables, upload_pdf, utcnow)
from tests.test_curate_api import account, make_client, mir_db  # noqa: F401  (fixtures)
from tests.test_upload_api import add_upload_row
from tests.upload_support import FailingClient, ai_ready, all_reports, ok_pdf, post  # noqa: F401

MIB = 1024 * 1024
NEW_SHA = "cd" * 32
PDF_TEXT = fs.PDF_TEXT


def age(folder, data: bytes, minutes: float = 60) -> None:
    then = time.time() - minutes * 60
    os.utime(folder / f"{sha_of(data)}.pdf", (then, then))


def set_fields(engine, rid: int, **fields) -> None:
    with Session(engine) as session, session.begin():
        for name, value in fields.items():
            setattr(session.get(db.Report, rid), name, value)


def process(engine, rid: int, ai, settings=ts.SETTINGS) -> None:
    from mir.process_report_pdf import process_report_pdf

    process_report_pdf(rid, engine=engine, client=ai, config=ts.CONFIG, settings=settings)


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'frc-together.db').as_posix()}"))


UPLOADED = dict(pdf_source="upload", pdf_url=None, report_access="form_required", report_upload_status="done")
OLD_WEB = dict(status="summarized", summary="依網頁介紹寫的舊摘要。", summary_basis="full_text", summary_check="ok",
               key_points='["舊重點"]', readers="[]", cited_numbers="[]")


def uploaded(engine, title: str = "Switch market", **fields) -> int:
    """A report with a PDF the client uploaded (as the upload route leaves it), no summary yet."""
    return fs.add(engine, title=title, **(UPLOADED | fields))


def accept_another(engine, rid: int, *, status: str = "processing", text: str = PDF_TEXT) -> None:
    """What the upload route writes, as another process would."""
    set_fields(engine, rid, pdf_sha256=NEW_SHA, pdf_source="upload", pdf_url=None, report_text=text, report_error=None,
               report_upload_status=status, report_processing_started_at=utcnow())


# ======================================================================
# 1. the file that was replaced
# ======================================================================

@pytest.mark.parametrize("minutes, stays", [(60, False), (1, True)], ids=["old", "saved a moment ago"])
def test_fg14_the_replaced_file_goes_when_nobody_uses_it(client, mir_db, pdf_dir, minutes, stays):
    old, new = good_pdf("old"), good_pdf("new")
    seed(client, 1, **saved_pdf_fields(pdf_dir, old), report_access="free")
    age(pdf_dir, old, minutes)
    assert upload_pdf(client, 1, new).status_code == 202
    expected = {f"{sha_of(new)}.pdf"} | ({f"{sha_of(old)}.pdf"} if stays else set())
    assert set(stored_files(pdf_dir)) == expected


def test_fg14_the_replaced_file_stays_while_another_report_uses_it(client, mir_db, pdf_dir):
    shared = good_pdf("shared")
    for rid in (1, 2):
        seed(client, rid, **saved_pdf_fields(pdf_dir, shared), report_access="free")
    age(pdf_dir, shared)
    assert upload_pdf(client, 1, good_pdf("mine")).status_code == 202
    assert client.get("/api/reports/2/pdf").content == shared


def test_fg14_a_wrong_file_that_is_replaced_at_once_does_not_stay(client, mir_db, pdf_dir):
    """Seconds old, but nobody else has used it since this report saved it."""
    seed(client, 1)
    assert upload_pdf(client, 1, good_pdf("wrong")).status_code == 202
    set_report(client, 1, report_upload_status="done")
    assert upload_pdf(client, 1, good_pdf("right")).status_code == 202
    assert stored_files(pdf_dir) == [f"{sha_of(good_pdf('right'))}.pdf"]


def test_fg14_the_same_file_again_is_not_removed(client, mir_db, pdf_dir):
    data = good_pdf("same")
    seed(client, 1, **saved_pdf_fields(pdf_dir, data, source="upload"), report_upload_status="failed", report_error="x")
    age(pdf_dir, data)
    assert upload_pdf(client, 1, data).status_code == 202
    assert stored_files(pdf_dir) == [f"{sha_of(data)}.pdf"]


def test_fg14_a_replaced_file_that_cannot_be_removed_is_logged_and_the_upload_counts(client, mir_db, pdf_dir,
                                                                                     monkeypatch):
    old, new = good_pdf("old"), good_pdf("new")
    seed(client, 1, **saved_pdf_fields(pdf_dir, old), report_access="free")
    age(pdf_dir, old)
    real = Path.unlink

    def unlink(self, *a, **kw):
        if self.name == f"{sha_of(old)}.pdf":
            raise PermissionError("in use")
        return real(self, *a, **kw)
    monkeypatch.setattr(Path, "unlink", unlink)
    assert upload_pdf(client, 1, new).status_code == 202
    assert get_report(client, 1).pdf_sha256 == sha_of(new)
    [bad] = [a for a in rows_about(client, 1) if a.status == "error"]
    assert "刪不掉" in bad.error and str(pdf_dir) not in bad.error


def test_fg14_a_summary_from_the_replaced_pdf_is_not_called_the_summary_of_the_new_one(client, mir_db, pdf_dir):
    """Also when the summary is older than the column that says which PDF it was written from."""
    seed(client, 1, **saved_pdf_fields(pdf_dir, good_pdf("old")), report_access="free", summary_basis="report_pdf")
    assert detail(client, 1)["summary_source"] == "report_pdf"
    assert upload_pdf(client, 1, good_pdf("new")).status_code == 202
    body = detail(client, 1)
    assert body["summary"] == "Summary 1" and body["summary_source"] is None


# ======================================================================
# 2. one uploaded file at a time
# ======================================================================

def test_fg21_an_internal_upload_waits_for_a_report_pdf(client, mir_db, pdf_dir):
    seed(client, 1)
    assert upload_pdf(client, 1).status_code == 202
    before = tables(mir_db)
    body = assert_error(post(client, ok_pdf(1)), 409, "busy")
    assert "上一份還在處理" in body["detail"]
    assert tables(mir_db) == before and client.app.state.upload_runner.calls == []
    set_report(client, 1, report_upload_status="done")
    assert post(client, ok_pdf(1)).status_code == 202


@pytest.mark.parametrize("status", ["done", "failed"])
def test_fg21_a_finished_report_pdf_does_not_block_an_internal_upload(client, pdf_dir, status):
    seed(client, 1, report_upload_status=status, report_error="x" if status == "failed" else None)
    assert post(client, ok_pdf(1)).status_code == 202


def test_fg21_a_report_pdf_whose_process_died_does_not_block_an_internal_upload(client, pdf_dir):
    seed(client, 1, report_upload_status="processing", report_processing_started_at=hours_ago(3))
    assert post(client, ok_pdf(1)).status_code == 202
    row = get_report(client, 1)
    assert row.report_upload_status == "failed" and row.report_error and row.summary == "Summary 1"
    assert [a.status for a in rows_about(client, 1)] == ["error"]


def test_fg21_the_busy_check_of_an_internal_upload_holds_at_the_moment_it_is_stored(client, pdf_dir, monkeypatch):
    """The report PDF is accepted after the first look and before the insert."""
    seed(client, 1)
    real = upload.check_structure_and_text

    def slow(*args, **kw):
        text = real(*args, **kw)
        set_report(client, 1, report_upload_status="processing", report_processing_started_at=utcnow())
        return text
    monkeypatch.setattr(upload, "check_structure_and_text", slow)
    assert_error(post(client, ok_pdf(1)), 409, "busy")
    assert len(all_reports(client)) == 1


def test_fg21_a_report_pdf_is_refused_when_another_upload_got_in_first(client, mir_db, pdf_dir, monkeypatch):
    seed(client, 1)
    real = report_upload.check_file

    def slow(*args, **kw):
        checked = real(*args, **kw)
        add_upload_row(client, 50, status="processing", when=utcnow(), processing_started_at=utcnow())
        return checked
    monkeypatch.setattr(report_upload, "check_file", slow)
    assert_error(upload_pdf(client, 1), 409, "busy")
    assert stored_files(pdf_dir) == [] and get_report(client, 1).pdf_sha256 is None


def test_fg21_two_uploads_at_the_same_moment_give_one_accepted_and_one_busy(client, mir_db, pdf_dir):
    seed(client, 1)
    files, answers, start = [good_pdf("one"), good_pdf("two")], [], threading.Barrier(2)

    def send(data: bytes) -> None:
        start.wait()
        answers.append((upload_pdf(client, 1, data).status_code, data))
    threads = [threading.Thread(target=send, args=(data,)) for data in files]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert sorted(code for code, _ in answers) == [202, 409]
    [won] = [data for code, data in answers if code == 202]
    assert get_report(client, 1).pdf_sha256 == sha_of(won) and stored_files(pdf_dir) == [f"{sha_of(won)}.pdf"]
    assert client.app.state.report_pdf_runner.calls == [1]


# ======================================================================
# 3. the full-report step
# ======================================================================

@pytest.mark.parametrize("state", ["processing", "done", "failed"])
def test_fg14_the_step_never_looks_for_a_pdf_the_client_uploaded(engine, frs, pdf_dir, state):
    rid = add_found_report(engine, links=[link()], report_access="failed", pdf_source="upload", pdf_sha256=NEW_SHA,
                           report_text="the uploaded text", report_upload_status=state,
                           report_error="逾時（5 秒）：x" if state == "failed" else None)
    before = {c.name: getattr(fs.get(engine, rid), c.name) for c in db.Report.__table__.columns}
    web = Web({PDF_URL: pdf(pdf_bytes("downloaded"))})
    for kw in ({}, {"redo": True}, {"ids": [rid], "redo": True}):
        s = run(engine, web, frs, **kw)
        assert s.report_ids == [] and web.requests == []
    assert "自己上傳" in s.skipped[0]
    assert {c.name: getattr(fs.get(engine, rid), c.name) for c in db.Report.__table__.columns} == before


@pytest.mark.parametrize("found", ["a PDF", "nothing"])
def test_fg14_an_upload_that_arrives_while_the_step_is_at_work_wins(engine, frs, pdf_dir, found):
    rid = add_found_report(engine, links=[link()])

    def answer():
        accept_another(engine, rid, text="the uploaded text")           # between the request and the result
        return pdf(pdf_bytes("downloaded"))() if found == "a PDF" else page("<html>gone</html>")()
    s = run(engine, Web({PDF_URL: answer}), frs)
    r = fs.get(engine, rid)
    assert (r.pdf_sha256, r.pdf_source, r.report_text) == (NEW_SHA, "upload", "the uploaded text")
    assert r.report_upload_status == "processing" and r.report_error is None
    assert (r.report_access, r.access_evidence, r.pdf_url) == (None, None, None)
    assert s.report_ids == [rid] and s.saved == 0
    [row] = [a for a in step_rows(engine, "fullreport") if f"report_id={rid} " in a.reason
             and "access=" in a.reason]
    assert row.status == "ok" and "client uploaded" in row.reason


# ======================================================================
# 4. the summary step
# ======================================================================

def test_fg10_a_report_whose_pdf_is_being_read_is_not_picked(engine):
    waiting = uploaded(engine, "Never summarized", report_upload_status="processing")
    old = uploaded(engine, "Has a web summary", report_upload_status="processing", **OLD_WEB)
    with Session(engine) as session:
        assert summarize.select_for_summary(session, ("高", "中"), [waiting, old]) == []
        assert summarize.select_for_full_text(session, ts.SETTINGS) == []
        assert summarize.pick_summary_sample(session, None, ("高", "中"), 5) == []
    ai = ts.FakeClient()
    assert fs.run(engine, ai).rows == [] and fs.run(engine, ai, ids=[waiting, old]).rows == [] and ai.calls == []


def test_fg23_redo_does_not_clear_a_summary_while_the_uploaded_pdf_is_read(engine):
    busy = uploaded(engine, "Busy", report_upload_status="processing", **OLD_WEB)
    free = uploaded(engine, "Free", **OLD_WEB)
    assert summarize.reset_summary([busy, free], engine=engine, run_id="redo") == 1
    assert fs.get(engine, busy).summary == OLD_WEB["summary"] and fs.get(engine, free).summary is None
    reasons = [a.reason for a in step_rows(engine, "summarize_reset", "redo")]
    assert len(reasons) == 2 and "沒有清除" in reasons[0]


@pytest.mark.parametrize("had", ["nothing", "a web summary"])
@pytest.mark.parametrize("state", ["processing", "done"])
def test_fg10_a_summary_written_while_the_client_uploads_is_not_saved(engine, monkeypatch, state, had):
    """The weekly run is waiting for its answer when the upload is accepted (and maybe already read)."""
    rid = fs.add(engine, **(OLD_WEB if had == "a web summary" else {}))
    real = summarize._call

    def call(*args, **kw):
        result = real(*args, **kw)
        accept_another(engine, rid, status=state)
        if state == "done":
            set_fields(engine, rid, status="summarized", summary="依上傳的 PDF 寫的摘要。", summary_basis="report_pdf",
                       summary_pdf_sha256=NEW_SHA)
        return result
    monkeypatch.setattr(summarize, "_call", call)
    s = fs.run(engine, ts.FakeClient(ts.output()))
    r = fs.get(engine, rid)
    expected = ("依上傳的 PDF 寫的摘要。" if state == "done" else OLD_WEB["summary"] if had == "a web summary" else None)
    assert r.summary == expected and r.report_upload_status == state and r.report_error is None
    assert s.counts["error"] == 0 and s.counts["ok"] == 0 and s.upgraded == [] and s.cost_usd > 0
    assert not r.full_text_tries
    [said] = [a for a in fs.activity(engine) if a.step == "summarize_result" and f"report_id={rid}" in a.reason]
    assert said.status == "ok" and "新上傳的 PDF" in said.reason
    summarize.print_summaries(s)                                    # a row without output must not break the printout


def test_fg10_a_failed_rewrite_is_not_counted_against_a_pdf_that_came_later(engine, monkeypatch):
    rid = fs.add(engine, **OLD_WEB)
    real = summarize._call

    def call(*args, **kw):
        accept_another(engine, rid, status="failed")
        return real(*args, **kw)
    monkeypatch.setattr(summarize, "_call", call)
    fs.run(engine, ts.FakeClient("not json"))
    assert not fs.get(engine, rid).full_text_tries


@pytest.mark.parametrize("level", ["高", "低"])
def test_fg10_a_redo_of_an_uploaded_pdf_is_read_whatever_it_costs_and_whatever_the_level(engine, level):
    rid = uploaded(engine, relevance_level=level, **(OLD_WEB | {"summary_basis": "report_pdf"}))
    dear = fs.over_cap_settings()
    assert summarize.reset_summary([rid], engine=engine) == 1
    ai = ts.FakeClient(ts.output())
    s = fs.run(engine, ai, dear, ids=[rid])
    r = fs.get(engine, rid)
    assert s.counts["ok"] == 1 and fs.PDF_MARK in fs.prompt(ai)
    assert (r.summary_basis, r.report_error, r.report_upload_status) == ("report_pdf", None, "done")


def test_fg10_the_rewrite_of_an_answer_is_not_capped_for_an_uploaded_pdf(engine):
    bad = ts.output(summary="讀者認為這份報告的實用度提高 33%，市場持續成長。" * 3)
    rid = uploaded(engine)
    ai = ts.FakeClient(bad, ts.output())
    fs.run(engine, ai, fs.over_cap_settings())
    assert len(ai.calls) == 2 and fs.get(engine, rid).summary_check == "ok"


@pytest.mark.parametrize("had", ["nothing", "a web summary"])
def test_fg23_a_report_whose_upload_failed_is_done_after_the_next_run_wrote_it(engine, had):
    rid = uploaded(engine, report_upload_status="processing",
                   **(OLD_WEB if had == "a web summary" else {}))
    process(engine, rid, FailingClient())
    r = fs.get(engine, rid)
    assert r.report_upload_status == "failed" and "boom-ai-error" in r.report_error
    ai = ts.FakeClient(ts.output())
    s = fs.run(engine, ai, fs.over_cap_settings())                  # the cap of one report does not hold here either
    r = fs.get(engine, rid)
    assert len(ai.calls) == 1 and s.counts["ok"] == 1
    assert (r.report_upload_status, r.report_error, r.summary_basis) == ("done", None, "report_pdf")
    assert r.summary_pdf_sha256 == r.pdf_sha256


def test_fg10_an_english_version_of_an_uploaded_pdf_is_not_capped(engine, monkeypatch):
    from mir import summarize_en

    rid = fs.english_report(engine, basis="report_pdf", web="A page.", report_text=f"{en.SOURCE} {fs.PDF_MARK}")
    monkeypatch.setattr(summarize_en, "load_summarize_settings",
                        lambda *_a: dataclasses.replace(ts.SETTINGS, chars_per_token=0.0001))
    with pytest.raises(Exception, match="單份上限"):
        en.run(engine, rid, en.FakeClient(en.answer()))
    set_fields(engine, rid, pdf_source="upload")
    assert en.run(engine, rid, en.FakeClient(en.answer())).generated


def test_fg21_the_collection_run_reads_an_uploaded_pdf_whose_process_died(engine, pdf_dir):
    from mir.pipeline import run_pipeline
    from tests import test_pipeline as tp
    from tests.full_report_b_support import fetcher

    rid = uploaded(engine, report_upload_status="processing", report_processing_started_at=hours_ago(3),
                   filtered_at=db._utcnow(), **OLD_WEB)
    run_pipeline(["MT-01"], all_pending=True, engine=engine, config=tp.CONFIG, search_settings=tp.SEARCH_SETTINGS,
                 search_client=tp.FakeTavily([{"results": []}]), llm_client=tp.FakeLLM([], [tp.SUMMARY, tp.SUMMARY]),
                 fetcher=fetcher(Web({})), today=tp.TODAY)
    r = fs.get(engine, rid)
    assert (r.report_upload_status, r.report_error, r.summary_basis) == ("done", None, "report_pdf")


def test_fg21_only_an_old_processing_report_is_given_up(engine):
    old = uploaded(engine, report_upload_status="processing", report_processing_started_at=hours_ago(3), **OLD_WEB)
    fresh = uploaded(engine, "Fresh", report_upload_status="processing", report_processing_started_at=hours_ago(0.5))
    assert report_upload.reap_stale(engine, upload.load_upload_settings()) == 1
    assert report_upload.reap_stale(engine, upload.load_upload_settings()) == 0
    assert fs.get(engine, old).report_upload_status == "failed"
    assert fs.get(engine, fresh).report_upload_status == "processing"
    with Session(engine) as session:
        assert summarize.select_for_full_text(session, ts.SETTINGS) == [old]


# ======================================================================
# 5. two uploads to one report, the quality check, a disk or a database that refuses
# ======================================================================

class UploadsMeanwhile:
    """A Sonnet client during whose answer the client uploads another PDF."""

    def __init__(self, engine, rid: int):
        real = ts.FakeClient(ts.output())

        def create(**kwargs):
            accept_another(engine, rid, text="another text")
            return real.beta.messages.create(**kwargs)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))


FILED = dict(library="Public source", category="Technology", subcategory="Edge", category_note="note")


@pytest.mark.parametrize("topic", ["MT-01", "ZZ-99"], ids=["known topic", "a topic that was switched off"])
def test_fg11_the_report_stays_filed_where_it_was(engine, topic):
    rid = uploaded(engine, report_upload_status="processing", keyword_id=topic, topic_ids=topic, **OLD_WEB, **FILED)
    process(engine, rid, ts.FakeClient(ts.output()))
    r = fs.get(engine, rid)
    assert r.report_upload_status == "done" and {name: getattr(r, name) for name in FILED} == FILED
    first = uploaded(engine, "Not filed yet", report_upload_status="processing")
    process(engine, first, ts.FakeClient(ts.output()))
    assert fs.get(engine, first).category == "Market Trend"                 # the new summary gives it a folder


def test_fg14_the_first_process_does_not_finish_the_second_upload(engine):
    rid = uploaded(engine, report_upload_status="processing", report_processing_started_at=hours_ago(2.5), **OLD_WEB)
    process(engine, rid, UploadsMeanwhile(engine, rid))
    r = fs.get(engine, rid)
    assert r.report_upload_status == "processing" and r.summary == OLD_WEB["summary"] and r.report_error is None
    said = [a for a in db.recent_activity(50, engine=engine) if a.step == "upload_process"]
    assert len(said) == 1 and said[0].status == "ok" and "另一份 PDF" in said[0].reason


def test_fg23_the_first_process_does_not_fail_the_second_upload(engine, monkeypatch):
    rid = uploaded(engine, report_upload_status="processing", report_processing_started_at=hours_ago(2.5), **OLD_WEB)

    def broken(*_a, **_kw):
        accept_another(engine, rid)
        raise RuntimeError("boom")
    monkeypatch.setattr(summarize, "write_summary_from_pdf", broken)
    process(engine, rid, ts.FakeClient())
    r = fs.get(engine, rid)
    assert r.report_upload_status == "processing" and r.report_error is None


def test_fg10_a_quality_run_does_not_write_over_a_summary_that_changed_meanwhile(engine, monkeypatch):
    """The weekly check has read the old summary; the process of the upload stores the new one; the check then writes."""
    rid = uploaded(engine, report_upload_status="processing", report_processing_started_at=utcnow(),
                   **(OLD_WEB | {"summary": "報告說市場成長 99%。"}))
    other = fs.add(engine, title="Another", **(OLD_WEB | {"summary": "報告說市場成長 88%。"}), report_text=None)
    real, done = quality.main_topic_id, []

    def topic(r):
        if not done:
            done.append(1)
            summarize.write_summary_from_pdf(rid, config=ts.CONFIG, settings=ts.SETTINGS, engine=engine,
                                             client=ts.FakeClient(ts.output()), per_report_cap=False, from_upload=True)
        return real(r)
    monkeypatch.setattr(quality, "main_topic_id", topic)
    s = quality.run_quality(ts.CONFIG, tq.QUALITY, ts.SETTINGS, engine=engine)
    r = fs.get(engine, rid)
    assert r.summary_basis == "report_pdf" and r.summary_check == "ok" and r.summary_check_note is None
    assert json.loads(r.key_numbers) != []                          # those of the new summary
    assert [x[0] for x in s.rechecked] == [other] and rid not in s.key_number_counts
    assert fs.get(engine, other).summary_check == "needs_review"    # the rest of the run counts as before


def test_fg10_a_paid_summary_waits_for_a_locked_database(engine, monkeypatch):
    rid = uploaded(engine, report_upload_status="processing", report_processing_started_at=utcnow())
    real, tries = summarize._write_row, []

    def locked_once(*args):
        tries.append(1)
        if len(tries) == 1:
            from sqlalchemy.exc import OperationalError
            raise OperationalError("UPDATE", {}, sqlite3.OperationalError("database is locked"))
        return real(*args)
    monkeypatch.setattr(summarize, "_write_row", locked_once)
    monkeypatch.setattr(db, "LOCK_WAIT_SECONDS", 0)
    process(engine, rid, ts.FakeClient(ts.output()))
    assert len(tries) == 2 and fs.get(engine, rid).report_upload_status == "done"


@pytest.mark.parametrize("broken", [1, 2], ids=["before the transaction", "inside it"])
def test_fg23_a_disk_that_refuses_the_file_changes_nothing(client, mir_db, pdf_dir, monkeypatch, broken):
    seed(client, 1)
    before, real, calls = tables(mir_db), fullreport._write_pdf, []

    def full(*args):
        calls.append(1)
        if len(calls) == broken:
            raise OSError(28, "No space left on device", str(pdf_dir))
        return real(*args)
    monkeypatch.setattr(fullreport, "_write_pdf", full)
    body = assert_error(upload_pdf(client, 1), 500, "server.internal_error")
    assert "沒有改變" in body["detail"] and "store" not in str(body)
    assert tables(mir_db) == before and stored_files(pdf_dir) == []
    [bad] = [a for a in rows_about(client, 1) if a.status == "error"]
    assert str(pdf_dir) not in f"{bad.reason} {bad.error}" and client.app.state.report_pdf_runner.calls == []


def test_fg23_a_commit_that_fails_leaves_no_file_and_keeps_the_old_one(client, mir_db, pdf_dir, monkeypatch):
    from contextlib import contextmanager

    from mir.api import routes_uploads
    from mir.api.database import ReportDbBusy

    old = good_pdf("old")
    seed(client, 1, **saved_pdf_fields(pdf_dir, old), report_access="free")
    age(pdf_dir, old)
    before, real, calls = tables(mir_db), routes_uploads.write_session, []

    @contextmanager
    def failing(writer):
        calls.append(1)
        with real(writer) as session:
            yield session
            if len(calls) == 1:
                raise ReportDbBusy("busy at the commit")
    monkeypatch.setattr(routes_uploads, "write_session", failing)
    assert upload_pdf(client, 1, good_pdf("new")).status_code == 503
    assert tables(mir_db) == before and stored_files(pdf_dir) == [f"{sha_of(old)}.pdf"]


def test_fg16_a_pdf_with_something_in_front_of_it_is_refused(client, mir_db, pdf_dir):
    """The PDF route only serves a file that starts with %PDF-: one that could never be opened is not accepted."""
    seed(client, 1)
    before = tables(mir_db)
    body = assert_error(upload_pdf(client, 1, b"\r\n" + good_pdf("shifted")), 422, "report_pdf.leading_bytes")
    assert "開頭" in body["detail"] and "另存" in body["detail"]            # what is wrong and what to do
    assert stored_files(pdf_dir) == [] and tables(mir_db) == before
    for name in ("zh", "en"):                                           # the page shows the text of the code
        catalog = Path(__file__).resolve().parents[1] / "web" / "src" / "lib" / "i18n" / f"{name}.ts"
        assert '"report_pdf.leading_bytes":' in catalog.read_text(encoding="utf-8")


def send_without_end(client, rid: int) -> tuple[int, int]:
    """POST a file that never ends, in chunks and without a Content-Length, straight to the application (the test
    client would read the whole body first). Returns (status, bytes the application took)."""
    boundary = "mirEndless"
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="r.pdf"\r\n'
            "Content-Type: application/pdf\r\n\r\n%PDF-1.4\n").encode()
    cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": f"/api/reports/{rid}/report-pdf", "raw_path": b"", "root_path": "", "query_string": b"",
             "server": ("testserver", 80), "client": ("testclient", 5000), "state": {},
             "headers": [(b"host", b"testserver"), (b"x-mir-request", b"1"), (b"cookie", cookie.encode()),
                         (b"transfer-encoding", b"chunked"),
                         (b"content-type", f"multipart/form-data; boundary={boundary}".encode())]}
    taken, statuses = [], []

    async def receive():
        chunk = bytes(64 * 1024) if taken else head
        taken.append(len(chunk))
        assert sum(taken) < 64 * MIB, "the application goes on reading"
        return {"type": "http.request", "body": chunk, "more_body": True}

    async def send(message):
        if message["type"] == "http.response.start":
            statuses.append(message["status"])
    asyncio.run(client.app(scope, receive, send))
    return statuses[0], sum(taken)


def test_fg18_a_body_without_a_declared_length_is_read_up_to_the_limit_and_no_further(client, mir_db, pdf_dir,
                                                                                      monkeypatch):
    small = dataclasses.replace(upload.load_upload_settings(), max_file_mb=1, form_slack_mb=1)
    monkeypatch.setattr(upload, "load_upload_settings", lambda *_a: small)
    seed(client, 1)
    seed(client, 2, content_type="news")
    before = tables(mir_db)
    status, taken = send_without_end(client, 1)
    assert status == 413 and taken <= small.max_body_bytes + 64 * 1024
    # what is wrong with the report is said first, and then nothing of the body is read at all
    assert send_without_end(client, 999) == (404, 0)
    assert send_without_end(client, 2) == (422, 0)
    set_report(client, 2, report_upload_status="processing", report_processing_started_at=utcnow())
    assert send_without_end(client, 1) == (409, 0)
    assert stored_files(pdf_dir) == [] and tables(mir_db)["report_curation"] == before["report_curation"]


def test_fg12_a_pdf_larger_than_a_download_may_be_can_be_opened(client, mir_db, pdf_dir):
    """30 MB is the limit of a download, 75 MB that of an upload."""
    data = good_pdf("large", pad=31 * 1024 * 1024)
    seed(client, 1, **saved_pdf_fields(pdf_dir, data, source="upload"), report_upload_status="done")
    r = client.get("/api/reports/1/pdf")
    assert r.status_code == 200 and len(r.content) == len(data)


def test_fg10_text_the_database_cannot_hold_is_cleaned_before_it_is_counted(client, mir_db, pdf_dir, monkeypatch):
    seed(client, 1)
    monkeypatch.setattr(upload, "_pdf_pages_and_text", lambda *_a: (1, PDF_BODY + "\x00tail"))
    assert upload_pdf(client, 1).status_code == 202
    assert get_report(client, 1).report_text == PDF_BODY + "tail"
    set_report(client, 1, report_upload_status="done")
    monkeypatch.setattr(upload, "_pdf_pages_and_text", lambda *_a: (1, "\x00" * 500))
    assert_error(upload_pdf(client, 1, good_pdf("b")), 422, "no_text")


def test_fg24_every_refusal_is_in_the_activity_log_with_the_report_number(client, pdf_dir):
    seed(client, 1)
    assert_error(upload_pdf(client, 1, b"", "empty.pdf"), 422, "empty")
    assert_error(upload_pdf(client, 999), 404, "report.not_found")
    reasons = [a.reason for a in activity_rows(client)]
    assert [r for r in reasons if "report_id=1 " in r and "empty" in r]
    assert [r for r in reasons if "report_id=999 " in r and "report.not_found" in r]


# ======================================================================
# 6. the form is on a download page
# ======================================================================

def test_fg03_what_the_download_page_asks_for_is_kept_and_found_again(engine, frs, pdf_dir):
    from mir.api.routes_reports import form_lists

    asks = ('<form action="/x" method="post"><input type="text" name="company"><input type="email" name="email">'
            "</form><button>Get your copy</button>")
    rid = add_found_report(engine, links=[link(LANDING, "page")])
    for kw in ({}, {"redo": True}):
        run(engine, Web({LANDING: page(article(asks))}), frs, **kw)
        r = fs.get(engine, rid)
        assert r.report_access == "form_required" and r.form_page_url == LANDING
        assert LANDING in r.access_evidence and PAGE not in r.access_evidence        # not taken for the report's own form
        assert form_lists(r.form_fields) == (["company", "email"], ["form"])


def test_fg01_the_application_page_goes_when_the_report_no_longer_asks_for_data(engine, frs, pdf_dir):
    rid = add_found_report(engine, links=[link()], report_access="form_required", form_page_url=PAGE)
    run(engine, Web({PDF_URL: pdf(pdf_bytes("free now"))}), frs, redo=True)
    r = fs.get(engine, rid)
    assert r.report_access == "free" and r.form_page_url is None


# ======================================================================
# 7. the check that a downloaded PDF is the report
# ======================================================================

def verdict(value: str) -> str:
    return json.dumps({"verdict": value, "reason": "這是產品型錄，不是報告"}, ensure_ascii=False)


def downloaded(engine, **fields) -> int:
    """A report whose downloaded PDF nobody has looked at yet."""
    return fs.add(engine, web=ts.SOURCE + " " + fs.WEB_MARK, **({"pdf_checked_sha256": None} | fields))


class AsksWhileTheClientUploads:
    """An AI client (Haiku and Sonnet) during whose answer about the PDF something happens."""

    def __init__(self, answer: str, happens):
        from tests import test_pipeline as tp

        self.real = tp.FakeLLM([answer], [ts.output()])
        self.beta = self.real.beta

        def create(**kwargs):
            result = self.real.messages.create(**kwargs)
            happens()
            return result
        self.messages = SimpleNamespace(create=create)


def test_fg10_an_uploaded_pdf_is_never_asked_about(engine):
    rid = uploaded(engine, report_upload_status="processing", pdf_checked_sha256=None)
    ai = ts.FakeClient(ts.output())                                 # has no Haiku side: a question would fail
    process(engine, rid, ai)
    assert fs.get(engine, rid).report_upload_status == "done" and len(ai.calls) == 1
    failed = uploaded(engine, "Failed before", report_upload_status="failed", report_error="x", pdf_checked_sha256=None)
    s = fs.run(engine, ts.FakeClient(ts.output()))
    assert fs.get(engine, failed).report_upload_status == "done" and not s.checks


def test_fg14_a_rejection_never_takes_an_uploaded_pdf_away(engine, pdf_dir):
    rid = uploaded(engine)
    assert fullreport.reject_pdf(engine, rid, fs.SHA, "another document") is None
    r = fs.get(engine, rid)
    assert (r.pdf_sha256, r.pdf_source, r.report_error, r.report_upload_status) == (fs.SHA, "upload", None, "done")


@pytest.mark.parametrize("answer", ["different", "unsure", "same"])
@pytest.mark.parametrize("had", ["nothing", "a web summary"])
def test_fg14_an_upload_during_the_question_wins(engine, pdf_dir, answer, had):
    rid = downloaded(engine, **(OLD_WEB if had == "a web summary" else {}))
    ai = AsksWhileTheClientUploads(verdict(answer), lambda: accept_another(engine, rid))
    s = fs.run(engine, ai)
    r = fs.get(engine, rid)
    assert (r.pdf_sha256, r.pdf_source, r.report_text) == (NEW_SHA, "upload", PDF_TEXT)
    assert (r.report_upload_status, r.report_error, r.pdf_checked_sha256) == ("processing", None, None)
    assert r.summary == (OLD_WEB["summary"] if had == "a web summary" else None)
    assert ai.real.beta.messages.calls == [] and s.counts["error"] == 0         # no summary is paid for and thrown away


def test_fg14_the_upload_and_the_rejection_at_the_same_moment(client, mir_db, pdf_dir, monkeypatch):
    """The client uploads the very file that is being rejected: the upload holds the write lock when the rejection
    looks at the report. The rejection has to wait, and then finds the upload."""
    data = good_pdf("the same bytes")
    seed(client, 1, **saved_pdf_fields(pdf_dir, data), report_access="free")
    age(pdf_dir, data)
    engine, results, real = client.app.state.engine, [], fullreport._write_pdf
    rejecting = threading.Thread(target=lambda: results.append(
        fullreport.reject_pdf(engine, 1, sha_of(data), "another document")))
    calls = []

    def write(*args):
        calls.append(1)
        if len(calls) == 2:                                         # inside the transaction of the upload
            rejecting.start()
            time.sleep(0.5)
            assert results == []
        return real(*args)
    monkeypatch.setattr(fullreport, "_write_pdf", write)
    assert upload_pdf(client, 1, data).status_code == 202
    rejecting.join(30)
    row = get_report(client, 1)
    assert results == [None] and (row.pdf_sha256, row.pdf_source) == (sha_of(data), "upload")
    assert row.report_upload_status == "processing" and row.report_error is None
    assert (pdf_dir / f"{sha_of(data)}.pdf").read_bytes() == data


def test_fg14_a_file_that_a_rejection_removed_meanwhile_is_written_again(client, mir_db, pdf_dir, monkeypatch):
    """The rejection is finished between the first write of the upload and its transaction."""
    data = good_pdf("the same bytes")
    seed(client, 1, **saved_pdf_fields(pdf_dir, data), report_access="free")
    real = report_upload.write_file

    def write_file(pdf):
        written = real(pdf)
        assert fullreport.reject_pdf(client.app.state.engine, 1, sha_of(data), "another document")
        (pdf_dir / f"{sha_of(data)}.pdf").unlink(missing_ok=True)
        return written
    monkeypatch.setattr(report_upload, "write_file", write_file)
    assert upload_pdf(client, 1, data).status_code == 202
    assert (pdf_dir / f"{sha_of(data)}.pdf").read_bytes() == data
    row = get_report(client, 1)
    assert (row.pdf_sha256, row.pdf_source, row.report_error) == (sha_of(data), "upload", None)


def test_fg13_a_report_whose_downloaded_pdf_was_rejected_takes_an_upload(client, mir_db, pdf_dir):
    old, new = good_pdf("a catalogue"), good_pdf("the report")
    seed(client, 1, **saved_pdf_fields(pdf_dir, old), report_access="free",
         form_fields=json.dumps({"signals": ["Marketo"], "fields": ["email"], "cta": ["Get Your Copy Now"]}))
    age(pdf_dir, old)
    assert fullreport.reject_pdf(client.app.state.engine, 1, sha_of(old), "a catalogue")
    body = detail(client, 1)
    assert body["report_access"] == "form_required" and body["download_pending"] is True         # the client's turn
    assert body["form_page_url"] == "https://example.com/r1" and body["form_fields"] == ["email"]
    assert upload_pdf(client, 1, new).status_code == 202
    assert stored_files(pdf_dir) == [f"{sha_of(new)}.pdf"]
    body = detail(client, 1)
    assert body["report_error"] is None and body["download_pending"] is False and body["registration_obtained"] is True


def test_fg14_nothing_that_was_said_about_the_earlier_pdf_sticks_to_the_upload(client, mir_db, pdf_dir):
    old = good_pdf("old")
    seed(client, 1, **saved_pdf_fields(pdf_dir, old), report_access="free", pdf_checked_sha256=sha_of(old),
         pdf_title="Old title", pdf_link_text="Download the study", full_text_tries=2, report_retries=2,
         report_error="預估費用 US$0.72 超過單份上限 US$0.5，沒有讀全文")
    assert upload_pdf(client, 1, good_pdf("new")).status_code == 202
    row = get_report(client, 1)
    assert (row.pdf_checked_sha256, row.pdf_title, row.pdf_link_text) == (None, None, None)
    assert (row.full_text_tries, row.report_retries, row.report_error) == (None, None, None)
