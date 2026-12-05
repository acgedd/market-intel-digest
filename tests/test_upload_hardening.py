"""s20 hardening after the second review (round 2): stuck "processing", retry cost, hostile Office/PDF files,
malformed property XML, and the small findings (L1-L8).

New tests only; the locked s20 tests are not changed. No network, no real AI, no key-like literals.
Hostile files are tiny (a few KB) and built here; timeouts are shortened through the upload settings.
"""

from __future__ import annotations

import dataclasses
import io
import re
import sys
import threading
import time
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from mir import budget, curation, db, export, llm, newsletter, summarize, upload, upload_worker
from mir.api import routes_uploads
from tests.test_pipeline import CONFIG, SUMMARY, FakeLLM, verdict
from tests.test_scheduler import FakePipelineResult, FakeStep, child, engine  # noqa: F401  (fixtures)
from tests.upload_support import (  # noqa: F401  (fixtures are used by name)
    LONG_TEXT, FailingClient, account, ai_ready, all_reports, client, make_client, make_docx, make_pdf, make_pptx,
    make_xlsx, mir_db, ok_pdf, post)
from tests.test_upload import row
from tests.test_upload_api import assert_error, assert_nothing_created

SRC = Path(__file__).resolve().parents[1] / "src" / "mir"
KEY_LIKE = "sk-" + "ant-" + "api03-" + "A" * 30            # built at run time: no key-like literal in the file


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@pytest.fixture
def tweak(monkeypatch):
    """tweak(**changes): the upload settings every call of load_upload_settings() returns, with these changes."""
    original = upload.load_upload_settings

    def apply(**changes):
        monkeypatch.setattr(upload, "load_upload_settings", lambda *a, **k: dataclasses.replace(original(), **changes))
    return apply


def settings(**changes) -> upload.UploadSettings:
    return dataclasses.replace(upload.load_upload_settings(), **changes)


# ---------- zip helpers (hostile files are built from a normal one) ----------

def patch_member(data: bytes, member: str, fn) -> bytes:
    """The same zip with one member's bytes passed through fn."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            content = src.read(item.filename)
            dst.writestr(item.filename, fn(content) if item.filename == member else content)
    return out.getvalue()


def add_member(data: bytes, member: str, content: bytes) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            if item.filename != member:
                dst.writestr(item.filename, src.read(item.filename))
        dst.writestr(member, content)
    return out.getvalue()


def corrupt_member(data: bytes, member: str) -> bytes:
    """Overwrite the compressed bytes of one member with an invalid deflate stream (zlib.error when read)."""
    info = zipfile.ZipFile(io.BytesIO(data)).getinfo(member)
    raw = bytearray(data)
    off = info.header_offset
    name_len, extra_len = int.from_bytes(raw[off + 26:off + 28], "little"), int.from_bytes(raw[off + 28:off + 30], "little")
    start = off + 30 + name_len + extra_len
    raw[start:start + info.compress_size] = b"\xff" * info.compress_size
    return bytes(raw)


def flag_encrypted(data: bytes, member: str) -> bytes:
    """Set the 'encrypted' bit of one member in its local header and in the central directory."""
    info = zipfile.ZipFile(io.BytesIO(data)).getinfo(member)
    raw = bytearray(data)
    raw[info.header_offset + 6] |= 1
    name = member.encode()
    pos = raw.find(b"PK\x01\x02")
    while pos != -1:
        name_len = int.from_bytes(raw[pos + 28:pos + 30], "little")
        if bytes(raw[pos + 46:pos + 46 + name_len]) == name:
            raw[pos + 8] |= 1
        pos = raw.find(b"PK\x01\x02", pos + 4)
    return bytes(raw)


def hostile_xlsx() -> bytes:
    """4.9 KB: dimension A1:XFD1048576 and a cell in the very last row (security review: >20 s before the fix)."""
    def sheet(content: bytes) -> bytes:
        content = re.sub(rb'<dimension ref="[^"]*"/>', b'<dimension ref="A1:XFD1048576"/>', content)
        return content.replace(b"</sheetData>", b'<row r="1048576"><c r="XFD1048576" t="inlineStr"><is>'
                                                b"<t>far away</t></is></c></row></sheetData>")
    return patch_member(make_xlsx([["hello world"]]), "xl/worksheets/sheet1.xml", sheet)


def hostile_docx(span: int = 3_000_000) -> bytes:
    """35 KB: one table cell with gridSpan 3,000,000 (126 s before the fix)."""
    return patch_member(make_docx(table=[["a", "b"]]), "word/document.xml",
                        lambda c: c.replace(b"</w:tcPr>", b'<w:gridSpan w:val="%d"/></w:tcPr>' % span, 1))


def core_xml(data: bytes) -> bytes:
    return zipfile.ZipFile(io.BytesIO(data)).read("docProps/core.xml")


# ---------- database helpers ----------

def insert_upload(client, *, status: str = "processing", started: datetime | None = None, n: int = 1,
                  **changes) -> int:
    """An upload row made the way the route makes it (upload.new_report), with the given state."""
    r = upload.new_report(sha=f"{n:064d}", text=LONG_TEXT, title=f"Upload {n}", publisher="P",
                          published_at=date(2026, 6, 1), license_scope="internal", sharepoint_url=None)
    r.upload_status = status
    if started is not None:
        r.processing_started_at = r.uploaded_at = started
    for k, v in changes.items():
        setattr(r, k, v)
    with Session(client.app.state.write_engine, expire_on_commit=False) as session, session.begin():
        session.add(r)
        session.flush()
        return r.id


def process_rows(client) -> list:
    return [a for a in db.recent_activity(300, engine=client.app.state.engine) if a.step == "upload_process"]


def retry(client, ai, **kw):
    return upload.retry_failed_uploads(client.app.state.write_engine, CONFIG, ai, **kw)


def retry_rows(client):
    return [a for a in db.recent_activity(300, engine=client.app.state.engine) if a.step == "upload_retry"]


def failed_uploads(client, count: int) -> list[int]:
    return [insert_upload(client, status="failed", n=i + 1, summary_pending=True, upload_error="old") for i in range(count)]


# =====================================================================================================
# M1: a stuck "processing" upload must not block every upload
# =====================================================================================================

def test_m1_stale_processing_upload_is_reaped_by_the_upload_route(client):
    stale = insert_upload(client, started=utcnow() - timedelta(hours=3))
    assert post(client, ok_pdf(1)).status_code == 202                       # not 409 busy
    r = row(client, stale)
    assert r.upload_status == "failed" and r.summary_pending is True and "處理中斷" in r.upload_error
    reaped = [a for a in process_rows(client) if a.reason == f"report_id={stale}"]
    assert len(reaped) == 1 and reaped[0].status == "error" and reaped[0].error


def test_m1_a_fresh_processing_upload_still_blocks(client):
    insert_upload(client, started=utcnow() - timedelta(minutes=10))
    assert_error(post(client, ok_pdf(1)), 409, "busy")
    assert len(all_reports(client)) == 1


def test_m1_the_busy_check_inside_the_transaction_reaps_too(client, monkeypatch):
    monkeypatch.setattr(routes_uploads, "_precheck", lambda *_a, **_k: None)       # only the in-transaction check is left
    stale = insert_upload(client, started=utcnow() - timedelta(hours=3))
    assert post(client, ok_pdf(2)).status_code == 202
    assert row(client, stale).upload_status == "failed"
    assert any(a.reason == f"report_id={stale}" and a.status == "error" for a in process_rows(client))


def test_m1_the_clock_is_processing_started_at_not_uploaded_at(client):
    """An upload that is a day old but whose retry started a minute ago is still working."""
    rid = insert_upload(client, started=utcnow() - timedelta(minutes=1))
    with Session(client.app.state.write_engine) as session, session.begin():
        session.get(db.Report, rid).uploaded_at = utcnow() - timedelta(days=1)
    assert upload.reap_stale_uploads(client.app.state.write_engine, upload.load_upload_settings()) == 0
    assert row(client, rid).upload_status == "processing"


def test_m1_start_up_pass_still_reaps_old_rows_without_processing_started_at(client):
    """Rows written before the column existed fall back to uploaded_at."""
    rid = insert_upload(client, started=utcnow() - timedelta(hours=5))
    with Session(client.app.state.write_engine) as session, session.begin():
        session.get(db.Report, rid).processing_started_at = None
    assert upload.reap_stale_uploads(client.app.state.write_engine, upload.load_upload_settings()) == 1
    assert row(client, rid).upload_status == "failed"


def test_m1_new_report_records_processing_started_at():
    r = upload.new_report(sha="a" * 64, text="t", title="t", publisher="p", published_at=date(2026, 6, 1),
                          license_scope="x", sharepoint_url=None)
    assert r.upload_status == "processing" and r.processing_started_at == r.uploaded_at


def test_m1_retry_marks_processing_with_a_fresh_start_time(client, monkeypatch):
    (rid,) = failed_uploads(client, 1)
    seen = {}

    def spy(report_id, **_kw):
        r = row(client, report_id)
        seen["status"], seen["started"] = r.upload_status, r.processing_started_at

    monkeypatch.setattr(upload, "process_upload", spy)
    retry(client, FakeLLM([], []))
    assert seen["status"] == "processing" and utcnow() - seen["started"] < timedelta(minutes=1)


def test_m1_retry_reaps_a_stale_processing_upload_first_and_retries_it(client):
    rid = insert_upload(client, started=utcnow() - timedelta(hours=4))
    result = retry(client, FakeLLM([verdict("高")], [SUMMARY]))
    assert result.found == 1 and result.retried_ok == 1
    assert row(client, rid).upload_status == "done"
    assert any(a.reason == f"report_id={rid}" and a.status == "error" for a in process_rows(client))


class _FlakySession:
    """upload.Session that fails like a locked database for the first `fails` calls."""

    def __init__(self, fails: int):
        self.fails, self.real, self.calls = fails, upload.Session, 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        if self.calls <= self.fails:
            raise OperationalError("UPDATE", {}, Exception("database is locked"))
        return self.real(*args, **kwargs)


def test_m1_fail_retries_a_busy_database(client, monkeypatch):
    rid = insert_upload(client)
    monkeypatch.setattr(upload, "FAIL_RETRY_SECONDS", 0)
    flaky = _FlakySession(2)
    monkeypatch.setattr(upload, "Session", flaky)
    upload._fail(client.app.state.write_engine, rid, "RuntimeError: boom", RuntimeError("boom"))
    monkeypatch.setattr(upload, "Session", flaky.real)
    r = row(client, rid)
    assert flaky.calls == 3 and r.upload_status == "failed" and r.summary_pending is True
    assert any(a.status == "error" for a in process_rows(client))


def test_m1_fail_that_still_cannot_write_prints_and_never_raises(client, monkeypatch, capsys):
    rid = insert_upload(client)
    monkeypatch.setattr(upload, "FAIL_RETRY_SECONDS", 0)
    monkeypatch.setattr(upload, "Session", _FlakySession(10_000))
    upload._fail(client.app.state.write_engine, rid, "RuntimeError: boom", RuntimeError("boom"))   # must not raise
    monkeypatch.setattr(upload, "Session", Session)
    assert "寫不進資料庫" in capsys.readouterr().err
    assert row(client, rid).upload_status == "processing"                  # the reaper fails it later
    assert any(a.status == "error" for a in process_rows(client))           # the red row is still written


def test_m1_process_upload_never_raises_even_if_the_fail_step_breaks(client, monkeypatch, capsys):
    rid = insert_upload(client)

    def broken(*_a, **_k):
        raise RuntimeError("fail step broke")

    monkeypatch.setattr(upload, "_fail", broken)
    upload.process_upload(rid, engine=client.app.state.write_engine, client=FailingClient(), config=CONFIG)
    assert "RuntimeError" in capsys.readouterr().err


# =====================================================================================================
# M2: the retry's AI cost is counted and capped
# =====================================================================================================

def test_m2_retry_ai_calls_are_grouped_under_the_run_and_costed(client):
    (rid,) = failed_uploads(client, 1)
    result = retry(client, FakeLLM([verdict("高")], [SUMMARY]), run_id="run-hardening")
    with Session(client.app.state.engine) as session:
        calls = list(session.scalars(select(db.ActivityLog).where(db.ActivityLog.source.like("claude-%"))))
    assert len(calls) >= 2 and all(c.run_id == "run-hardening" for c in calls)
    assert result.retried_ok == 1 and result.cost_usd == pytest.approx(sum(c.cost_usd for c in calls))
    assert result.cost_usd > 0
    (logged,) = retry_rows(client)
    assert logged.run_id == "run-hardening" and logged.cost_usd == pytest.approx(result.cost_usd)
    assert row(client, rid).upload_status == "done"


def test_m2_the_pipeline_step_and_total_include_the_retry_cost(client):
    from mir.pipeline import run_pipeline
    failed_uploads(client, 1)

    class NoSearch:
        def search(self, **_kw):
            return {"results": []}

    s = run_pipeline(["MT-01"], engine=client.app.state.write_engine, config=CONFIG,       # nothing new: only the retry spends
                     llm_client=FakeLLM([verdict("高")], [SUMMARY]), search_client=NoSearch())
    step = s.steps[-1]
    assert step.name == "重試失敗的上傳" and step.cost_usd > 0 and s.cost_usd == pytest.approx(step.cost_usd)
    assert s.upload_retry is not None and s.upload_retry.cost_usd == pytest.approx(step.cost_usd)


def test_m2_max_cost_stops_the_retry_and_says_so(client):
    ids = failed_uploads(client, 3)
    result = retry(client, FakeLLM([verdict("高")], [SUMMARY]), max_cost=0.000001)
    assert result.retried_ok == 1 and result.cap_stop and result.not_tried == 2 and not result.budget_stop
    assert [row(client, i).upload_status for i in ids] == ["done", "failed", "failed"]
    assert all(row(client, i).summary_pending for i in ids[1:])
    (logged,) = retry_rows(client)
    assert logged.status == "error" and "本次花費上限" in logged.error and "本次花費上限" in result.detail


def test_m2_the_pipeline_passes_the_remaining_cap_to_the_retry(client, monkeypatch):
    from mir import pipeline
    seen = {}

    def fake_retry(engine, config, client_, **kw):
        seen.update(kw)
        return upload.RetryResult()

    monkeypatch.setattr(pipeline, "retry_failed_uploads", fake_retry)

    class NoSearch:
        def search(self, **_kw):
            return {"results": []}

    pipeline.run_pipeline(["MT-01"], all_pending=True, engine=client.app.state.write_engine, config=CONFIG,
                          llm_client=FakeLLM([], []), search_client=NoSearch(), max_cost=3.0)
    assert seen["max_cost"] == pytest.approx(3.0)             # nothing was spent before it
    seen.clear()
    pipeline.run_pipeline(["MT-01"], all_pending=True, engine=client.app.state.write_engine, config=CONFIG,
                          llm_client=FakeLLM([], []), search_client=NoSearch())
    assert seen["max_cost"] is None


def test_m2_budget_stop_is_detected_by_the_budget_status_not_by_an_error_message(client, monkeypatch):
    ids = failed_uploads(client, 3)
    calls = {"n": 0}

    def status(engine=None, now=None):
        calls["n"] += 1
        return {"month_spent_usd": 0.0, "monthly_limit_usd": 1.0, "exceeded": calls["n"] > 1}

    monkeypatch.setattr(budget, "budget_status", status)
    result = retry(client, FailingClient("an unrelated failure message"))
    assert result.still_failed == 1 and result.budget_stop and result.not_tried == 2
    assert all(row(client, i).upload_status == "failed" for i in ids)


# =====================================================================================================
# M3: hostile Office / PDF files are read in a child process with limits
# =====================================================================================================

def test_m3_hostile_xlsx_dimension_is_cheap(client):
    data = hostile_xlsx()
    assert len(data) < 6000
    started = time.monotonic()
    text = upload.extract_text(data, ".xlsx")
    assert time.monotonic() - started < 60
    assert "hello world" in text and "far away" in text


def test_m3_hostile_xlsx_over_the_cell_limit_is_rejected(client, tweak):
    tweak(max_office_cells=500)
    body = assert_error(post(client, hostile_xlsx(), "wide.xlsx"), 422, "bad_structure")
    assert "太多" in body["detail"]
    assert_nothing_created(client)
    assert any("超過文字或儲存格上限" in (a.reason or "") for a in db.recent_activity(100, engine=client.app.state.engine))


def test_m3_hostile_docx_gridspan_does_not_expand():
    data = hostile_docx()
    assert len(data) < 60_000
    started = time.monotonic()
    text = upload.extract_text(data, ".docx")
    assert time.monotonic() - started < 60
    assert "a | b" in text


def test_m3_docx_cell_count_is_capped(client, tweak):
    tweak(max_office_cells=20)
    table = [[f"cell {r}-{c}" for c in range(5)] for r in range(10)]                   # 60 cells counted
    assert_error(post(client, make_docx(table=table), "big.docx"), 422, "bad_structure")
    assert_nothing_created(client)


def test_m3_pptx_cell_count_is_capped(client, tweak):
    tweak(max_office_cells=20)
    table = [[f"cell {r}-{c}" for c in range(5)] for r in range(10)]
    assert_error(post(client, make_pptx(table=table), "big.pptx"), 422, "bad_structure")


def test_m3_total_text_over_the_limit_is_rejected_not_cut(client, tweak):
    tweak(max_extracted_chars=100)
    body = assert_error(post(client, make_docx(), "long.docx"), 422, "bad_structure")
    assert "太多" in body["detail"]
    assert_nothing_created(client)


def test_m3_pdf_text_over_the_limit_is_rejected(client, tweak):
    tweak(max_extracted_chars=100)
    assert_error(post(client, ok_pdf(1), "long.pdf"), 422, "bad_structure")


def test_m3_office_text_is_read_in_a_child_process(monkeypatch):
    """If the API process read the file itself it would hit this."""
    def must_not_run(*_a, **_k):
        raise AssertionError("parsed in the API process")
    monkeypatch.setattr(upload_worker, "office_text", must_not_run)
    assert "Industrial Ethernet" in upload.extract_text(make_docx(), ".docx")


def test_m3_a_parser_that_takes_too_long_is_stopped_and_logged(client, tweak):
    tweak(isolated_timeout_seconds=0.01)                       # the child cannot even start in time
    started = time.monotonic()
    body = assert_error(post(client, make_docx(), "slow.docx"), 422, "bad_structure")
    assert time.monotonic() - started < 30 and "太久" in body["detail"]
    assert_nothing_created(client)
    assert any("處理逾時" in (a.reason or "") for a in db.recent_activity(100, engine=client.app.state.engine))


@pytest.mark.skipif(sys.platform == "win32", reason="the address-space limit (RLIMIT_AS) exists on POSIX only")
def test_m3_memory_limit_in_the_child_gives_bad_structure(client, tweak):
    tweak(isolated_max_memory_mb=1)
    assert_error(post(client, make_docx(), "mem.docx"), 422, "bad_structure")


def test_m3_the_pdf_property_check_runs_in_a_child_and_finds_the_label():
    assert upload.pdf_confidential_property(make_pdf(info={"Title": "Confidential report"})) == "Title"
    assert upload.pdf_confidential_property(make_pdf(info={"Title": "Public report"})) is None


def test_m3_the_pdf_property_check_that_times_out_is_bad_structure():
    with pytest.raises(upload.UploadError) as err:
        upload.pdf_confidential_property(make_pdf(), settings(isolated_timeout_seconds=0.01))
    assert err.value.status == 422 and err.value.code == "bad_structure"


def test_m3_only_one_validation_at_a_time(client):
    with upload.validation_slot():
        with pytest.raises(upload.UploadError) as err:
            with upload.validation_slot():
                pass
        assert err.value.status == 409 and err.value.code == "busy"
        assert_error(post(client, ok_pdf(1)), 409, "busy")                 # a second request: the usual busy answer
        assert_nothing_created(client)
    assert post(client, ok_pdf(2)).status_code == 202                      # the slot is free again


def test_m3_the_slot_is_released_when_validation_fails(client):
    assert_error(post(client, b"%PDF-1.4\n" + b"garbage " * 100, "broken.pdf"), 422, "bad_structure")
    assert upload._VALIDATION_LOCK.acquire(blocking=False)
    upload._VALIDATION_LOCK.release()


def test_m3_new_settings_are_read_from_the_file_and_have_defaults():
    s = upload.load_upload_settings()
    assert s.max_extracted_chars > 0 and s.max_office_cells > 0 and s.isolated_timeout_seconds > 0
    toml = upload.UPLOAD_SETTINGS_PATH.read_text(encoding="utf-8")
    for name in ("isolated_timeout_seconds", "isolated_max_memory_mb", "max_extracted_chars", "max_office_cells"):
        assert name in toml


# =====================================================================================================
# M4: a Confidential label in a property part that does not parse
# =====================================================================================================

def break_core(data: bytes, new: bytes) -> bytes:
    return patch_member(data, "docProps/core.xml", lambda _c: new)


def test_m4_broken_core_xml_with_the_marker_is_rejected():
    broken = b'<?xml version="1.0"?><cp:coreProperties xmlns:cp="x"><dc:title>Confidential plan</dc:title><oops'
    data = break_core(make_docx(), broken)
    with pytest.raises(upload.UploadError) as err:
        upload.check_not_confidential("a.docx", data, "office")
    assert err.value.code == "confidential_property" and err.value.status == 422


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be", "big5"])
def test_m4_the_marker_is_found_in_other_encodings(encoding):
    text = "<cp:coreProperties><title>機密 report</title><oops" if encoding == "big5" else \
           "<cp:coreProperties><title>Confidential</title><oops"
    data = break_core(make_docx(), text.encode(encoding))
    with pytest.raises(upload.UploadError) as err:
        upload.check_not_confidential("a.docx", data, "office")
    assert err.value.code == "confidential_property"


def test_m4_broken_core_xml_through_the_route_is_422_not_accepted(client):
    data = break_core(make_docx(), b"<cp:coreProperties><dc:title>CONFIDENTIAL</dc:title><x")
    assert_error(post(client, data, "plan.docx"), 422, "confidential_property")
    assert_nothing_created(client)


def test_m4_broken_xml_without_a_marker_was_searched_and_is_not_blocked():
    data = break_core(make_docx(), b"<cp:coreProperties><dc:title>Quarterly report</dc:title><oops")
    assert upload.office_confidential_property(data) is None


def test_m4_broken_custom_and_app_parts_are_searched_too():
    base = make_docx()
    for part in ("docProps/app.xml", "docProps/custom.xml"):
        data = add_member(base, part, b"<Properties><Company>Confidential Ltd</Company><oops")
        with pytest.raises(upload.UploadError) as err:
            upload.check_not_confidential("a.docx", data, "office")
        assert err.value.code == "confidential_property", part


def test_m4_a_property_part_that_cannot_be_read_is_bad_structure():
    data = corrupt_member(make_docx(), "docProps/core.xml")
    with pytest.raises(upload.UploadError) as err:
        upload.check_not_confidential("a.docx", data, "office")
    assert err.value.status == 422 and err.value.code == "bad_structure"


def test_m4_a_password_protected_property_part_is_encrypted():
    data = flag_encrypted(make_docx(), "docProps/core.xml")
    with pytest.raises(upload.UploadError) as err:
        upload.check_not_confidential("a.docx", data, "office")
    assert err.value.code == "encrypted"


# =====================================================================================================
# L1: zip read errors in detect_kind
# =====================================================================================================

def test_l1_password_protected_member_is_encrypted():
    data = flag_encrypted(make_docx(), "[Content_Types].xml")
    with pytest.raises(upload.UploadError) as err:
        upload.detect_kind(data, ".docx")
    assert err.value.status == 422 and err.value.code == "encrypted"


def test_l1_a_member_with_bad_compressed_data_is_a_mismatch_not_a_500(client):
    data = corrupt_member(make_docx(), "[Content_Types].xml")
    with pytest.raises(upload.UploadError) as err:
        upload.detect_kind(data, ".docx")
    assert err.value.status == 415 and err.value.code == "type_mismatch"
    assert_error(post(client, data, "bad.docx"), 415, "type_mismatch")
    assert_nothing_created(client)
    assert any(a.step == "upload" and "type_mismatch" in (a.reason or "")
               for a in db.recent_activity(100, engine=client.app.state.engine))


def test_l1_encrypted_member_through_the_route_writes_a_rejection_row(client):
    assert_error(post(client, flag_encrypted(make_docx(), "[Content_Types].xml"), "locked.docx"), 422, "encrypted")
    assert any(a.step == "upload" and "encrypted" in (a.reason or "")
               for a in db.recent_activity(100, engine=client.app.state.engine))


# =====================================================================================================
# L2: PDF Purview label
# =====================================================================================================

def test_l2_pdf_msip_label_name_is_confidential(client):
    data = make_pdf(info={"MSIP_Label_0123abcd_Name": "Confidential"})
    assert upload.pdf_confidential_property(data) == "MSIP Label"
    assert_error(post(client, data, "labelled.pdf"), 422, "confidential_property")
    assert_nothing_created(client)


def test_l2_pdf_msip_label_with_a_public_value_passes():
    assert upload.pdf_confidential_property(make_pdf(info={"MSIP_Label_0123abcd_Name": "Public"})) is None
    assert upload.pdf_confidential_property(make_pdf(info={"MSIP_Label_0123abcd_Enabled": "true"})) is None


# =====================================================================================================
# L3: MIR_FAKE_AI has one gate
# =====================================================================================================

def test_l3_create_app_refuses_to_start_with_a_real_key_and_fake_ai(make_client, monkeypatch):
    monkeypatch.setenv("MIR_FAKE_AI", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-not-a-real-key")
    with pytest.raises(llm.LLMError, match="ANTHROPIC_API_KEY"):
        make_client()


def test_l3_create_app_refuses_to_start_when_the_database_is_not_in_temp(make_client, monkeypatch, tmp_path):
    monkeypatch.setenv("MIR_FAKE_AI", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(llm.tempfile, "gettempdir", lambda: str(tmp_path / "elsewhere"))
    with pytest.raises(llm.LLMError, match="MIR_DB_PATH"):
        make_client()


def test_l3_the_upload_precheck_refuses_an_unsafe_fake_ai_set_up(client, monkeypatch):
    monkeypatch.setenv("MIR_FAKE_AI", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-not-a-real-key")
    body = assert_error(post(client, ok_pdf(1)), 501, "no_ai_key")
    assert "不安全" in body["detail"]
    assert_nothing_created(client)


def test_l3_fake_ai_enabled_is_the_single_gate(monkeypatch):
    monkeypatch.delenv("MIR_FAKE_AI", raising=False)
    assert llm.fake_ai_enabled() is False
    monkeypatch.setenv("MIR_FAKE_AI", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-not-a-real-key")
    with pytest.raises(llm.LLMError):
        llm.fake_ai_enabled()
    with pytest.raises(llm.LLMError):
        llm.get_client()


# =====================================================================================================
# L4: uploads are not "no link"
# =====================================================================================================

def test_l4_newsletter_does_not_warn_about_a_missing_link_for_an_upload():
    up = db.Report(id=1, url="upload://" + "a" * 64, source_type="upload", title="U")
    web = db.Report(id=2, url="ftp://example.com/x", source_type="tavily", title="W")
    assert newsletter.reports_without_link([(up, "", ""), (web, "", "")]) == [2]


def test_l4_export_flags_do_not_say_no_link_for_an_upload():
    up = db.Report(id=1, url="upload://" + "a" * 64, source_type="upload", internal_only=True, title="U",
                   summary="s", status="summarized")
    web = db.Report(id=2, url="ftp://example.com/x", source_type="tavily", title="W", summary="s", status="summarized")
    assert "沒有可用的原文連結" not in export._flags(up, None, [])
    assert "內部購買，僅限內部使用" in export._flags(up, None, [])
    assert "沒有可用的原文連結" in export._flags(web, None, [])


# =====================================================================================================
# L5: one INTERNAL_LIBRARY
# =====================================================================================================

def test_l5_internal_library_is_defined_once():
    assert db.INTERNAL_LIBRARY == "Internal Insight"
    assert upload.INTERNAL_LIBRARY is curation.INTERNAL_LIBRARY is summarize.INTERNAL_LIBRARY is db.INTERNAL_LIBRARY
    defined = [p.name for p in SRC.rglob("*.py") if re.search(r"^INTERNAL_LIBRARY\s*=", p.read_text(encoding="utf-8"), re.M)]
    assert defined == ["db.py"]


# =====================================================================================================
# L6: child process: reaped, redacted output, bounded log
# =====================================================================================================

def test_l6_spawn_upload_waits_for_the_child(tmp_path, monkeypatch):
    waited = threading.Event()

    class FakeProc:
        pid = 4321

        def wait(self):
            waited.set()

    monkeypatch.setattr(routes_uploads.subprocess, "Popen", lambda *a, **k: FakeProc())
    assert routes_uploads.spawn_upload(7, tmp_path / "mir.db") == 4321
    assert waited.wait(5)                                       # something called wait(): no zombie
    assert (tmp_path / routes_uploads.LOG_NAME).exists()


def test_l6_a_big_log_is_moved_aside(tmp_path):
    log = tmp_path / "upload_process.log"
    log.write_bytes(b"x" * 100)
    routes_uploads._rotate_log(log, max_bytes=10)
    assert not log.exists() and (tmp_path / "upload_process.log.1").read_bytes() == b"x" * 100
    log.write_bytes(b"y" * 50)
    routes_uploads._rotate_log(log, max_bytes=10)
    assert (tmp_path / "upload_process.log.1").read_bytes() == b"y" * 50          # one old copy only
    log.write_bytes(b"z")
    routes_uploads._rotate_log(log, max_bytes=10)
    assert log.read_bytes() == b"z"                                                # small: left alone


def test_l6_the_child_output_is_redacted(monkeypatch):
    from mir import process_upload
    out, err = io.StringIO(), io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(process_upload, "get_engine", lambda *a, **k: object())

    def noisy(report_id, *, engine):
        print(f"token {KEY_LIKE} in stdout")
        print(f"token {KEY_LIKE} in stderr", file=sys.stderr)

    monkeypatch.setattr(process_upload, "process_upload", noisy)
    assert process_upload.main(["--id", "5"]) == 0
    assert KEY_LIKE not in out.getvalue() and KEY_LIKE not in err.getvalue()
    assert "in stdout" in out.getvalue() and "in stderr" in err.getvalue()


# =====================================================================================================
# L7: page limit message
# =====================================================================================================

def test_l7_page_limit_message_uses_the_setting(client, monkeypatch):
    import mir.settings as mir_settings
    real = mir_settings.load_extract_settings
    monkeypatch.setattr(mir_settings, "load_extract_settings",
                        lambda *a, **k: dataclasses.replace(real(*a, **k), max_pdf_pages=2))
    body = assert_error(post(client, make_pdf(pages=3, text="Page text about industrial Ethernet. " * 3), "long.pdf"),
                        422, "too_many_pages")
    assert "2 頁" in body["detail"] and "300" not in body["detail"]


# =====================================================================================================
# L8: the weekly-run message
# =====================================================================================================

def _run(child_, engine_, retry_result):
    from mir import scheduled_run
    result = FakePipelineResult(steps=[FakeStep("篩選")])
    result.upload_retry = retry_result
    child_["pipeline_result"] = result
    assert scheduled_run.run_scheduled(child_["row_id"], engine=engine_, echo=lambda *_: None) == 0
    with Session(engine_) as session:
        return session.get(db.ScheduledRun, child_["row_id"]).message


def test_l8_scheduled_message_lists_uploads_that_still_fail(engine, child):
    message = _run(child, engine, upload.RetryResult(found=3, retried_ok=1, still_failed=2))
    assert "重試失敗的上傳 3 份（仍失敗 2、未重跑 0）" in message


def test_l8_scheduled_message_notes_a_cost_cap_and_the_monthly_cap(engine, child):
    message = _run(child, engine, upload.RetryResult(found=3, retried_ok=1, not_tried=2, cap_stop=True))
    assert "未重跑 2" in message and "剩下的下次繼續" in message
    from mir import scheduled_run
    with Session(engine) as session, session.begin():
        r = db.ScheduledRun(trigger="manual", status="running", pid=1, started_at=utcnow())
        session.add(r)
        session.flush()
        child["row_id"] = r.id
    message = _run(child, engine, upload.RetryResult(found=2, not_tried=2, budget_stop=True))
    assert scheduled_run.MONTHLY_CAP_TEXT in message and "上傳重試停止" in message


def test_l8_scheduled_message_is_quiet_when_every_retry_worked(engine, child):
    message = _run(child, engine, upload.RetryResult(found=2, retried_ok=2))
    assert "重試失敗的上傳" not in message
