"""Full report, part C: fixes after the first code and security review (R3-R6, R9, R10).

Each test name carries the id of the review item. Same set-up as the other part C tests: a temporary database behind a
logged-in client, MIR_PDF_DIR inside tmp_path, PDFs made in the test, a recorder in place of the child process.
"""

from __future__ import annotations

import os
import sqlite3
import stat
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from mir import db, fullreport, quality, report_upload, upload
from mir.api import routes_uploads
from tests import test_quality as tq
from tests import test_summarize as ts
from tests.full_report_b_support import pdf_dir, stored_files  # noqa: F401  (fixture)
from tests.full_report_c_support import (assert_error, client, get_report, good_pdf, hours_ago,  # noqa: F401
                                         no_real_child, rows_about, seed, set_report, sha_of, tables, upload_pdf)
from tests.test_curate_api import account, make_client, mir_db  # noqa: F401  (fixtures)
from tests.test_full_report_c_process import (OLD_SUMMARY, PDF_TEXT, SHA, add, engine, error_rows, get,  # noqa: F401
                                              patch_run_quality, process)
from tests.upload_support import ai_ready  # noqa: F401  (fixture)


def nothing_kept(client, mir_db, folder, before: dict) -> None:
    assert stored_files(folder) == []
    assert tables(mir_db) == before
    assert client.app.state.report_pdf_runner.calls == []


# ======================================================================
# R2: a quality check that breaks after the new summary was saved does not fail the upload
# ======================================================================

QUALITY_MARK = "ZQXQUALITYCRASHMARK"


def broken_quality(*_args, **_kwargs):
    raise RuntimeError(f"quality checks fell over {QUALITY_MARK}")


def test_r2_the_upload_is_done_when_only_the_quality_check_breaks(engine, monkeypatch):
    patch_run_quality(monkeypatch, broken_quality)
    rid = add(engine)
    process(engine, rid, ts.FakeClient(ts.output()))               # must not raise
    r = get(engine, rid)
    assert r.report_upload_status == "done" and r.report_error is None
    assert r.summary != OLD_SUMMARY and r.summary_basis == "report_pdf" and r.status == "summarized"
    assert (r.pdf_sha256, r.report_text) == (SHA, PDF_TEXT)


def test_r2_the_broken_quality_check_is_an_error_row(engine, monkeypatch):
    patch_run_quality(monkeypatch, broken_quality)
    rid = add(engine)
    process(engine, rid, ts.FakeClient(ts.output()))
    [row] = error_rows(engine, rid)
    assert row.status == "error" and "品質檢查失敗" in row.reason
    assert QUALITY_MARK in (row.error or "")


def test_r2_the_report_stays_filed_where_it_was(engine, monkeypatch):
    patch_run_quality(monkeypatch, broken_quality)
    rid = add(engine, **KEPT_FOLDER)
    process(engine, rid, ts.FakeClient(ts.output()))
    assert filed(engine, rid) == tuple(KEPT_FOLDER.values())


def test_r2_a_failure_before_the_summary_is_saved_still_fails_the_upload(engine, monkeypatch):
    import mir.summarize

    def broken(*_a, **_k):
        raise RuntimeError("summary step broke")
    monkeypatch.setattr(mir.summarize, "write_summary_from_pdf", broken)
    rid = add(engine)
    process(engine, rid, ts.FakeClient(ts.output()))
    r = get(engine, rid)
    assert r.report_upload_status == "failed" and "summary step broke" in r.report_error
    assert r.summary == OLD_SUMMARY


# ======================================================================
# R3: the weekly quality run keeps the folder of a report whose PDF the client uploaded (FG-11)
# ======================================================================

KEPT_FOLDER = dict(library="Public source", category="Kept Folder", subcategory="Kept Sub", category_note="kept note")


def filed(engine, rid: int) -> tuple:
    r = get(engine, rid)
    return r.library, r.category, r.subcategory, r.category_note


def test_r3_a_full_quality_run_keeps_the_folder_of_an_uploaded_pdf(engine):
    rid = add(engine, report_upload_status="done", **KEPT_FOLDER)
    quality.run_quality(ts.CONFIG, tq.QUALITY, ts.SETTINGS, engine=engine)        # the weekly run: no only_ids
    assert filed(engine, rid) == tuple(KEPT_FOLDER.values())


def test_r3_the_quality_run_of_the_upload_keeps_it_too(engine):
    rid = add(engine, report_upload_status="done", **KEPT_FOLDER)
    quality.run_quality(ts.CONFIG, tq.QUALITY, ts.SETTINGS, engine=engine, only_ids=[rid])
    assert filed(engine, rid) == tuple(KEPT_FOLDER.values())


def test_r3_a_downloaded_pdf_is_still_filed_again(engine):
    rid = add(engine, pdf_source="download", pdf_url="https://a.com/r.pdf", report_upload_status=None, **KEPT_FOLDER)
    quality.run_quality(ts.CONFIG, tq.QUALITY, ts.SETTINGS, engine=engine)
    assert get(engine, rid).category != "Kept Folder"                             # the rule of every other report


def test_r3_an_uploaded_report_without_a_folder_gets_one(engine):
    rid = add(engine, report_upload_status="done", library=None, category=None, subcategory=None, category_note=None)
    quality.run_quality(ts.CONFIG, tq.QUALITY, ts.SETTINGS, engine=engine)
    assert get(engine, rid).category is not None


# ======================================================================
# R4: no write lock on every upload request when nothing is stale
# ======================================================================

def count_begins(writer) -> list:
    begins: list[int] = []
    event.listen(writer, "begin", lambda _conn: begins.append(1))
    return begins


def test_r4_the_stale_look_takes_no_write_lock_when_nothing_is_stale(client, mir_db, pdf_dir):
    seed(client, 1)
    begins = count_begins(client.app.state.write_engine)
    routes_uploads._reap_stale(client.app, upload.load_upload_settings())
    assert begins == []


def test_r4_a_stale_report_is_still_given_up(client, mir_db, pdf_dir):
    seed(client, 1, report_upload_status="processing", report_processing_started_at=hours_ago(30))
    routes_uploads._reap_stale(client.app, upload.load_upload_settings())
    row = get_report(client, 1)
    assert row.report_upload_status == "failed" and row.report_error == upload.STALE_MESSAGE
    assert [a for a in rows_about(client, 1) if a.status == "error"]


def test_r4_report_upload_has_stale_is_a_plain_read(client, mir_db, pdf_dir):
    seed(client, 1, report_upload_status="processing", report_processing_started_at=hours_ago(30))
    with Session(client.app.state.engine) as session:
        assert report_upload.has_stale(session, upload.load_upload_settings()) is True


# ======================================================================
# R5: the status write after a child that cannot start waits for a locked database
# ======================================================================

def lock_the_writer(writer, times: int) -> dict:
    """The next `times` transactions on the write engine fail as a locked database (armed by the runner)."""
    state = {"armed": False, "left": times}

    def begin(_conn):
        if state["armed"] and state["left"] > 0:
            state["left"] -= 1
            raise OperationalError("BEGIN IMMEDIATE", {}, sqlite3.OperationalError("database is locked"))
    event.listen(writer, "begin", begin, insert=True)
    return state


def test_r5_a_locked_database_is_waited_for_and_the_upload_is_failed(client, mir_db, pdf_dir, monkeypatch):
    seed(client, 1)
    monkeypatch.setattr(db, "LOCK_WAIT_SECONDS", 0)
    state = lock_the_writer(client.app.state.write_engine, 1)

    def broken(_report_id):
        state["armed"] = True
        raise OSError("cannot start a process")
    client.app.state.report_pdf_runner = broken
    r = upload_pdf(client, 1)
    body = assert_error(r, 500, "start_failed")
    assert body["report_id"] == 1 and state["left"] == 0
    row = get_report(client, 1)
    assert row.report_upload_status == "failed" and row.report_error
    assert [a for a in rows_about(client, 1) if a.status == "error"]


def test_r5_a_database_that_stays_locked_is_logged_and_answered_as_before(client, mir_db, pdf_dir, monkeypatch):
    seed(client, 1)
    monkeypatch.setattr(db, "LOCK_WAIT_SECONDS", 0)
    state = lock_the_writer(client.app.state.write_engine, db.LOCK_TRIES)

    def broken(_report_id):
        state["armed"] = True
        raise OSError("cannot start a process")
    client.app.state.report_pdf_runner = broken
    r = upload_pdf(client, 1)
    body = assert_error(r, 500, "start_failed")
    assert body["report_id"] == 1 and state["left"] == 0
    assert get_report(client, 1).report_upload_status == "processing"     # given up when it counts as stale
    errors = [a for a in rows_about(client, 1) if a.status == "error"]
    assert errors and any("狀態" in (a.error or "") for a in errors)


# ======================================================================
# R6: a report of an excluded domain takes no upload
# ======================================================================

def test_r6_an_excluded_report_is_refused(client, mir_db, pdf_dir):
    seed(client, 1, status="excluded", status_reason="排除網域")
    before = tables(mir_db)
    r = upload_pdf(client, 1)
    assert_error(r, 409, "report_pdf.excluded")
    nothing_kept(client, mir_db, pdf_dir, before)


def test_r6_the_code_is_in_both_catalogs():
    web = Path(__file__).resolve().parents[1] / "web" / "src" / "lib" / "i18n"
    for name in ("zh.ts", "en.ts"):
        assert '"report_pdf.excluded":' in (web / name).read_text(encoding="utf-8"), name


# ======================================================================
# R9: the same PDF again on a report whose upload is done starts no second paid summary
# ======================================================================

def test_r9_the_same_pdf_again_after_it_was_done_is_refused(client, mir_db, pdf_dir):
    seed(client, 1)
    data = good_pdf("done-once")
    assert upload_pdf(client, 1, data).status_code == 202
    set_report(client, 1, report_upload_status="done")
    before = tables(mir_db)
    r = upload_pdf(client, 1, data, "again.pdf")
    assert_error(r, 409, "report_pdf.already_done")
    assert tables(mir_db) == before
    assert client.app.state.report_pdf_runner.calls == [1]                      # no second summary
    assert stored_files(pdf_dir) == [f"{sha_of(data)}.pdf"]                     # the saved file stays


def test_r9_the_same_pdf_after_a_failed_processing_is_accepted(client, mir_db, pdf_dir):
    seed(client, 1)
    data = good_pdf("failed-once")
    assert upload_pdf(client, 1, data).status_code == 202
    set_report(client, 1, report_upload_status="failed", report_error="摘要失敗")
    assert upload_pdf(client, 1, data).status_code == 202
    assert client.app.state.report_pdf_runner.calls == [1, 1]


def test_r9_another_pdf_after_it_was_done_still_replaces_it(client, mir_db, pdf_dir):
    seed(client, 1)
    assert upload_pdf(client, 1, good_pdf("first")).status_code == 202
    set_report(client, 1, report_upload_status="done")
    second = good_pdf("second")
    assert upload_pdf(client, 1, second).status_code == 202
    assert get_report(client, 1).pdf_sha256 == sha_of(second)


def test_r9_the_code_is_in_both_catalogs():
    web = Path(__file__).resolve().parents[1] / "web" / "src" / "lib" / "i18n"
    for name in ("zh.ts", "en.ts"):
        assert '"report_pdf.already_done":' in (web / name).read_text(encoding="utf-8"), name


# ======================================================================
# R10: saved PDFs are readable by the server's own user only
# ======================================================================

def test_r10_the_folder_and_the_file_are_private(pdf_dir, monkeypatch):
    opened, made = [], []
    real_open, real_mkdir = os.open, Path.mkdir

    def spy_open(path, flags, mode=0o777, *args, **kwargs):
        opened.append((str(path), flags, mode))
        return real_open(path, flags, mode, *args, **kwargs)

    def spy_mkdir(self, mode=0o777, parents=False, exist_ok=False):
        made.append((self, mode))
        return real_mkdir(self, mode=mode, parents=parents, exist_ok=exist_ok)
    monkeypatch.setattr(os, "open", spy_open)
    monkeypatch.setattr(Path, "mkdir", spy_mkdir)
    data = good_pdf("private")
    sha = sha_of(data)
    assert fullreport._write_pdf(data, sha) is True
    target = fullreport.pdf_path(sha)
    assert target.read_bytes() == data
    assert [p.name for p in target.parent.iterdir()] == [f"{sha}.pdf"]          # no temporary file left
    assert (target.parent, 0o700) in made
    [(path, flags, mode)] = [x for x in opened if x[0].endswith(".tmp")]
    assert Path(path).parent == target.parent and mode == 0o600
    assert flags & os.O_CREAT and flags & os.O_EXCL and flags & os.O_WRONLY
    if os.name == "posix":
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
        assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700


def test_r10_a_file_that_is_there_already_is_only_marked_as_used(pdf_dir):
    data = good_pdf("twice")
    sha = sha_of(data)
    assert fullreport._write_pdf(data, sha) is True
    assert fullreport._write_pdf(data, sha) is False
    assert fullreport.pdf_path(sha).read_bytes() == data


def test_r10_a_failed_write_leaves_no_temporary_file(pdf_dir, monkeypatch):
    def broken(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", broken)
    data = good_pdf("broken")
    with pytest.raises(OSError):
        fullreport._write_pdf(data, sha_of(data))
    assert list(fullreport.pdf_dir().iterdir()) == []
