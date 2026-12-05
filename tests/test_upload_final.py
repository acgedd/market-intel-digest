"""s20 upload backend, round 3 (final small fixes F1-F10).

New tests only; the locked s20 tests are not changed. No network, no real AI, no key-like literals.
Hostile files are tiny and built here; every child process in these tests ends within seconds.
"""

from __future__ import annotations

import dataclasses
import io
import json
import multiprocessing
import os
import pickle
import struct
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from mir import db, pipeline, scheduled_run, settings as mir_settings, upload, upload_worker
from mir.api import routes_uploads
from tests.test_pipeline import CONFIG, FakeLLM
from tests.test_scheduler import child, engine  # noqa: F401  (fixtures)
from tests.test_upload import row
from tests.test_upload_api import assert_error, assert_nothing_created
from tests.test_upload_hardening import insert_upload
from tests.upload_support import (  # noqa: F401  (fixtures are used by name)
    LONG_TEXT, account, ai_ready, all_reports, client, make_client, make_docx, make_pdf, make_pptx, mir_db, ok_pdf,
    post)


def cfg(**changes) -> upload.UploadSettings:
    return dataclasses.replace(upload.load_upload_settings(), **changes)


@pytest.fixture
def tweak(monkeypatch):
    original = upload.load_upload_settings

    def apply(**changes):
        monkeypatch.setattr(upload, "load_upload_settings", lambda *a, **k: dataclasses.replace(original(), **changes))
    return apply


class NoSearch:
    def search(self, **_kw):
        return {"results": []}


def run_with_retry(engine, monkeypatch, retry_result):
    """The real pipeline with nothing to search and a retry that returns `retry_result`."""
    monkeypatch.setattr(pipeline, "retry_failed_uploads", lambda *a, **k: retry_result)
    return pipeline.run_pipeline(["MT-01"], engine=engine, config=CONFIG, llm_client=FakeLLM([], []),
                                 search_client=NoSearch())


def scheduled(child_, engine_, summary):
    child_["pipeline_result"] = summary
    code = scheduled_run.run_scheduled(child_["row_id"], engine=engine_, echo=lambda *_: None)
    with Session(engine_) as session:
        r = session.get(db.ScheduledRun, child_["row_id"])
        return code, r.status, r.message


# =====================================================================================================
# F1: the monthly cap during the weekly upload retry makes the scheduled run an error
# =====================================================================================================

def test_f1_budget_stop_is_a_step_error_and_the_scheduled_run_is_error(engine, child, monkeypatch):
    summary = run_with_retry(engine, monkeypatch, upload.RetryResult(found=2, not_tried=2, budget_stop=True))
    step = summary.steps[-1]
    assert step.name == "重試失敗的上傳" and step.error and "本月 AI 花費上限" in step.error
    code, status, message = scheduled(child, engine, summary)
    assert code == 1 and status == "error"
    assert "重試失敗的上傳：達到本月 AI 花費上限，停止" in message and scheduled_run.MONTHLY_CAP_TEXT in message


def test_f1_the_per_run_cost_cap_stays_ok_with_the_note(engine, child, monkeypatch):
    summary = run_with_retry(engine, monkeypatch, upload.RetryResult(found=3, retried_ok=1, not_tried=2, cap_stop=True))
    assert summary.steps[-1].error is None
    code, status, message = scheduled(child, engine, summary)
    assert code == 0 and status == "ok" and scheduled_run.LIMIT_NOTE in message


# =====================================================================================================
# F2: an internal error of the retry is recorded as a step with an error
# =====================================================================================================

def test_f2_internal_error_of_the_retry_is_recorded_and_shown(engine, child, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(upload, "reap_stale_uploads", broken)         # the real retry hits it and catches it
    summary = pipeline.run_pipeline(["MT-01"], engine=engine, config=CONFIG, llm_client=FakeLLM([], []),
                                    search_client=NoSearch())
    step = summary.steps[-1]
    assert step.name == "重試失敗的上傳" and step.error
    assert summary.upload_retry is not None and summary.upload_retry.internal_error
    assert summary.upload_retry.found == 0 and summary.upload_retry.still_failed == 1
    code, status, message = scheduled(child, engine, summary)
    assert code == 1 and status == "error" and "重試失敗的上傳" in message


def test_f2_a_retry_that_found_nothing_and_broke_nothing_adds_no_step(engine, monkeypatch):
    summary = run_with_retry(engine, monkeypatch, upload.RetryResult())
    assert all(s.name != "重試失敗的上傳" for s in summary.steps) and summary.upload_retry is None


# =====================================================================================================
# F3: the library list is built from the one constant
# =====================================================================================================

def test_f3_libraries_use_the_internal_library_constant():
    assert db.INTERNAL_LIBRARY in mir_settings.LIBRARIES
    assert mir_settings.LIBRARIES == ("Public source", db.INTERNAL_LIBRARY)


# =====================================================================================================
# F4: a child that cannot be started is not "file damaged"
# =====================================================================================================

class _NoSpawnContext:
    """multiprocessing context whose Process cannot start (no memory, no handles ...)."""

    def __init__(self):
        self._real = multiprocessing.get_context("spawn")
        self.pipes = []

    def Pipe(self, duplex=True):  # noqa: N802 - same name as the real API
        ends = self._real.Pipe(duplex=duplex)
        self.pipes.append(ends)
        return ends

    def Process(self, *a, **k):  # noqa: N802
        class Broken:
            def start(self):
                raise OSError("cannot allocate memory")
        return Broken()


def test_f4_spawn_failure_is_its_own_failure_kind_and_closes_the_pipe(monkeypatch):
    ctx = _NoSpawnContext()
    monkeypatch.setattr(upload_worker.multiprocessing, "get_context", lambda *_a, **_k: ctx)
    with pytest.raises(upload_worker.IsolatedFailure) as caught:
        upload_worker.run_isolated("pdf_property", b"x", {}, timeout=5, memory_mb=64)
    assert caught.value.kind == "spawn"
    assert all(end.closed for pair in ctx.pipes for end in pair)


def test_f4_a_spawn_failure_while_reading_an_office_file_is_503_with_its_own_log_reason(client, monkeypatch):
    ctx = _NoSpawnContext()
    monkeypatch.setattr(upload_worker.multiprocessing, "get_context", lambda *_a, **_k: ctx)
    body = assert_error(post(client, make_docx(), "a.docx"), 503, "worker_unavailable")
    assert "損壞" not in body["detail"]
    assert_nothing_created(client)
    reasons = [a.reason or "" for a in db.recent_activity(100, engine=client.app.state.engine)]
    assert any("處理程序無法啟動" in r for r in reasons) and not any("bad_structure" in r for r in reasons)


def test_f4_a_spawn_failure_of_the_pdf_property_check_is_503_too(client, monkeypatch):
    ctx = _NoSpawnContext()
    monkeypatch.setattr(upload_worker.multiprocessing, "get_context", lambda *_a, **_k: ctx)
    assert_error(post(client, ok_pdf(1)), 503, "worker_unavailable")


# =====================================================================================================
# F5: the stale-row reap only opens a write transaction when a stale row exists
# =====================================================================================================

def test_f5_no_stale_row_means_no_write_transaction(client, monkeypatch):
    calls = []
    real = upload.reap_stale_uploads
    monkeypatch.setattr(upload, "reap_stale_uploads", lambda *a, **k: calls.append(1) or real(*a, **k))
    assert post(client, ok_pdf(1)).status_code == 202
    assert calls == []


def test_f5_a_stale_row_is_still_reaped_by_the_route(client, monkeypatch):
    calls = []
    real = upload.reap_stale_uploads
    monkeypatch.setattr(upload, "reap_stale_uploads", lambda *a, **k: calls.append(1) or real(*a, **k))
    stale = insert_upload(client, started=datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=3))
    assert post(client, ok_pdf(2)).status_code == 202
    assert calls == [1] and row(client, stale).upload_status == "failed"


def test_f5_has_stale_uploads_is_a_plain_read(client):
    settings = upload.load_upload_settings()
    with Session(client.app.state.engine) as session:
        assert upload.has_stale_uploads(session, settings, legacy=False) is False
    insert_upload(client, started=datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=3))
    with Session(client.app.state.engine) as session:
        assert upload.has_stale_uploads(session, settings, legacy=False) is True
        assert upload.has_stale_uploads(session, settings, now=datetime.now(UTC).replace(tzinfo=None)
                                        - timedelta(days=1), legacy=False) is False


# =====================================================================================================
# F6: the zip's end record is read before zipfile.ZipFile is built
# =====================================================================================================

@pytest.fixture
def no_zipfile(monkeypatch):
    """Any attempt to open a zip fails the test: the check must stop the file first."""
    def forbidden(*_a, **_k):
        raise AssertionError("zipfile.ZipFile was built before the central directory was checked")
    monkeypatch.setattr(upload.zipfile, "ZipFile", forbidden)


def zip64_tail(data: bytes, *, entries: int, size: int, prefix: bytes = b"") -> bytes:
    """`data` (a plain zip without a comment) with a zip64 end record and locator in front of the normal record,
    and the normal record's fields set to the zip64 escape values."""
    body, eocd = data[:-22], bytearray(data[-22:])
    rec = struct.pack("<4sQ2H2L4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, entries, entries, size, 0)
    locator = struct.pack("<4sLQL", b"PK\x06\x07", 0, len(body), 1)
    eocd[10:12] = struct.pack("<H", 0xFFFF)
    eocd[12:16] = struct.pack("<L", 0xFFFFFFFF)
    return prefix + body + rec + locator + bytes(eocd)


def test_f6_config_has_the_central_directory_cap():
    assert upload.load_upload_settings().max_central_dir_kb == 5120


def test_f6_central_directory_over_the_size_cap_is_rejected_before_zipfile(no_zipfile):
    with pytest.raises(upload.UploadError) as caught:
        upload.detect_kind(make_docx(), ".docx", cfg(max_central_dir_kb=0))
    assert caught.value.status == 422 and caught.value.code == "bad_structure"


def test_f6_more_entries_than_allowed_is_rejected_before_zipfile(no_zipfile):
    with pytest.raises(upload.UploadError) as caught:
        upload.detect_kind(make_docx(), ".docx", cfg(max_zip_entries=2))
    assert caught.value.status == 422 and caught.value.code == "bad_structure"


def test_f6_the_same_answer_as_the_other_zip_limits():
    plain = make_docx()
    with pytest.raises(upload.UploadError) as early:
        upload.detect_kind(plain, ".docx", cfg(max_central_dir_kb=0))
    with pytest.raises(upload.UploadError) as late:
        upload.check_zip_limits(plain, cfg(max_unzipped_mb=0.0005))
    assert (early.value.status, early.value.code, early.value.detail) == (late.value.status, late.value.code,
                                                                         late.value.detail)


def test_f6_a_zip64_record_with_a_huge_central_directory_is_rejected(no_zipfile):
    data = zip64_tail(make_docx(), entries=3_000_000, size=900_000_000)
    with pytest.raises(upload.UploadError) as caught:
        upload.detect_kind(data, ".docx")
    assert caught.value.status == 422 and caught.value.code == "bad_structure"


def test_f6_data_in_front_of_the_zip_does_not_hide_the_zip64_claim(no_zipfile):
    data = zip64_tail(make_docx(), entries=3_000_000, size=900_000_000, prefix=b"\x00" * 1000)
    with pytest.raises(upload.UploadError) as caught:
        upload.detect_kind(data, ".docx")
    assert caught.value.code == "bad_structure"


def test_f6_the_claim_is_read_from_the_end_of_big_files_only():
    plain = make_docx()
    assert upload._central_directory_size_and_count(b"\x00" * 300_000 + plain) == \
        upload._central_directory_size_and_count(plain)


@pytest.mark.parametrize("data", [b"PK\x05\x06" + bytes(5), b"PK\x05\x06", bytes(100), b"PK\x03\x04" + bytes(40),
                                  b"PK\x06\x07" + bytes(16) + b"PK\x05\x06" + bytes(18)],
                         ids=["short-eocd", "bare-signature", "zeros", "local-header-only", "locator-without-record"])
def test_f6_a_malformed_end_record_is_the_type_mismatch_answer(data):
    with pytest.raises(upload.UploadError) as caught:
        upload.detect_kind(data, ".docx")
    assert caught.value.status == 415 and caught.value.code == "type_mismatch"


def test_f6_a_normal_docx_still_passes_and_the_route_answers_as_before(client):
    assert upload.detect_kind(make_docx(), ".docx") == "office"
    assert post(client, make_docx(), "ok.docx").status_code == 202


def test_f6_the_route_rejects_a_zip64_claim_with_422(client):
    body = assert_error(post(client, zip64_tail(make_docx(), entries=3_000_000, size=900_000_000), "bomb.docx"),
                        422, "bad_structure")
    assert "解壓後太大" in body["detail"]
    assert_nothing_created(client)


# =====================================================================================================
# F7: every body paragraph (empty ones too) counts against the cell limit
# =====================================================================================================

def empty_paragraph_docx(count: int) -> bytes:
    import docx
    d = docx.Document()
    d.add_paragraph(LONG_TEXT)
    for _ in range(count):
        d.add_paragraph()
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_f7_docx_empty_paragraphs_are_counted():
    data = empty_paragraph_docx(300)
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.docx_text(data, upload_worker.Budget(max_chars=10**6, max_cells=100))
    assert "Industrial" in upload_worker.docx_text(data, upload_worker.Budget(max_chars=10**6, max_cells=10_000))


def test_f7_docx_table_cell_with_empty_paragraphs_is_counted():
    import docx
    d = docx.Document()
    d.add_paragraph(LONG_TEXT)
    cell = d.add_table(rows=1, cols=1).cell(0, 0)
    for _ in range(300):
        cell.add_paragraph()
    buf = io.BytesIO()
    d.save(buf)
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.docx_text(buf.getvalue(), upload_worker.Budget(max_chars=10**6, max_cells=100))


def test_f7_docx_header_with_empty_paragraphs_is_counted():
    import docx
    d = docx.Document()
    d.add_paragraph(LONG_TEXT)
    header = d.sections[0].header
    for _ in range(300):
        header.add_paragraph()
    buf = io.BytesIO()
    d.save(buf)
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.docx_text(buf.getvalue(), upload_worker.Budget(max_chars=10**6, max_cells=100))


def test_f7_pptx_empty_paragraphs_are_counted():
    from pptx import Presentation
    prs = Presentation(io.BytesIO(make_pptx()))
    frame = prs.slides[0].shapes[1].text_frame
    for _ in range(300):
        frame.add_paragraph()
    buf = io.BytesIO()
    prs.save(buf)
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pptx_text(buf.getvalue(), upload_worker.Budget(max_chars=10**6, max_cells=100))
    assert "Industrial" in upload_worker.pptx_text(buf.getvalue(), upload_worker.Budget(max_chars=10**6, max_cells=10_000))


def test_f7_normal_office_files_stay_far_below_the_limit():
    assert "Industrial" in upload.extract_text(make_docx(), ".docx")
    assert "Industrial" in upload.extract_text(make_pptx(), ".pptx")


# =====================================================================================================
# F8: the parent never unpickles what the child sends
# =====================================================================================================

def test_f8_a_real_child_answers_with_json_and_the_parent_never_unpickles(monkeypatch):
    from multiprocessing.reduction import ForkingPickler

    def forbidden(*_a, **_k):
        raise AssertionError("the parent unpickled bytes from the child")

    monkeypatch.setattr(ForkingPickler, "loads", staticmethod(forbidden))
    monkeypatch.setattr(pickle, "loads", forbidden)
    text = upload_worker.run_isolated("office_text", make_docx(),
                                      {"ext": ".docx", "max_chars": 10**6, "max_cells": 10**6},
                                      timeout=60, memory_mb=1024)
    assert "Industrial" in text
    assert upload_worker.run_isolated("pdf_property", ok_pdf(1), {}, timeout=60, memory_mb=1024) is None


def test_f8_a_reply_bigger_than_the_limit_is_a_crash_not_a_memory_blow_up(monkeypatch):
    monkeypatch.setattr(upload_worker, "_reply_limit", lambda _params: 10)
    with pytest.raises(upload_worker.IsolatedFailure) as caught:
        upload_worker.run_isolated("office_text", make_docx(), {"ext": ".docx", "max_chars": 10**6, "max_cells": 10**6},
                                   timeout=60, memory_mb=1024)
    assert caught.value.kind == "crash"


def test_f8_encode_and_decode_round_trip():
    for kind, value in (("ok", "text 機密"), ("ok", None), ("limit", "cells"), ("memory", ""), ("password", "X"),
                        ("error", "ValueError")):
        assert upload_worker.decode_reply(upload_worker.encode_reply(kind, value)) == (kind, value)


def test_f8_a_lone_surrogate_does_not_break_the_reply():
    assert upload_worker.decode_reply(upload_worker.encode_reply("ok", "a\ud800b")) == ("ok", "a?b")


@pytest.mark.parametrize("raw", [
    pickle.dumps(("ok", "x")),                      # a pickle is not JSON
    b"\xff\xfe\x00",                                # not UTF-8
    b"",
    b"null",
    b'"ok"',
    b'["ok"]',
    b'["ok", "x", "y"]',
    b'["evil", "x"]',                               # kind not allowed
    b'["ok", 5]',                                   # value of the wrong type
    b'["ok", ["x"]]',
    b'["limit", null]',                             # only a successful check may carry null
    b'{"ok": "x"}',
    b"[" * 100_000,                                 # deeply nested
], ids=["pickle", "not-utf8", "empty", "null", "string", "one-item", "three-items", "bad-kind", "int-value",
        "list-value", "null-failure", "object", "deep"])
def test_f8_a_reply_of_the_wrong_shape_is_an_error_not_a_crash_of_the_parent(raw):
    with pytest.raises(upload_worker.IsolatedFailure) as caught:
        upload_worker.decode_reply(raw)
    assert caught.value.kind == "error"


def test_f8_office_text_must_come_back_as_text(monkeypatch):
    """A child that answers ok/null to an office_text request is wrong, not an empty document."""
    monkeypatch.setattr(upload_worker, "decode_reply", lambda _raw: ("ok", None))
    with pytest.raises(upload_worker.IsolatedFailure) as caught:
        upload_worker.run_isolated("office_text", make_docx(), {"ext": ".docx", "max_chars": 10**6, "max_cells": 10**6},
                                   timeout=60, memory_mb=1024)
    assert caught.value.kind == "error"


# =====================================================================================================
# F9: the XMP metadata of a PDF is checked too
# =====================================================================================================

XMP_HEAD = ('<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">')
XMP_TAIL = "</rdf:RDF></x:xmpmeta><?xpacket end='w'?>"


def xmp(inner: str) -> str:
    return (f'{XMP_HEAD}<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/" '
            f'xmlns:pdf="http://ns.adobe.com/pdf/1.3/" xmlns:pdfx="http://ns.adobe.com/pdfx/1.3/">{inner}'
            f"</rdf:Description>{XMP_TAIL}")


def title(text: str) -> str:
    return f'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">{text}</rdf:li></rdf:Alt></dc:title>'


def pdf_with_xmp(packet: bytes, *, flate: bool = False) -> bytes:
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(ok_pdf(1))))
    stream = DecodedStreamObject()
    stream.set_data(packet)
    stream[NameObject("/Type")] = NameObject("/Metadata")
    stream[NameObject("/Subtype")] = NameObject("/XML")
    if flate:
        stream = stream.flate_encode()
        stream[NameObject("/Type")] = NameObject("/Metadata")
        stream[NameObject("/Subtype")] = NameObject("/XML")
    writer._root_object[NameObject("/Metadata")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.mark.parametrize("inner,label", [
    (title("Project Confidential plan"), "XMP"),
    (title("機密 市場報告"), "XMP"),
    ('<dc:subject><rdf:Bag><rdf:li>internal</rdf:li><rdf:li>CONFIDENTIAL</rdf:li></rdf:Bag></dc:subject>', "XMP"),
    ("<pdf:Keywords>market, confidential</pdf:Keywords>", "XMP"),
    ("<dc:description><rdf:Alt><rdf:li>Confidential draft</rdf:li></rdf:Alt></dc:description>", "XMP"),
    ("<pdfx:MSIP_Label_0123abcd_Name>Confidential</pdfx:MSIP_Label_0123abcd_Name>", "XMP"),  # user decision 2026-12-05: whole-text XMP scan
    ('<rdf:Description MSIP_Label_0123abcd_Name="Confidential - Internal" />', "XMP"),  # user decision 2026-12-05: whole-text XMP scan
], ids=["title", "title-cjk", "subject", "keywords", "description", "msip-element", "msip-attribute"])
def test_f9_confidential_in_xmp_is_found(inner, label):
    assert upload_worker.pdf_confidential_property(pdf_with_xmp(xmp(inner).encode("utf-8"))) == label


def test_f9_xmp_written_as_utf16_is_found():
    packet = xmp(title("Confidential")).encode("utf-16")
    assert upload_worker.pdf_confidential_property(pdf_with_xmp(packet)) == "XMP"


def test_f9_xmp_in_a_compressed_stream_is_found():
    assert upload_worker.pdf_confidential_property(pdf_with_xmp(xmp(title("Confidential")).encode(), flate=True)) == "XMP"


def test_f9_a_harmless_xmp_is_none():
    harmless = xmp(title("Annual report") + "<pdf:Keywords>ethernet</pdf:Keywords>"
                   "<pdfx:MSIP_Label_0123abcd_Name>Public</pdfx:MSIP_Label_0123abcd_Name>")
    assert upload_worker.pdf_confidential_property(pdf_with_xmp(harmless.encode())) is None


def test_f9_a_broken_xmp_packet_is_still_searched():
    broken = ("<dc:title><rdf:Alt><rdf:li>Confidential</rdf:li></rdf:Alt></dc:title><rdf:oops").encode()
    assert upload_worker.pdf_confidential_property(pdf_with_xmp(broken)) == "XMP"


def test_f9_the_info_dictionary_is_still_checked_and_goes_first():
    data = make_pdf(info={"Title": "Confidential report"})
    assert upload_worker.pdf_confidential_property(data) == "Title"


def test_f9_a_pdf_without_metadata_is_none():
    assert upload_worker.pdf_confidential_property(ok_pdf(1)) is None


def test_f9_an_xmp_stream_over_1_mib_is_a_limit_not_a_pass():
    big = (xmp(title("Annual report")) + " " * (upload_worker.XMP_MAX_BYTES + 10)).encode()
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(pdf_with_xmp(big))


def test_f9_a_small_compressed_stream_that_expands_over_1_mib_is_a_limit_too():
    big = (xmp(title("Annual report")) + " " * (upload_worker.XMP_MAX_BYTES + 10)).encode()
    data = pdf_with_xmp(big, flate=True)
    assert len(data) < upload_worker.XMP_MAX_BYTES
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(data)


def test_f9_the_route_rejects_confidential_xmp_in_a_child_and_logs_nothing_from_the_file(client):
    data = pdf_with_xmp(xmp(title("Project Zulu Confidential")).encode())
    body = assert_error(post(client, data, "plain.pdf"), 422, "confidential_property")
    assert "Zulu" not in json.dumps(body, ensure_ascii=False)
    assert_nothing_created(client)
    assert not any("Zulu" in (a.reason or "") + (a.error or "")
                   for a in db.recent_activity(100, engine=client.app.state.engine))


def test_f9_the_route_rejects_an_oversize_xmp_as_unreadable(client):
    big = (xmp(title("Annual report")) + " " * (upload_worker.XMP_MAX_BYTES + 10)).encode()
    assert_error(post(client, pdf_with_xmp(big), "big-xmp.pdf"), 422, "bad_structure")
    assert_nothing_created(client)


def test_f9_the_route_accepts_a_pdf_with_a_harmless_xmp(client):
    assert post(client, pdf_with_xmp(xmp(title("Annual report")).encode()), "fine.pdf").status_code == 202


# =====================================================================================================
# F10: the child starts without the secrets of the parent
# =====================================================================================================

SECRET_NAMES = ("ANTHROPIC_API_KEY", "TAVILY_API_KEY", "SOME_OTHER_API_KEY", "MIR_SESSION_PEPPER",
                "MIR_ADMIN_PASSWORD_HASH", "MIR_ADMIN_USERNAME", "MIR_AUTH_DB_PATH")


class RecordingConn:
    def __init__(self):
        self.sent, self.closed = [], False

    def send_bytes(self, raw):
        self.sent.append(bytes(raw))

    def close(self):
        self.closed = True


def test_f10_secrets_are_removed_before_the_operation_runs(monkeypatch):
    for name in SECRET_NAMES:
        monkeypatch.setenv(name, "placeholder-value")
    monkeypatch.setenv("MIR_DB_PATH", "keep-me")
    seen = {}

    def spy(op, data, params):
        seen.update({name: os.environ.get(name) for name in (*SECRET_NAMES, "MIR_DB_PATH")})
        return "text"

    monkeypatch.setattr(upload_worker, "_run_op", spy)
    conn = RecordingConn()
    upload_worker._worker(conn, "office_text", b"", {}, 0)
    assert all(seen[name] is None for name in SECRET_NAMES)
    assert seen["MIR_DB_PATH"] == "keep-me"                     # only secrets go
    assert conn.closed and upload_worker.decode_reply(conn.sent[0]) == ("ok", "text")


def test_f10_secrets_are_removed_even_when_the_operation_fails(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-value")

    def failing(op, data, params):
        assert "ANTHROPIC_API_KEY" not in os.environ
        raise ValueError("bad file")

    monkeypatch.setattr(upload_worker, "_run_op", failing)
    conn = RecordingConn()
    upload_worker._worker(conn, "office_text", b"", {}, 0)
    assert upload_worker.decode_reply(conn.sent[0]) == ("error", "ValueError")


def test_f10_the_worker_reports_each_failure_kind_as_json(monkeypatch):
    def raise_(exc):
        def run(op, data, params):
            raise exc
        return run

    for exc, expected in ((upload_worker.LimitExceeded("cells"), ("limit", "cells")), (MemoryError(), ("memory", "")),
                          (RuntimeError("File has not been decrypted"), ("error", "RuntimeError")),
                          (RuntimeError("password required"), ("password", "RuntimeError"))):
        monkeypatch.setattr(upload_worker, "_run_op", raise_(exc))
        conn = RecordingConn()
        upload_worker._worker(conn, "office_text", b"", {}, 0)
        assert upload_worker.decode_reply(conn.sent[0]) == expected


def test_f10_the_secret_name_pattern_does_not_touch_ordinary_variables():
    for name in ("PATH", "SYSTEMROOT", "TEMP", "MIR_DB_PATH", "MIR_SCHEDULER", "PYTHONPATH"):
        assert not upload_worker.SECRET_NAME.search(name)
    for name in SECRET_NAMES:
        assert upload_worker.SECRET_NAME.search(name)


def test_f10_the_scrub_is_the_first_thing_the_child_does():
    import inspect
    source = inspect.getsource(upload_worker._worker)
    assert source.index("_scrub_environment()") < source.index("_run_op(")


def test_f10_a_real_child_still_works_after_the_scrub(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-value")
    text = upload.extract_text(make_docx(), ".docx")
    assert "Industrial" in text
    assert os.environ["ANTHROPIC_API_KEY"] == "placeholder-value"      # the parent keeps its own

