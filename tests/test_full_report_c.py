"""Full report, part C: reports that ask for personal data (docs/features/full_report.feature, FG-01 ... FG-25).

Backend tests. This file holds the interface contract (below) and the tests of the foundations: database columns and
migrate, the command line of the child process, and what the full-report step adds. The other areas are in
    tests/test_full_report_c_pending.py   "waiting for download", skip_download, the list filter, counts, detail fields
    tests/test_full_report_c_upload.py    POST /api/reports/{id}/report-pdf: every check, the accepted upload
    tests/test_full_report_c_process.py   mir.process_report_pdf: the summary from the uploaded PDF, failures
    tests/test_full_report_c_outputs.py   export, the PDF route for an uploaded file, the whole way in one test
    tests/full_report_c_support.py        builders shared by these files (not a test module)

INTERFACE CONTRACT (what these tests check; the implementation follows it)
==========================================================================

Scenarios: docs/features/full_report.feature, FG-01 ... FG-25. Part A (FR-xx) and part B (FP-xx) keep their contracts
(tests/test_full_report_a.py, tests/test_full_report_b.py); part C only ADDS to them.

The client's rule: the system never fills in or sends a form and never registers an account. It only says "this
report needs your personal data"; the client downloads the PDF by hand and uploads it TO THE SAME REPORT; the system
then reads the whole PDF and rewrites the summary. The report stays a public-source report.

Tests never use the network and never cost money: temporary SQLite, the fake web of part B, a fake AI client, PDFs
made in the test, MIR_PDF_DIR inside tmp_path, a recorder in place of the child process.

1. Database (all nullable; init_db / python -m mir.api migrate add them to an older database)
---------------------------------------------------------------------------------------------
reports:
- form_page_url   TEXT: the page the form was found on (the "application page").
- report_upload_status String(16): NULL | "processing" | "done" | "failed" (state of the LAST uploaded PDF).
- report_processing_started_at DateTime (UTC): when report_upload_status last became "processing".
- pdf_source gets the second value "upload"; pdf_url is NULL for an uploaded PDF.
report_curation:
- skip_download Boolean: NULL or false = not set, true = the client marked the report 不下載.
curation_history.field gets the value "skip_download"; old_value / new_value are "true" or NULL.

2. "Waiting for download" (待下載)
----------------------------------
A report is waiting for download when ALL of these hold:
- its effective type is full_report and its effective access is form_required (manual values count);
- it has no saved PDF (pdf_sha256 is NULL);
- report_upload_status is not "processing";
- skip_download is not true;
- its decision is not "rejected";
- it is not hidden: status is not excluded, it is not a near duplicate (duplicate_of NULL), it is not 內容不足.
  This holds whatever include_hidden says and also for an adopted report (which the curation list still shows).
One helper decides it; the SQL condition (the filter) and the flag on each item always agree.

3. API additions
----------------
Items of GET /api/curation/reports and GET /api/reports, and the detail GET /api/reports/{id}:
- "download_pending": bool (section 2), "skip_download": bool, "report_upload_status": the column (string or null).
Detail only:
- "form_page_url": the stored value when it is an http:// or https:// address, else null;
- "form_fields": the "fields" list of the stored reports.form_fields JSON, "form_signals": its "signals" list; both
  are [] when the column is NULL, is not JSON, or is not that shape (never an error);
- "report_upload_error": reports.report_error when report_upload_status == "failed", else null;
- "registration_obtained": bool = (pdf_source == "upload").
reports.report_text is still in no response.

List filter: query parameter download=pending on both lists: only reports waiting for download. Any other value
(empty, "Pending", "true", "done", ...) is 422. It combines with the other filters (AND).
Count: the number row reads GET /api/curation/reports?download=pending&page_size=1 and uses "total".

Marking 不下載: PUT /api/reports/{id}/classification accepts "skip_download": true | false. A real JSON boolean only:
a string, a number or null is 422 and nothing of that request is saved. extra="forbid" still holds. It may come
alone or with the other fields. Like the other fields: one curation_history row (field "skip_download", "true" /
NULL) and one activity row of step "curate_classify" per real change, whose reason contains
"skip_download: false -> true" or "skip_download: true -> false"; the same value again (false on a report that was
never marked included) changes nothing: changed false, no history row, no activity row. Allowed for every report (no
422 for a News item or an internal upload). The curation state (every curation response and the "curation" object
of a list item) gets "skip_download": bool. Nothing but this route writes it: a refilter and the full-report step
leave it.

4. Upload route
---------------
POST /api/reports/{report_id}/report-pdf, multipart/form-data with one part "file". The second (and last) write
route that is not JSON. app.state.report_pdf_runner(report_id) starts the child process and can be replaced
(like app.state.upload_runner). First failure answers; NOTHING is stored on a failure (no file, no column).
Every error body is {"detail": <text>, "code": <code>, ...}.

   1. require_session                      401 auth.not_logged_in
      require_same_origin (X-MIR-Request)  403 request.missing_csrf / request.bad_origin
      report_id is BoundedId               422 request.invalid (above the SQLite limit, not a whole number)
      content type is not multipart        415 (any code)
      body over the s20 limit              413 too_large, with or without Content-Length (the limit of
                                           POST /api/uploads: max_file_mb, and max_file_mb + form_slack_mb for the body)
   2. no such report (0, negative too)     404 report.not_found
      source_type == "upload"              409 report_pdf.internal_report
      effective type is not full_report    422 report_pdf.not_full_report  (a manual type counts both ways)
   3. another upload is being processed    409 busy   (a report with report_upload_status "processing", this one
                                           included, or an s20 upload with upload_status "processing")
   4. no AI key                            501 no_ai_key   (MIR_FAKE_AI=1 counts as a key, as on POST /api/uploads)
      monthly AI cap reached               429 monthly_budget
   5. the file, with the functions of mir.upload unchanged:
      no part "file"                       422 missing_field
      empty file                           422 empty
      extension is not .pdf                422 unsupported_type   (.docx, .pptx, .xlsx, .txt, no extension)
      content is not a PDF                 422 type_mismatch
      Confidential / 機密 in the file name 422 confidential_filename
      ... in Title / Subject / Keywords    422 confidential_property
      encrypted                            422 encrypted
      more than max_pdf_pages pages        422 too_many_pages
      broken                               422 bad_structure
      fewer than min_text_chars of text    422 no_text
      (inside 5 the order is that of mir.upload: the extension, then the content, then the two Confidential
      checks, then the structure and the text. A refused Confidential file leaves an activity row whose reason
      contains 標示機密, and no file name, property value or text of the file is anywhere in the log)
   6. the same PDF (sha256) is saved for ANOTHER report: 409 report_pdf.duplicate with "report_id": <other id>.
      The same PDF again on the same report is accepted.
   7. accept: the file is written to mir.fullreport.pdf_path(sha256) (part B's folder and rules; the name the
      browser sent is never used), and in one transaction the report gets pdf_sha256, pdf_bytes, pdf_pages,
      pdf_source="upload", pdf_url=NULL, pdf_fetched_at, report_text, report_error=NULL,
      report_upload_status="processing", report_processing_started_at. No other column of reports changes
      (reports.updated_at aside), except that what was found out about an earlier PDF is cleared (pdf_title,
      pdf_link_text, pdf_checked_sha256, full_text_tries, report_retries) and summary_pdf_sha256 gets the sha256 of the
      replaced PDF when a report_pdf summary had none: the summary, source_type, library, category, internal_only, report_access (the
      automatic value), content_type, url. No row of
      report_curation or curation_history changes. No report is created. An activity row (status ok, its reason
      contains report_id=<id>) is written. Then the runner is called with the id.
      Answer: 202 {"id": N, "report_upload_status": "processing"}.
      The runner raises: 500 start_failed with "report_id"; report_upload_status "failed", report_error says why,
      an error activity row; the file stays.

Stale: a report still "processing" after upload.toml's stale_processing_hours (counted from
report_processing_started_at) lost its child. It is set to "failed" with a reason in report_error and an error
activity row (reason contains report_id=<id>) on the next request to this route and when the API starts, so it
never blocks the next upload.

GET, PUT, PATCH, DELETE on the address are 405; a trailing slash is 404; the route is in the write-route list.

5. Child process
----------------
python -m mir process-report-pdf --id N: mir.__main__.COMMANDS["process-report-pdf"] == "mir.process_report_pdf".
mir.process_report_pdf.main(argv) -> int: output through db.redact like process_upload.py; calls
process_report_pdf(N, engine=get_engine()) and returns 0.
The real runner starts [sys.executable, "-m", "mir", "process-report-pdf", "--id", "<N>"] with subprocess.Popen
(looked up as subprocess.Popen when it is called), env DATABASE_URL = the API's database, stdin=subprocess.DEVNULL,
stdout = a log file in the folder of the database, stderr=subprocess.STDOUT, and waits for the child in a thread
(like routes_uploads.spawn_upload).

mir.process_report_pdf.process_report_pdf(report_id, *, engine, client=None, config=None, settings=None,
                                          run_id=None) -> None
(config: KeywordConfig, default load_pipeline_keywords(); settings: SummarizeSettings, default
load_summarize_settings().) Never raises.
- Writes the summary from reports.report_text with the part B rules: basis report_pdf, the text cut at
  max_report_chars (report_text_used_chars), the same input label. The per-report cost cap of part B
  (max_cost_usd_per_report) does NOT apply to a PDF the client uploaded; the monthly AI cap does.
- Whatever the relevance level (a 低 report is summarized too; its level is not changed).
- Then run_quality(..., only_ids=[report_id]): no other report is changed. Its number recheck compares a summary
  whose basis is report_pdf with the PDF text the summary was written from, not with the web page (a summary that
  passed the check of the summary step is still "ok" afterwards).
- The English version of the old summary is dropped with it (as for every rewritten summary).
- Success: report_upload_status "done", report_error NULL, status summarized.
- Any failure (the AI call fails, the answer is cut off or unusable, the monthly cap, report_text is empty, an
  unexpected exception, no such report): report_upload_status "failed", report_error = the reason (through
  db.redact; the monthly cap's reason contains 上限; an unexpected exception's reason contains its text), an
  error activity row whose reason contains report_id=<id>. The saved PDF and report_text stay. If the new summary
  could not be written the previous one is still there, unchanged (status, summary, key points, numbers, readers,
  basis); it is never left empty. With an empty report_text the AI is not called at all (the web page is never
  summarized in its place).

6. Full-report step (addition to part B)
----------------------------------------
Whenever the step writes access form_required it also writes form_page_url: the URL of the page the form is on
(the report's page, or the landing page), the same URL its evidence names. FG-01: a page with a "Get Your Copy Now"
button, the script of a form service, no visible form field and no PDF link gives form_required, evidence naming
the service and the button, form_fields JSON with "fields": [], only GET requests, no PDF saved.

7. Export
---------
metadata.csv: the 注意事項 column (and the notes of the .md file) of a report whose PDF was uploaded contains
註冊取得; 來源類型 stays empty and 僅限內部使用 stays 否 (it is not an internal purchase); the library and folder are
the report's own. A downloaded PDF does not get the note. No PDF in the zip (part B).

8. Coverage of scenario ids
---------------------------
tests/test_full_report_coverage.py: every FG id has a test; every FG id except FG-25 (texts of the English
interface: front end only) has a pytest whose name contains the id as fg07.

Contract decisions made while writing the tests
-----------------------------------------------
- Section 4 step 5 uses the s20 CODES with status 422 for a wrong extension or content (POST /api/uploads answers
  415 for those; 415 here means "the request is not multipart"). A .docx is unsupported_type: this route takes
  PDFs only.
- Section 4 step 3 comes before step 4 (busy before the AI key and the monthly cap), the other way round from
  POST /api/uploads.
- A report id of 0 or below is 404 (BoundedId, as on the detail and PDF routes), not 422.
- Hidden reports are never waiting for download, even with include_hidden=true or when adopted.
- Names: app.state.report_pdf_runner, process_report_pdf(...) and its keyword arguments, as written above.
- The activity step names of the route and of the child are free; the tests find rows by "report_id=<id>".
- The quality recheck after the summary uses the PDF text for a report_pdf summary (section 5): mir.quality
  reads the web page today, so without this every uploaded PDF would end as 需人工確認.
- Not decided here (no test): whether a "processing" report blocks POST /api/uploads; whether the old file of
  a replaced PDF is deleted (a file another report still uses must stay: tested); what a request with two file
  parts or a broken form body answers (400 or 422, nothing stored).
"""

from __future__ import annotations

import io
import json
import sqlite3
import sys

import pytest
from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.orm import Session

from mir import db
from mir.filter import check_relevance
from tests.full_report_b_support import (LANDING, PAGE, Web, add_report, article, curate, curation_row,  # noqa: F401
                                         form, frs, get, link, make_engine, page, pdf_dir, run, stored_files)
from tests.test_curate_api import make_old_db, run_migrate, sqlite_url
from tests.test_filter import REL_CONFIG, FakeClient
from tests.test_filter import SETTINGS as FILTER_SETTINGS
from tests.test_filter import add_report as add_filter_report
from tests.test_full_report_a import ct_verdict

REPORT_COLUMNS = {"form_page_url", "report_upload_status", "report_processing_started_at"}
KEY_LIKE = "sk-" + "ant-" + "api03-" + "A" * 30            # built at run time: no key-like literal in the file
EMAIL_FORM = ('<form action="/submit" method="post"><input type="text" name="company">'
              '<input type="email" name="email"><input type="submit" value="Send"></form>')
# the client's example: a button, the script of a form service, a form that the script fills in later, no PDF link
GATED_PAGE = article('<button class="cta">Get Your Copy Now</button>'
                     '<script src="https://app-ab12.marketo.example/js/forms2/js/forms2.min.js"></script>'
                     '<form id="mktoForm_1234"></form>'
                     '<script>MktoForms2.loadForm("//app-ab12.marketo.example", "123-ABC-456", 1234);</script>')


@pytest.fixture
def engine(tmp_path):
    return make_engine(tmp_path)


def columns(engine, table: str) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns(table)}


# ======================================================================
# database
# ======================================================================

def test_fg02_a_new_database_has_the_columns_of_part_c(engine):
    assert REPORT_COLUMNS <= columns(engine, "reports")
    assert "skip_download" in columns(engine, "report_curation")
    for name in REPORT_COLUMNS:
        assert getattr(db.Report, name).property.columns[0].nullable is True
    assert db.ReportCuration.skip_download.property.columns[0].nullable is True


def test_fg02_the_new_columns_start_empty(engine):
    rid = add_report(engine)
    r = get(engine, rid)
    assert (r.form_page_url, r.report_upload_status, r.report_processing_started_at) == (None, None, None)
    curate(engine, rid, user_report_access="form_required")
    assert not curation_row(engine, rid).skip_download


def test_fg10_an_older_database_gets_the_new_columns_from_init_db(tmp_path):
    path = tmp_path / "old.db"
    make_old_db(path)                                            # reports and activity_log as before s21
    engine = db.init_db(create_engine(sqlite_url(path)))
    assert REPORT_COLUMNS <= columns(engine, "reports")
    assert "skip_download" in columns(engine, "report_curation")
    with Session(engine) as session:
        old = session.get(db.Report, 1)
        assert (old.title, old.form_page_url, old.report_upload_status) == ("Old report", None, None)
    engine.dispose()


def test_fg10_migrate_adds_the_new_columns_and_keeps_the_rows(tmp_path):
    path = tmp_path / "old.db"
    make_old_db(path)
    code, out = run_migrate(path)
    assert code == 0, out
    con = sqlite3.connect(path)
    try:
        reports = {row[1] for row in con.execute("PRAGMA table_info(reports)")}
        curated = {row[1] for row in con.execute("PRAGMA table_info(report_curation)")}
        titles = con.execute("SELECT title FROM reports").fetchall()
    finally:
        con.close()
    assert REPORT_COLUMNS <= reports and "skip_download" in curated and titles == [("Old report",)]
    assert run_migrate(path)[0] == 0 and "不需要升級" in run_migrate(path)[1]     # nothing left to add


def test_fg10_migrate_adds_only_the_part_c_columns_to_a_part_b_database(tmp_path):
    """A database that already has everything but the columns of part C (the server before this update)."""
    path = tmp_path / "before-c.db"
    engine = db.init_db(create_engine(sqlite_url(path)))
    engine.dispose()
    con = sqlite3.connect(path)
    for (index,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'reports' "
                                "AND sql IS NOT NULL").fetchall():
        if {row[2] for row in con.execute(f"PRAGMA index_info('{index}')")} & REPORT_COLUMNS:
            con.execute(f'DROP INDEX "{index}"')                 # a column with an index cannot be dropped
    for name in sorted(REPORT_COLUMNS):
        con.execute(f"ALTER TABLE reports DROP COLUMN {name}")
    con.execute("ALTER TABLE report_curation DROP COLUMN skip_download")
    con.commit()
    con.close()
    code, out = run_migrate(path)
    assert code == 0, out
    for name in REPORT_COLUMNS:
        assert f"reports.{name}" in out
    assert "report_curation.skip_download" in out
    engine = create_engine(sqlite_url(path))
    assert REPORT_COLUMNS <= columns(engine, "reports") and "skip_download" in columns(engine, "report_curation")
    engine.dispose()


# ======================================================================
# the command line of the child process
# ======================================================================

def test_fg10_the_child_process_is_a_command_of_python_m_mir():
    import mir.__main__ as entry

    assert entry.COMMANDS["process-report-pdf"] == "mir.process_report_pdf"
    assert entry.COMMANDS["process-upload"] == "mir.process_upload"            # the s20 command is still there
    assert "process-report-pdf" in entry.__doc__


def test_fg10_the_command_processes_the_report_it_is_given(monkeypatch, tmp_path):
    from mir import process_report_pdf as module

    marker = object()
    seen = []
    monkeypatch.setenv("DATABASE_URL", sqlite_url(tmp_path / "never-opened.db"))
    monkeypatch.setattr(db, "get_engine", lambda *a, **k: marker)
    monkeypatch.setattr(module, "get_engine", lambda *a, **k: marker, raising=False)
    monkeypatch.setattr(module, "process_report_pdf", lambda report_id, **kw: seen.append((report_id, kw)))
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    assert module.main(["--id", "5"]) == 0
    assert seen == [(5, {"engine": marker})]
    assert not (tmp_path / "never-opened.db").exists()


@pytest.mark.parametrize("argv", [[], ["--id"], ["--id", "abc"], ["--id", "1.5"], ["5"]])
def test_fg10_the_command_needs_a_report_number(monkeypatch, argv):
    from mir import process_report_pdf as module

    seen = []
    monkeypatch.setattr(db, "get_engine", lambda *a, **k: object())
    monkeypatch.setattr(module, "get_engine", lambda *a, **k: object(), raising=False)
    monkeypatch.setattr(module, "process_report_pdf", lambda report_id, **kw: seen.append(report_id))
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    with pytest.raises(SystemExit) as stop:
        module.main(argv)
    assert stop.value.code == 2 and seen == []


def test_fg23_the_output_of_the_child_process_is_masked(monkeypatch):
    from mir import process_report_pdf as module

    out, err = io.StringIO(), io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(db, "get_engine", lambda *a, **k: object())
    monkeypatch.setattr(module, "get_engine", lambda *a, **k: object(), raising=False)

    def noisy(report_id, **_kw):
        print(f"token {KEY_LIKE} in stdout")
        print(f"token {KEY_LIKE} in stderr", file=sys.stderr)
    monkeypatch.setattr(module, "process_report_pdf", noisy)
    assert module.main(["--id", "5"]) == 0
    assert KEY_LIKE not in out.getvalue() and KEY_LIKE not in err.getvalue()
    assert "in stdout" in out.getvalue() and "in stderr" in err.getvalue()


# ======================================================================
# FG-01: the full-report step marks the report and sends nothing
# ======================================================================

def test_fg01_a_page_with_only_a_button_and_a_form_service_is_personal_data_required(engine, frs, pdf_dir):
    rid = add_report(engine, links=None)                         # the step reads the page itself
    web = Web({PAGE: page(GATED_PAGE)})
    s = run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "form_required" and r.report_error is None
    assert "Marketo" in r.access_evidence and "Get Your Copy Now" in r.access_evidence and PAGE in r.access_evidence
    found = json.loads(r.form_fields)
    assert found["fields"] == [] and "Marketo" in found["signals"] and found["cta"] == ["Get Your Copy Now"]
    assert r.form_page_url == PAGE
    assert s.counts["form_required"] == 1 and s.saved == 0


def test_fg01_every_request_is_a_read_and_no_form_is_sent(engine, frs, pdf_dir):
    add_report(engine, links=None)
    web = Web({PAGE: page(GATED_PAGE)})
    run(engine, web, frs)
    assert web.fetched() == [PAGE] and web.methods() == {"GET"}
    assert all(request.read() == b"" for request in web.requests)       # no body: nothing was filled in
    assert "app-ab12.marketo.example" not in web.hosts()                # the form service is never contacted


def test_fg01_no_pdf_is_saved_for_such_a_report(engine, frs, pdf_dir):
    rid = add_report(engine, links=None)
    run(engine, Web({PAGE: page(GATED_PAGE)}), frs)
    r = get(engine, rid)
    assert (r.pdf_sha256, r.pdf_url, r.pdf_bytes, r.pdf_pages, r.pdf_source, r.report_text) == (None,) * 6
    assert stored_files(pdf_dir) == []
    assert (r.report_upload_status, r.report_processing_started_at) == (None, None)


def test_fg01_the_summary_and_the_type_are_left_alone(engine, frs, pdf_dir):
    rid = add_report(engine, links=None)
    run(engine, Web({PAGE: page(GATED_PAGE)}), frs)
    r = get(engine, rid)
    assert (r.status, r.summary, r.content_type, r.relevance_level) == ("new", None, "full_report", "高")
    assert curation_row(engine, rid) is None


# ======================================================================
# form_page_url: which page the form is on
# ======================================================================

def test_fg03_the_application_page_is_the_reports_own_page_when_the_form_is_there(engine, frs, pdf_dir):
    """Found at extract time and stored: the step makes no request at all."""
    rid = add_report(engine, links=(), form_fields=form(("Marketo", "form"), ("company", "email"),
                                                        ("Get Your Copy Now",)))
    web = Web({})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "form_required" and r.form_page_url == PAGE and web.requests == []
    assert json.loads(r.form_fields)["fields"] == ["company", "email"]           # what the page asks for is kept


def test_fg03_the_application_page_is_the_landing_page_when_the_form_is_there(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link(LANDING, "page")])
    web = Web({LANDING: page(article(EMAIL_FORM))})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "form_required" and r.form_page_url == LANDING
    assert LANDING in r.access_evidence and web.methods() == {"GET"}


def test_fg04_a_form_loaded_by_script_still_gives_the_application_page(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link(LANDING, "page")])
    run(engine, Web({LANDING: page(GATED_PAGE)}), frs)
    r = get(engine, rid)
    assert r.report_access == "form_required" and r.form_page_url == LANDING


def test_fg03_the_application_page_is_written_again_when_the_step_is_redone(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link(LANDING, "page")], report_access="form_required", form_page_url=PAGE,
                     access_evidence="old evidence")
    run(engine, Web({LANDING: page(article(EMAIL_FORM))}), frs, redo=True)
    r = get(engine, rid)
    assert r.report_access == "form_required" and r.form_page_url == LANDING and LANDING in r.access_evidence


# ======================================================================
# 不下載 is the client's: no automatic step changes it
# ======================================================================

def test_fg09_the_full_report_step_does_not_touch_the_skip_mark(engine, frs, pdf_dir):
    rid = add_report(engine, links=(), form_fields=form())
    curate(engine, rid, skip_download=True)
    run(engine, Web({}), frs)
    assert get(engine, rid).report_access == "form_required"
    assert curation_row(engine, rid).skip_download is True
    run(engine, Web({}), frs, redo=True)
    assert curation_row(engine, rid).skip_download is True
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(db.CurationHistory)) == 0


def test_fg09_the_step_never_sets_the_skip_mark_itself(engine, frs, pdf_dir):
    rid = add_report(engine, links=(), form_fields=form())
    run(engine, Web({}), frs)
    assert curation_row(engine, rid) is None


def test_fg09_a_refilter_does_not_touch_the_skip_mark(engine):
    rid = add_filter_report(engine, title="to be refiltered")
    check_relevance(REL_CONFIG, FILTER_SETTINGS, engine=engine, run_id="r1",
                    client=FakeClient(ct_verdict("full_report")))
    curate(engine, rid, skip_download=True)
    again = check_relevance(REL_CONFIG, FILTER_SETTINGS, engine=engine, refilter=True, run_id="r2",
                            client=FakeClient(ct_verdict("news")))
    assert again.counts["error"] == 0 and get(engine, rid).content_type == "news"
    row = curation_row(engine, rid)
    assert row.skip_download is True and row.user_content_type is None
