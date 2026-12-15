"""Full report, part C: POST /api/reports/{id}/report-pdf (contract section 4; the contract is at the top of
tests/test_full_report_c.py).

The client uploads the PDF it downloaded by hand to the SAME report. A temporary database behind a logged-in client,
MIR_PDF_DIR inside tmp_path, PDFs made in the test. The child process is never started: the runner on app.state only
records the report id (one test puts a fake in place of subprocess.Popen to see how the real runner starts it).
"""

from __future__ import annotations

import dataclasses
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from mir import db, llm
from tests.full_report_b_support import pdf_dir, stored_files  # noqa: F401  (fixture)
from tests.full_report_c_support import (ACCEPT_COLUMNS, NAME_MARK, PDF_BODY, PDF_MARK, PROP_MARK,  # noqa: F401
                                         SUMMARY_COLUMNS, UPLOAD_ROUTE, activity_rows, activity_text, assert_error,
                                         changed_columns, classify, client, curation_row, decide, detail,
                                         get_report, good_pdf, hours_ago, no_real_child, pending_ids, report_count,
                                         report_row, rows_about, saved_pdf_fields, seed, set_report, sha_of, tables,
                                         upload_pdf, utcnow)
from tests.i18n_codes import CODE_PATTERN
from tests.test_curate_api import CSRF, account, add_report, make_client, mir_db  # noqa: F401
from tests.test_upload_api import add_upload_row
from tests.upload_support import Recorder, ai_ready, make_docx, make_pdf  # noqa: F401

MIB = 1024 * 1024
BOUNDARY = "mirTestBoundary7f3a"
MULTIPART = {"content-type": f"multipart/form-data; boundary={BOUNDARY}"}
SECRET = f"Confidential {PROP_MARK}"
PAGE_TEXT = "Page text about industrial Ethernet. " * 3


def url_of(rid: int | str = 1) -> str:
    return f"/api/reports/{rid}/report-pdf"


def file_part_start(filename: str = "report.pdf", name: str = "file") -> bytes:
    return (f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            "Content-Type: application/pdf\r\n\r\n").encode()


def end_part() -> bytes:
    return f"\r\n--{BOUNDARY}--\r\n".encode()


def use_all_the_budget(client) -> None:
    with Session(client.app.state.engine) as session, session.begin():
        session.add(db.ActivityLog(step="summarize", source="claude-sonnet-5-5", cost_usd=500.0))


def free_the_budget(client) -> None:
    with Session(client.app.state.engine) as session, session.begin():
        session.query(db.ActivityLog).filter(db.ActivityLog.cost_usd >= 500.0).delete()


def nothing_kept(client, mir_db, folder, before: dict) -> None:
    """A refused upload: no file, no changed row, no child process."""
    assert stored_files(folder) == []
    assert tables(mir_db) == before
    assert client.app.state.report_pdf_runner.calls == [] and client.app.state.upload_runner.calls == []


@pytest.fixture
def ready(client, mir_db, pdf_dir):
    """Report 1 is waiting for download; returns the tables as they are before the request."""
    seed(client, 1)
    return tables(mir_db)


# ======================================================================
# FG-10: an accepted upload
# ======================================================================

def test_fg10_an_upload_to_a_waiting_report_is_accepted(client, ready):
    r = upload_pdf(client, 1)
    assert r.status_code == 202, r.text
    assert r.json() == {"id": 1, "report_upload_status": "processing"}
    assert client.app.state.report_pdf_runner.calls == [1]         # the child process for THIS report
    assert client.app.state.upload_runner.calls == []              # not the s20 one


def test_fg10_the_file_is_kept_under_the_sha256_of_its_content(client, ready, pdf_dir):
    data = good_pdf("kept")
    assert not pdf_dir.exists()                                    # the folder is made when it is first needed
    assert upload_pdf(client, 1, data, "My Report (final).pdf").status_code == 202
    assert stored_files(pdf_dir) == [f"{sha_of(data)}.pdf"]
    assert (pdf_dir / f"{sha_of(data)}.pdf").read_bytes() == data
    assert [p.name for p in pdf_dir.iterdir()] == [f"{sha_of(data)}.pdf"]      # no temporary file left behind


def test_fg10_exactly_the_listed_columns_are_written(client, ready, mir_db):
    data = good_pdf("columns", pages=2)
    before = report_row(mir_db, 1)
    started = utcnow()
    assert upload_pdf(client, 1, data).status_code == 202
    after = report_row(mir_db, 1)
    changed = changed_columns(before, after) - {"updated_at"}      # the row's own "last written" time
    assert changed <= ACCEPT_COLUMNS, sorted(changed - ACCEPT_COLUMNS)
    assert changed >= ACCEPT_COLUMNS - {"pdf_url", "report_error"}             # those two were already empty
    r = get_report(client, 1)
    assert (r.pdf_sha256, r.pdf_bytes, r.pdf_pages, r.pdf_source, r.pdf_url) == (sha_of(data), len(data), 2,
                                                                                "upload", None)
    assert r.report_error is None and r.report_upload_status == "processing"
    assert PDF_MARK in r.report_text and "variant columns" in r.report_text
    for moment in (r.pdf_fetched_at, r.report_processing_started_at):
        assert moment is not None and abs((moment.replace(tzinfo=None) - started).total_seconds()) < 600   # UTC, now


def test_fg10_the_summary_is_not_touched_while_the_pdf_is_processed(client, ready, mir_db):
    before = report_row(mir_db, 1)
    assert upload_pdf(client, 1).status_code == 202
    after = report_row(mir_db, 1)
    assert {name: after[name] for name in SUMMARY_COLUMNS} == {name: before[name] for name in SUMMARY_COLUMNS}
    body = detail(client, 1)
    assert body["summary"] == "Summary 1" and body["summary_source"] == "web_intro"    # still the page's summary
    assert body["report_upload_status"] == "processing" and body["report_upload_error"] is None
    assert body["has_pdf"] is True and body["registration_obtained"] is True
    assert body["download_pending"] is False and pending_ids(client) == []


def test_fg10_no_report_is_created_and_the_clients_choices_stay(client, mir_db, pdf_dir):
    seed(client, 1)
    add_report(client, 2, content_type="news")
    assert classify(client, {"category": "Technology", "skip_download": True}).status_code == 200
    assert decide(client, "adopted").status_code == 200
    before = tables(mir_db)
    assert upload_pdf(client, 1).status_code == 202
    after = tables(mir_db)
    assert report_count(client) == 2 and [row[0] for row in after["reports"]] == [1, 2]
    assert after["report_curation"] == before["report_curation"]
    assert after["curation_history"] == before["curation_history"]
    assert after["reports"][1] == before["reports"][1]                       # the other report: untouched


def test_fg10_an_activity_row_records_the_upload(client, ready):
    assert upload_pdf(client, 1, good_pdf("logged"), f"{NAME_MARK}.pdf").status_code == 202
    rows = rows_about(client, 1)
    assert rows and all(row.status == "ok" for row in rows)
    text = activity_text(client)
    assert NAME_MARK not in text and PDF_MARK not in text          # neither the file name nor the text of the file


def test_fg11_the_report_stays_a_public_source_report(client, ready, mir_db):
    before = report_row(mir_db, 1)
    assert upload_pdf(client, 1).status_code == 202
    after = report_row(mir_db, 1)
    for name in ("source_type", "library", "category", "subcategory", "internal_only", "report_access", "url",
                 "final_url", "title", "content_type", "license_scope", "sharepoint_url", "upload_status",
                 "extracted_text", "relevance_level", "access_evidence", "form_page_url", "form_fields"):
        assert after[name] == before[name], name
    body = detail(client, 1)
    assert body["source_type"] != "upload" and body["library"] == "Public source"
    assert body["report_access"] == "form_required" and body["url"] == "https://example.com/r1"
    assert body["registration_obtained"] is True and body["pdf_source"] == "upload" and body["pdf_url"] is None


@pytest.mark.parametrize("access", ["failed", "unknown", "paid", "free", None])
def test_fg13_any_full_report_can_get_a_pdf_by_hand(client, mir_db, pdf_dir, access):
    seed(client, 1, report_access=access, report_error="HTTP 404；連結不是 PDF" if access == "failed" else None,
         access_evidence="取得失敗：HTTP 404" if access == "failed" else None)
    r = upload_pdf(client, 1)
    assert r.status_code == 202, r.text
    row = get_report(client, 1)
    assert row.report_access == access                             # the automatic value is not rewritten
    assert row.report_error is None and row.pdf_source == "upload" and row.report_upload_status == "processing"
    assert client.app.state.report_pdf_runner.calls == [1]


def test_fg13_a_report_typed_full_report_by_hand_can_get_one_too(client, mir_db, pdf_dir):
    add_report(client, 1, content_type="news")
    assert classify(client, {"content_type": "full_report"}).status_code == 200
    assert upload_pdf(client, 1).status_code == 202
    assert get_report(client, 1).content_type == "news"            # the automatic type is not rewritten either


def test_fg13_a_marked_or_rejected_report_can_still_get_one(client, mir_db, pdf_dir):
    seed(client, 1)
    seed(client, 2)
    assert classify(client, {"skip_download": True}, 1).status_code == 200
    assert decide(client, "rejected", 2).status_code == 200
    assert upload_pdf(client, 1, good_pdf("one")).status_code == 202
    set_report(client, 1, report_upload_status="done")
    assert upload_pdf(client, 2, good_pdf("two")).status_code == 202
    assert curation_row(client, 1).skip_download is True and curation_row(client, 2).decision == "rejected"


def test_fg10_an_upper_case_extension_is_fine(client, ready):
    assert upload_pdf(client, 1, filename="REPORT.PDF").status_code == 202


def test_fg10_the_same_origin_header_is_fine(client, ready):
    assert upload_pdf(client, 1, headers={**CSRF, "Origin": "http://testserver"}).status_code == 202


def test_fg10_a_body_sent_in_chunks_is_accepted(client, ready, pdf_dir):
    data = good_pdf("chunked")
    r = client.post(url_of(1), content=iter([file_part_start(), data, end_part()]), headers={**CSRF, **MULTIPART})
    assert r.status_code == 202, r.text
    assert stored_files(pdf_dir) == [f"{sha_of(data)}.pdf"]


ODD_NAMES = ["../../etc/evil.pdf", "..\\..\\windows\\evil.pdf", "C:\\temp\\evil.pdf", "/etc/passwd.pdf", "con.pdf",
             ("x" * 400) + ".pdf", "a\x07b.pdf", "evil.pdf\r\nSet-Cookie: a=b", "%2e%2e%2fevil.pdf",
             "0" * 64 + ".pdf"]


@pytest.mark.parametrize("name", ODD_NAMES, ids=[str(i) for i in range(len(ODD_NAMES))])
def test_fg10_the_name_the_browser_sent_never_reaches_the_disk(client, ready, pdf_dir, tmp_path, name):
    data = good_pdf("odd-name")
    r = upload_pdf(client, 1, data, name)
    assert r.status_code in (202, 422), r.text[:200]
    assert stored_files(pdf_dir) == ([f"{sha_of(data)}.pdf"] if r.status_code == 202 else [])
    for word in ("evil", "passwd", "con.pdf"):
        assert not [p for p in tmp_path.rglob("*") if word in p.name.lower()], word
    assert "set-cookie" not in {k.lower() for k in r.headers} or "a=b" not in r.headers.get("set-cookie", "")
    text = activity_text(client) + r.text
    assert "../" not in text and "..\\" not in text and "\x07" not in text


def test_fg10_the_real_runner_starts_the_child_process_for_this_report(make_client, mir_db, pdf_dir, monkeypatch):
    started, waited = [], threading.Event()
    real = subprocess.Popen

    class FakeProc:
        pid = 4321

        def wait(self, *_a, **_k):
            waited.set()
            return 0

    def fake_popen(args, *a, **kw):
        if "process-report-pdf" not in [str(x) for x in args]:
            return real(args, *a, **kw)
        started.append((list(args), kw))
        return FakeProc()
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    c = make_client()                                              # the runner the application starts with
    seed(c, 7)
    r = upload_pdf(c, 7)
    assert r.status_code == 202, r.text
    [(args, kw)] = started
    assert args == [sys.executable, "-m", "mir", "process-report-pdf", "--id", "7"]
    database = kw["env"]["DATABASE_URL"]
    assert database.startswith("sqlite:///") and Path(database.removeprefix("sqlite:///")).resolve() == mir_db.resolve()
    assert kw["stdin"] == subprocess.DEVNULL and kw["stderr"] == subprocess.STDOUT
    assert Path(kw["stdout"].name).resolve().parent == mir_db.resolve().parent        # a log next to the database
    assert waited.wait(5)                                          # someone waits for the child: no zombie


def test_fg23_a_child_that_cannot_start_is_a_failed_upload(client, ready, pdf_dir, capsys):
    def broken(_report_id):
        raise OSError("cannot start a process")
    client.app.state.report_pdf_runner = broken
    data = good_pdf("no-child")
    r = upload_pdf(client, 1, data)
    body = assert_error(r, 500, "start_failed")
    assert body["report_id"] == 1
    row = get_report(client, 1)
    assert row.report_upload_status == "failed" and row.report_error
    assert row.pdf_sha256 == sha_of(data) and stored_files(pdf_dir) == [f"{sha_of(data)}.pdf"]    # the file stays
    assert row.summary == "Summary 1"
    errors = [a for a in rows_about(client, 1) if a.status == "error"]
    assert len(errors) == 1 and errors[0].error
    shown = detail(client, 1)
    assert shown["report_upload_status"] == "failed" and shown["report_upload_error"] == row.report_error
    # it does not block the next upload
    client.app.state.report_pdf_runner = Recorder()
    assert upload_pdf(client, 1, data).status_code == 202


# ======================================================================
# FG-14: a second PDF replaces the first
# ======================================================================

def test_fg14_another_pdf_replaces_the_one_that_was_saved(client, mir_db, pdf_dir):
    old, new = good_pdf("old"), good_pdf("new", pages=3)
    seed(client, 1, **saved_pdf_fields(pdf_dir, old), report_access="free", summary_basis="report_pdf",
         report_text_used_chars=len(PDF_BODY))
    assert upload_pdf(client, 1, new).status_code == 202
    row = get_report(client, 1)
    assert (row.pdf_sha256, row.pdf_bytes, row.pdf_pages, row.pdf_source, row.pdf_url) == (sha_of(new), len(new), 3,
                                                                                         "upload", None)
    assert "variant new" in row.report_text and "variant old" not in row.report_text
    assert (pdf_dir / f"{sha_of(new)}.pdf").read_bytes() == new
    assert row.report_upload_status == "processing" and row.summary == "Summary 1"    # the old summary, for now
    assert client.app.state.report_pdf_runner.calls == [1]


def test_fg14_an_uploaded_pdf_can_be_replaced_by_another_upload(client, mir_db, pdf_dir):
    first, second = good_pdf("first"), good_pdf("second")
    seed(client, 1)
    assert upload_pdf(client, 1, first).status_code == 202
    set_report(client, 1, report_upload_status="done")
    assert upload_pdf(client, 1, second).status_code == 202
    assert get_report(client, 1).pdf_sha256 == sha_of(second)
    assert client.app.state.report_pdf_runner.calls == [1, 1] and report_count(client) == 1


def test_fg14_a_file_another_report_still_uses_is_not_removed(client, mir_db, pdf_dir):
    shared, new = good_pdf("shared"), good_pdf("mine")
    seed(client, 1, **saved_pdf_fields(pdf_dir, shared), report_access="free")
    seed(client, 2, **saved_pdf_fields(pdf_dir, shared), report_access="free")
    assert upload_pdf(client, 1, new).status_code == 202
    assert (pdf_dir / f"{sha_of(shared)}.pdf").read_bytes() == shared
    kept = client.get("/api/reports/2/pdf")
    assert kept.status_code == 200 and kept.content == shared
    assert get_report(client, 2).pdf_sha256 == sha_of(shared)


def test_fg14_the_same_pdf_again_on_the_same_report_is_accepted(client, ready, pdf_dir):
    data = good_pdf("again")
    assert upload_pdf(client, 1, data).status_code == 202
    set_report(client, 1, report_upload_status="failed", report_error="摘要失敗")
    r = upload_pdf(client, 1, data, "other-name.pdf")
    assert r.status_code == 202, r.text
    row = get_report(client, 1)
    assert row.pdf_sha256 == sha_of(data) and row.report_upload_status == "processing" and row.report_error is None
    assert stored_files(pdf_dir) == [f"{sha_of(data)}.pdf"]
    assert (pdf_dir / f"{sha_of(data)}.pdf").read_bytes() == data
    assert client.app.state.report_pdf_runner.calls == [1, 1]


# ======================================================================
# FG-24: login, the site's header, the address
# ======================================================================

def test_fg24_without_a_login_the_upload_is_refused(make_client, mir_db, pdf_dir):
    anonymous = make_client(log_in=False)
    anonymous.app.state.report_pdf_runner = Recorder()
    anonymous.app.state.upload_runner = Recorder()
    seed(anonymous, 1)
    before = tables(mir_db)
    for headers in (CSRF, {}, {**CSRF, "Origin": "https://evil.example"}):
        for rid in (1, 999, 2 ** 63, "abc"):
            r = upload_pdf(anonymous, rid, headers=headers)
            assert r.status_code == 401, (headers, rid)
            assert r.json() == {"detail": "請先登入", "code": "auth.not_logged_in"}
    assert anonymous.post(url_of(1), json={}, headers=CSRF).status_code == 401
    nothing_kept(anonymous, mir_db, pdf_dir, before)


def test_fg24_a_login_that_was_ended_cannot_upload(client, ready, mir_db, pdf_dir):
    assert client.post("/api/auth/logout", json={}).status_code == 204
    assert upload_pdf(client, 1).status_code == 401
    nothing_kept(client, mir_db, pdf_dir, ready)


@pytest.mark.parametrize("headers, code", [
    ({}, "request.missing_csrf"), ({"X-MIR-Request": "0"}, "request.missing_csrf"),
    ({"Origin": "http://testserver"}, "request.missing_csrf"),
    ({"Origin": "https://evil.example"}, None),
    ({**CSRF, "Origin": "https://evil.example"}, "request.bad_origin"),
    ({**CSRF, "Origin": "http://testserver:9999"}, "request.bad_origin"),
    ({**CSRF, "Referer": "https://evil.example/x"}, "request.bad_origin"),
    ({**CSRF, "Origin": "null"}, "request.bad_origin")])
def test_fg24_a_request_that_does_not_come_from_the_site_is_refused(client, ready, mir_db, pdf_dir, headers, code):
    r = upload_pdf(client, 1, headers=headers)
    assert r.status_code == 403, r.text
    assert code is None or r.json()["code"] == code
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg24_the_forwarded_host_header_is_not_believed(client, ready, mir_db, pdf_dir):
    r = upload_pdf(client, 1, headers={**CSRF, "Origin": "https://evil.example", "X-Forwarded-Host": "evil.example"})
    assert r.status_code == 403
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg24_the_site_header_is_checked_before_the_report_number(client, ready):
    for rid in ("abc", 2 ** 63, 999):
        assert upload_pdf(client, rid, headers={}).status_code == 403, rid


@pytest.mark.parametrize("rid", ["abc", "1.5", str(2 ** 63), "9" * 40, "1e3", "0x10"])
def test_fg24_a_bad_report_number_is_refused(client, ready, mir_db, pdf_dir, rid):
    r = upload_pdf(client, rid)
    assert_error(r, 422, "request.invalid")
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg24_a_bad_report_number_is_refused_before_the_body_is_looked_at(client, ready):
    assert_error(client.post(url_of(2 ** 63), json={}, headers=CSRF), 422, "request.invalid")


@pytest.mark.parametrize("rid", [999, 2, 0, -1, 2 ** 63 - 1, -(2 ** 70)])
def test_fg20_a_report_that_does_not_exist_is_not_found(client, ready, mir_db, pdf_dir, rid):
    r = upload_pdf(client, rid)
    assert r.status_code == 404, r.text
    assert r.json() == {"detail": "找不到這篇報告", "code": "report.not_found"}
    nothing_kept(client, mir_db, pdf_dir, ready)
    assert report_count(client) == 1                               # an upload never creates the report


@pytest.mark.parametrize("method", ["GET", "PUT", "PATCH", "DELETE"])
def test_fg24_the_address_only_takes_post(client, ready, mir_db, pdf_dir, method):
    r = client.request(method, url_of(1), headers=CSRF)
    assert r.status_code == 405, r.text
    nothing_kept(client, mir_db, pdf_dir, ready)


@pytest.mark.parametrize("address", ["/api/reports/1/report-pdf/", "/api/reports/1/report-pdf//",
                                     "/api/reports/1/report-pdf/x", "/api/reports/1/REPORT-PDF",
                                     "/api/reports/1/report_pdf", "/api/reports/1/report-pdf.pdf"])
def test_fg24_only_the_exact_address_answers(client, ready, mir_db, pdf_dir, address):
    r = client.post(address, files={"file": ("report.pdf", good_pdf(), "application/pdf")}, headers=CSRF,
                    follow_redirects=False)
    assert r.status_code == 404, f"{address} -> {r.status_code}"
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg24_the_route_is_one_write_route_that_takes_post_only(client):
    routes = [r for r in client.app.routes if isinstance(r, APIRoute) and r.path == UPLOAD_ROUTE]
    assert len(routes) == 1 and routes[0].methods == {"POST"}
    not_json = {r.path for r in client.app.routes if isinstance(r, APIRoute) and "POST" in r.methods
                and not r.path.startswith("/api/auth/")}
    assert not_json == {"/api/uploads", UPLOAD_ROUTE}              # the two multipart routes; everything else is PUT


# ======================================================================
# a request that is not a form with a file
# ======================================================================

@pytest.mark.parametrize("kwargs", [
    {"json": {"file": "report.pdf"}},
    {"content": good_pdf("raw"), "headers": {"content-type": "application/pdf"}},
    {"data": {"file": "report.pdf"}},
    {"content": b"file=report.pdf", "headers": {"content-type": "text/plain"}},
    {"content": good_pdf("no-type")},
    {}], ids=["json", "raw pdf", "urlencoded", "text", "no content type", "no body"])
def test_fg16_a_request_that_is_not_multipart_is_refused(client, ready, mir_db, pdf_dir, kwargs):
    kwargs = dict(kwargs)
    headers = {**CSRF, **kwargs.pop("headers", {})}
    r = client.post(url_of(1), headers=headers, **kwargs)
    assert r.status_code == 415, r.text
    body = r.json()
    assert isinstance(body["detail"], str) and body["detail"].strip() and CODE_PATTERN.match(body["code"]), body
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg16_not_multipart_is_said_before_the_report_is_looked_up(client, ready):
    assert client.post(url_of(999), json={}, headers=CSRF).status_code == 415
    add_report(client, 2, content_type="news")
    assert client.post(url_of(2), json={}, headers=CSRF).status_code == 415


@pytest.mark.parametrize("field", ["document", "pdf", "File", "files"])
def test_fg16_a_form_without_a_part_named_file_is_refused(client, ready, mir_db, pdf_dir, field):
    assert_error(upload_pdf(client, 1, field=field), 422, "missing_field")
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg16_a_text_field_named_file_is_not_a_file(client, ready, mir_db, pdf_dir):
    body = (f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="file"\r\n\r\n%PDF-1.4 text\r\n'
            f"--{BOUNDARY}--\r\n").encode()
    assert_error(client.post(url_of(1), content=body, headers={**CSRF, **MULTIPART}), 422, "missing_field")
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg16_two_files_in_one_request_are_refused(client, ready, mir_db, pdf_dir):
    body = (file_part_start() + good_pdf("one") + b"\r\n" + file_part_start("two.pdf") + good_pdf("two") + end_part())
    r = client.post(url_of(1), content=body, headers={**CSRF, **MULTIPART})
    assert r.status_code in (400, 422), r.text
    assert CODE_PATTERN.match(r.json()["code"])
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg16_a_broken_form_is_refused(client, ready, mir_db, pdf_dir):
    r = client.post(url_of(1), content=b"this is not a multipart body", headers={**CSRF, **MULTIPART})
    assert r.status_code in (400, 422), r.text
    assert CODE_PATTERN.match(r.json()["code"])
    nothing_kept(client, mir_db, pdf_dir, ready)


# ======================================================================
# FG-18: too large
# ======================================================================

def test_fg18_a_file_over_the_size_limit_is_refused(client, ready, mir_db, pdf_dir):
    """Over max_file_mb (75) but inside the room the form is given on top of it."""
    body = assert_error(upload_pdf(client, 1, b"%PDF-1.4\n" + bytes(76 * MIB)), 413, "too_large")
    assert "75" in body["detail"] and body["params"] == {"max_mb": 75}
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg18_a_declared_length_over_the_limit_is_refused_even_for_a_missing_report(client, ready, mir_db, pdf_dir):
    huge = b"%PDF-1.4\n" + bytes(78 * MIB)
    assert_error(upload_pdf(client, 1, huge), 413, "too_large")
    assert_error(upload_pdf(client, 999, huge), 413, "too_large")              # the size is checked first
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg18_a_body_in_chunks_over_the_limit_is_refused(client, ready, mir_db, pdf_dir):
    chunk = bytes(MIB)

    def parts():
        yield file_part_start()
        for _ in range(80):                                        # 80 MiB offered, nothing declares a length
            yield chunk
    r = client.post(url_of(1), content=parts(), headers={**CSRF, **MULTIPART})
    assert_error(r, 413, "too_large")
    nothing_kept(client, mir_db, pdf_dir, ready)


# ======================================================================
# FG-20: only a Full Report that is not an internal purchase
# ======================================================================

@pytest.mark.parametrize("kind", ["news", "short_article", None])
def test_fg20_a_report_of_another_type_is_refused(client, mir_db, pdf_dir, kind):
    add_report(client, 1, content_type=kind, report_access="form_required")
    before = tables(mir_db)
    assert_error(upload_pdf(client, 1), 422, "report_pdf.not_full_report")
    nothing_kept(client, mir_db, pdf_dir, before)


def test_fg20_the_type_the_client_chose_is_the_one_that_counts(client, mir_db, pdf_dir):
    seed(client, 1)                                                # the AI said Full Report, the client says News
    assert classify(client, {"content_type": "news"}).status_code == 200
    before = tables(mir_db)
    assert_error(upload_pdf(client, 1), 422, "report_pdf.not_full_report")
    nothing_kept(client, mir_db, pdf_dir, before)
    assert classify(client, {"content_type": None}).status_code == 200
    assert upload_pdf(client, 1).status_code == 202


@pytest.mark.parametrize("kind", ["full_report", None, "news"])
def test_fg20_an_internal_purchase_is_refused(client, mir_db, pdf_dir, kind):
    add_report(client, 1, url="upload://" + "0" * 64, source_type="upload", internal_only=True,
               library="Internal Insight", upload_status="done", content_type=kind)
    before = tables(mir_db)
    assert_error(upload_pdf(client, 1), 409, "report_pdf.internal_report")
    nothing_kept(client, mir_db, pdf_dir, before)


def test_fg20_an_internal_purchase_typed_full_report_by_hand_is_still_refused(client, mir_db, pdf_dir):
    add_report(client, 1, url="upload://" + "1" * 64, source_type="upload", internal_only=True,
               library="Internal Insight", upload_status="done")
    assert classify(client, {"content_type": "full_report"}).status_code == 200
    before = tables(mir_db)
    assert_error(upload_pdf(client, 1), 409, "report_pdf.internal_report")
    nothing_kept(client, mir_db, pdf_dir, before)


# ======================================================================
# FG-21: another upload is being processed
# ======================================================================

def test_fg21_while_another_report_is_processed_the_upload_waits(client, ready, mir_db, pdf_dir):
    seed(client, 2, report_upload_status="processing", report_processing_started_at=hours_ago(0.5))
    before = tables(mir_db)
    body = assert_error(upload_pdf(client, 1), 409, "busy")
    assert "上一份還在處理" in body["detail"]
    nothing_kept(client, mir_db, pdf_dir, before)
    assert get_report(client, 2).report_upload_status == "processing"          # not old enough to be given up


def test_fg21_the_report_itself_being_processed_is_busy_too(client, ready, pdf_dir):
    first = good_pdf("first")
    assert upload_pdf(client, 1, first).status_code == 202
    assert_error(upload_pdf(client, 1, good_pdf("second")), 409, "busy")
    assert_error(upload_pdf(client, 1, first), 409, "busy")
    assert get_report(client, 1).pdf_sha256 == sha_of(first) and stored_files(pdf_dir) == [f"{sha_of(first)}.pdf"]
    assert client.app.state.report_pdf_runner.calls == [1]


def test_fg21_an_internal_upload_being_processed_is_busy_too(client, ready, mir_db, pdf_dir):
    add_upload_row(client, 50, status="processing", when=utcnow(), processing_started_at=hours_ago(0.2))
    before = tables(mir_db)
    assert_error(upload_pdf(client, 1), 409, "busy")
    nothing_kept(client, mir_db, pdf_dir, before)


@pytest.mark.parametrize("status", ["done", "failed"])
def test_fg21_a_finished_upload_does_not_block(client, ready, pdf_dir, status):
    seed(client, 2, **saved_pdf_fields(pdf_dir, good_pdf("other"), source="upload"), report_upload_status=status,
         report_error="x" if status == "failed" else None)
    add_upload_row(client, 50, status=status)
    assert upload_pdf(client, 1).status_code == 202


def test_fg21_a_processing_report_whose_child_died_long_ago_is_given_up(client, ready):
    seed(client, 2, report_upload_status="processing", report_processing_started_at=hours_ago(3))
    assert upload_pdf(client, 1).status_code == 202               # config/upload.toml: stale after 2 hours
    stale = get_report(client, 2)
    assert stale.report_upload_status == "failed" and stale.report_error
    errors = [a for a in rows_about(client, 2) if a.status == "error"]
    assert len(errors) == 1 and errors[0].error
    assert detail(client, 2)["report_upload_error"] == stale.report_error


def test_fg21_a_stale_report_can_be_uploaded_to_again(client, mir_db, pdf_dir):
    seed(client, 1, report_upload_status="processing", report_processing_started_at=hours_ago(5))
    assert upload_pdf(client, 1).status_code == 202
    row = get_report(client, 1)
    assert row.report_upload_status == "processing" and row.report_error is None
    assert (utcnow() - row.report_processing_started_at.replace(tzinfo=None)).total_seconds() < 600


def test_fg21_starting_the_api_gives_up_a_stale_report(make_client, mir_db, pdf_dir):
    first = make_client()
    seed(first, 1, report_upload_status="processing", report_processing_started_at=hours_ago(3))
    seed(first, 2, report_upload_status="processing", report_processing_started_at=hours_ago(0.5))
    second = make_client()                                         # the server starts again
    old, fresh = get_report(second, 1), get_report(second, 2)
    assert old.report_upload_status == "failed" and old.report_error
    assert fresh.report_upload_status == "processing"
    assert [a.status for a in rows_about(second, 1)] == ["error"]


# ======================================================================
# FG-22 and the AI key
# ======================================================================

def test_fg22_at_the_monthly_cap_the_upload_is_refused_and_no_file_is_kept(client, ready, mir_db, pdf_dir):
    use_all_the_budget(client)
    body = assert_error(upload_pdf(client, 1), 429, "monthly_budget")
    assert "上限" in body["detail"] and set(body["params"]) == {"spent_usd", "limit_usd"}
    nothing_kept(client, mir_db, pdf_dir, ready)
    free_the_budget(client)
    assert upload_pdf(client, 1).status_code == 202               # the same file, once the cap allows it


def test_fg22_a_cap_of_zero_stops_every_upload(client, ready, mir_db, pdf_dir):
    from datetime import datetime

    with Session(client.app.state.engine) as session, session.begin():
        session.add(db.AppSetting(key=db.RUN_SETTINGS_KEY, value={"monthly_ai_budget_usd": 0},
                                  updated_at=datetime(2026, 12, 1)))
    before = tables(mir_db)
    assert_error(upload_pdf(client, 1), 429, "monthly_budget")
    assert stored_files(pdf_dir) == [] and tables(mir_db)["reports"] == before["reports"]


def test_fg22_without_an_ai_key_the_upload_is_refused(client, ready, mir_db, pdf_dir, monkeypatch):
    monkeypatch.setattr(llm, "has_api_key", lambda: False)
    body = assert_error(upload_pdf(client, 1), 501, "no_ai_key")
    assert "AI key" in body["detail"]
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg22_the_fake_ai_of_the_end_to_end_tests_counts_as_a_key(client, ready, monkeypatch):
    """MIR_FAKE_AI=1 (temporary database, no real key): the same gate as on POST /api/uploads."""
    monkeypatch.setattr(llm, "has_api_key", lambda: False)
    monkeypatch.setenv("MIR_FAKE_AI", "1")
    monkeypatch.delenv("MIR_WEB_DIST", raising=False)
    assert upload_pdf(client, 1).status_code == 202


# ======================================================================
# the order of the checks: the earlier one answers
# ======================================================================

def test_fg24_the_order_of_the_checks_about_the_report_and_the_server(client, mir_db, pdf_dir, monkeypatch):
    seed(client, 1)
    add_report(client, 2, content_type="news")
    add_report(client, 3, url="upload://" + "3" * 64, source_type="upload", internal_only=True,
               library="Internal Insight", upload_status="done", content_type="news")
    seed(client, 4, report_upload_status="processing", report_processing_started_at=hours_ago(0.2))
    use_all_the_budget(client)
    monkeypatch.setattr(llm, "has_api_key", lambda: False)
    bad = make_docx()                                              # a file that fails the file checks as well
    # everything is wrong at once: the report is looked at first
    assert_error(upload_pdf(client, 999, bad, "Confidential.docx"), 404, "report.not_found")
    assert_error(upload_pdf(client, 3, bad, "Confidential.docx"), 409, "report_pdf.internal_report")
    assert_error(upload_pdf(client, 2, bad, "Confidential.docx"), 422, "report_pdf.not_full_report")
    # then: is another upload running
    assert_error(upload_pdf(client, 1, bad, "Confidential.docx"), 409, "busy")
    set_report(client, 4, report_upload_status="done")
    # then: can the server process it
    assert_error(upload_pdf(client, 1, bad, "Confidential.docx"), 501, "no_ai_key")
    monkeypatch.setattr(llm, "has_api_key", lambda: True)
    assert_error(upload_pdf(client, 1, bad, "Confidential.docx"), 429, "monthly_budget")
    free_the_budget(client)
    # and only then the file
    assert_error(upload_pdf(client, 1, bad, "Confidential.docx"), 422, "unsupported_type")
    assert stored_files(pdf_dir) == [] and client.app.state.report_pdf_runner.calls == []


def test_fg16_the_order_of_the_file_checks(client, ready, mir_db, pdf_dir):
    junk = b"MZ\x90\x00 not a pdf at all " * 40
    assert_error(upload_pdf(client, 1, junk, "Confidential.txt"), 422, "unsupported_type")     # extension first
    assert_error(upload_pdf(client, 1, junk, "Confidential.pdf"), 422, "type_mismatch")        # then the content
    assert_error(upload_pdf(client, 1, make_pdf(pages=301, text=PAGE_TEXT), "機密.pdf"), 422, "confidential_filename")
    assert_error(upload_pdf(client, 1, make_pdf(encrypt=True), "Confidential.pdf"), 422, "confidential_filename")
    for data in (make_pdf(pages=301, text=PAGE_TEXT, info={"Subject": SECRET}),
                 make_pdf(image_only=True, info={"Title": SECRET})):
        assert_error(upload_pdf(client, 1, data, "plain.pdf"), 422, "confidential_property")    # before the structure
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg19_the_file_checks_come_before_the_duplicate_check(client, ready, mir_db, pdf_dir):
    shared = make_pdf(text=PDF_BODY, info={"Subject": SECRET})
    seed(client, 2, **saved_pdf_fields(pdf_dir, shared), report_access="free")
    before = tables(mir_db)
    assert_error(upload_pdf(client, 1, shared, "plain.pdf"), 422, "confidential_property")
    assert_error(upload_pdf(client, 1, good_pdf("x"), "機密.pdf"), 422, "confidential_filename")
    assert tables(mir_db) == before and stored_files(pdf_dir) == [f"{sha_of(shared)}.pdf"]


# ======================================================================
# FG-15: Confidential
# ======================================================================

CONFIDENTIAL_NAMES = ["Q3 Confidential Report.pdf", "q3-CONFIDENTIAL.pdf", "2027 市場分析（機密）.pdf", "極機密_競品.pdf",
                      "x cOnFiDeNtIaL.pdf", f"{NAME_MARK}-機密.pdf"]


@pytest.mark.parametrize("name", CONFIDENTIAL_NAMES)
def test_fg15_a_confidential_file_name_is_refused(client, ready, mir_db, pdf_dir, name):
    body = assert_error(upload_pdf(client, 1, good_pdf("named"), name), 422, "confidential_filename")
    assert "檔名" in body["detail"] and name not in body["detail"] and NAME_MARK not in str(body)
    nothing_kept(client, mir_db, pdf_dir, ready)


@pytest.mark.parametrize("field", ["Subject", "Title", "Keywords"])
@pytest.mark.parametrize("value", [SECRET, f"company CONFIDENTIAL {PROP_MARK}", f"{PROP_MARK} (confidential)"])
def test_fg15_a_confidential_pdf_property_is_refused(client, ready, mir_db, pdf_dir, field, value):
    data = make_pdf(text=PDF_BODY, info={field: value})
    body = assert_error(upload_pdf(client, 1, data, "normal-name.pdf"), 422, "confidential_property")
    assert PROP_MARK not in str(body)
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg15_nothing_of_a_refused_file_is_in_the_log(client, ready, mir_db, pdf_dir):
    name = f"{NAME_MARK} Confidential.pdf"
    assert_error(upload_pdf(client, 1, good_pdf("secret-name"), name), 422, "confidential_filename")
    assert_error(upload_pdf(client, 1, make_pdf(text=PDF_BODY, info={"Subject": SECRET}), "plain-name.pdf"), 422,
                 "confidential_property")
    refused = [row for row in activity_rows(client) if "標示機密" in (row.reason or "")]
    assert len(refused) == 2                                       # shown on the dashboard, never silent
    text = activity_text(client)
    for secret in (NAME_MARK, PROP_MARK, PDF_MARK, "plain-name.pdf", "Confidential"):
        assert secret not in text, secret
    nothing_kept(client, mir_db, pdf_dir, ready)
    assert detail(client, 1)["download_pending"] is True and detail(client, 1)["report_upload_status"] is None


def test_fg15_a_word_that_only_looks_similar_is_fine(client, ready):
    assert upload_pdf(client, 1, filename="confident-market-outlook.pdf").status_code == 202


def test_fg15_the_text_of_the_report_is_not_what_is_checked(client, ready):
    data = make_pdf(text="Confidential - licensed to Example Corp. " + PDF_BODY, info={"Title": "Market outlook"})
    assert upload_pdf(client, 1, data, "outlook.pdf").status_code == 202


# ======================================================================
# FG-16: not a PDF
# ======================================================================

@pytest.mark.parametrize("name", ["report.docx", "report.pptx", "report.xlsx", "notes.txt", "noextension",
                                  "report.pdf.exe", "report.pdf.docx", "report.zip", "report.PDFX"])
def test_fg16_a_file_that_is_not_named_pdf_is_refused(client, ready, mir_db, pdf_dir, name):
    data = make_docx() if name.endswith(".docx") else good_pdf("wrong-name")
    body = assert_error(upload_pdf(client, 1, data, name), 422, "unsupported_type")
    assert "PDF" in body["detail"]
    nothing_kept(client, mir_db, pdf_dir, ready)


@pytest.mark.parametrize("build", [lambda: b"MZ\x90\x00\x03\x00\x00\x00 executable " * 40, make_docx,
                                   lambda: b"just plain text " * 40, lambda: b"\x00" * 2048,
                                   lambda: b"<html><body>%PDF is mentioned too late" + b" " * 2000 + b"</body></html>"],
                         ids=["exe", "docx", "text", "zeros", "html"])
def test_fg16_a_file_named_pdf_that_is_not_a_pdf_is_refused(client, ready, mir_db, pdf_dir, build):
    body = assert_error(upload_pdf(client, 1, build(), "report.pdf"), 422, "type_mismatch")
    assert "不符" in body["detail"]
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg16_an_empty_file_is_refused(client, ready, mir_db, pdf_dir):
    body = assert_error(upload_pdf(client, 1, b"", "empty.pdf"), 422, "empty")
    assert "空" in body["detail"]
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg16_a_broken_pdf_is_refused(client, ready, mir_db, pdf_dir):
    assert_error(upload_pdf(client, 1, b"%PDF-1.4\n" + b"garbage " * 100, "broken.pdf"), 422, "bad_structure")
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg16_a_refused_file_leaves_the_report_as_it_was(client, ready, mir_db):
    before = report_row(mir_db, 1)
    for data, name in ((make_docx(), "report.docx"), (b"MZ" * 200, "report.pdf"), (b"", "report.pdf")):
        assert upload_pdf(client, 1, data, name).status_code == 422
    assert report_row(mir_db, 1) == before
    body = detail(client, 1)
    assert (body["download_pending"], body["has_pdf"], body["report_upload_status"]) == (True, False, None)


# ======================================================================
# FG-17: encrypted, too many pages, no text
# ======================================================================

def test_fg17_a_password_protected_pdf_is_refused(client, ready, mir_db, pdf_dir):
    body = assert_error(upload_pdf(client, 1, make_pdf(encrypt=True), "locked.pdf"), 422, "encrypted")
    assert "密碼" in body["detail"]
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg17_a_pdf_over_the_page_limit_is_refused(client, ready, mir_db, pdf_dir):
    body = assert_error(upload_pdf(client, 1, make_pdf(pages=301, text=PAGE_TEXT), "long.pdf"), 422, "too_many_pages")
    assert "300" in body["detail"] and body["params"] == {"max": 300}
    nothing_kept(client, mir_db, pdf_dir, ready)


def test_fg17_the_page_limit_is_the_setting_and_a_pdf_at_the_limit_is_accepted(client, ready, monkeypatch):
    import mir.settings as mir_settings

    real = mir_settings.load_extract_settings
    monkeypatch.setattr(mir_settings, "load_extract_settings",
                        lambda *a, **k: dataclasses.replace(real(*a, **k), max_pdf_pages=2))
    body = assert_error(upload_pdf(client, 1, good_pdf("three", pages=3)), 422, "too_many_pages")
    assert "2 頁" in body["detail"]
    assert upload_pdf(client, 1, good_pdf("two", pages=2)).status_code == 202
    assert get_report(client, 1).pdf_pages == 2


def test_fg17_a_scanned_pdf_without_text_is_refused(client, ready, mir_db, pdf_dir):
    body = assert_error(upload_pdf(client, 1, make_pdf(image_only=True), "scan.pdf"), 422, "no_text")
    assert "掃描" in body["detail"]
    assert_error(upload_pdf(client, 1, make_pdf(text="Only a few words here."), "short.pdf"), 422, "no_text")
    nothing_kept(client, mir_db, pdf_dir, ready)


# ======================================================================
# FG-19: the same PDF is already saved for another report
# ======================================================================

@pytest.mark.parametrize("source", ["download", "upload"])
def test_fg19_a_pdf_that_another_report_has_is_refused_and_the_other_report_is_named(client, ready, mir_db, pdf_dir,
                                                                                 source):
    shared = good_pdf("shared")
    seed(client, 5, **saved_pdf_fields(pdf_dir, shared, source=source),
         report_upload_status="done" if source == "upload" else None)
    before = tables(mir_db)
    body = assert_error(upload_pdf(client, 1, shared, "another-name.pdf"), 409, "report_pdf.duplicate")
    assert body["report_id"] == 5
    assert tables(mir_db) == before and client.app.state.report_pdf_runner.calls == []
    assert stored_files(pdf_dir) == [f"{sha_of(shared)}.pdf"]      # the other report's file, untouched
    assert (pdf_dir / f"{sha_of(shared)}.pdf").read_bytes() == shared
    assert detail(client, 1)["download_pending"] is True


def test_fg19_a_different_pdf_is_not_a_duplicate(client, ready, pdf_dir):
    seed(client, 5, **saved_pdf_fields(pdf_dir, good_pdf("theirs")))
    assert upload_pdf(client, 1, good_pdf("mine")).status_code == 202


def test_fg19_one_of_the_other_reports_is_named_when_several_have_it(client, ready, pdf_dir):
    shared = good_pdf("many")
    seed(client, 5, **saved_pdf_fields(pdf_dir, shared))
    seed(client, 6, **saved_pdf_fields(pdf_dir, shared))
    body = assert_error(upload_pdf(client, 1, shared), 409, "report_pdf.duplicate")
    assert body["report_id"] in (5, 6)


def test_fg19_replacing_a_pdf_with_one_another_report_has_is_refused_too(client, mir_db, pdf_dir):
    mine, theirs = good_pdf("mine"), good_pdf("theirs")
    seed(client, 1, **saved_pdf_fields(pdf_dir, mine, source="upload"), report_upload_status="done")
    seed(client, 2, **saved_pdf_fields(pdf_dir, theirs))
    before = tables(mir_db)
    body = assert_error(upload_pdf(client, 1, theirs), 409, "report_pdf.duplicate")
    assert body["report_id"] == 2 and tables(mir_db) == before
    assert get_report(client, 1).pdf_sha256 == sha_of(mine)
