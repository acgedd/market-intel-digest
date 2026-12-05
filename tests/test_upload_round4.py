"""s20 upload backend, round 4 (targeted security fixes R1-R5).

New tests only; the locked s20 tests are not changed. No network, no real AI, no key-like literals.
Every hostile file is built here; nothing big is kept in memory except the one 100 MB stream that is
generated in chunks and compressed (about 100 KB).
"""

from __future__ import annotations

import io
import struct
import time
import zipfile
import zlib

import pytest

from mir import settings as mir_settings, upload, upload_worker
from tests.test_upload_api import assert_error, assert_nothing_created
from tests.test_upload_final import _NoSpawnContext, cfg, no_zipfile, pdf_with_xmp, title, xmp  # noqa: F401
from tests.upload_support import (  # noqa: F401  (fixtures are used by name)
    LONG_TEXT, account, ai_ready, client, make_client, make_docx, make_pdf, mir_db, ok_pdf, post)


# =====================================================================================================
# R1: another end-record signature inside the real record must not hide the central directory claim
# =====================================================================================================

def many_entry_zip(count: int) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for i in range(count):
            z.writestr(f"e{i}.txt", b"")
    return buf.getvalue()


ZIP200 = many_entry_zip(200)         # built at import: the no_zipfile fixture forbids zipfile.ZipFile in the tests


def eocd_with_second_signature(data: bytes) -> bytes:
    """The disk-number fields of the real end record (bytes 4..8) hold a second end-record signature, so the LAST
    signature in the file is 18 bytes from the end (an incomplete record) while zipfile still reads the real one."""
    out = bytearray(data)
    out[-18:-14] = b"PK\x05\x06"
    return bytes(out)


def test_r1_the_crafted_file_is_a_real_zip_with_200_entries_for_zipfile():
    data = eocd_with_second_signature(ZIP200)
    assert data[-22:-18] == b"PK\x05\x06" and data[-18:-14] == b"PK\x05\x06"
    assert len(zipfile.ZipFile(io.BytesIO(data)).infolist()) == 200


def test_r1_the_claim_is_read_from_the_real_record_not_only_the_last_signature():
    data = eocd_with_second_signature(ZIP200)
    found = upload._central_directory_size_and_count(data)
    assert found is not None and found[1] == 200 and found[0] > 0


def test_r1_a_second_signature_in_the_record_is_rejected_before_zipfile_is_built(no_zipfile):
    data = eocd_with_second_signature(ZIP200)
    with pytest.raises(upload.UploadError) as caught:
        upload.detect_kind(data, ".docx", cfg(max_zip_entries=50))
    assert caught.value.status == 422 and caught.value.code == "bad_structure"


def test_r1_the_claim_check_alone_rejects_it_without_the_signature_count(no_zipfile, monkeypatch):
    monkeypatch.setattr(upload, "CENTRAL_ENTRY_SIG", b"\xff\xff\xff\xff\xff")      # switch the second guard off
    data = eocd_with_second_signature(ZIP200)
    with pytest.raises(upload.UploadError) as caught:
        upload.check_zip_limits(data, cfg(max_zip_entries=50))
    assert caught.value.status == 422 and caught.value.code == "bad_structure"


def test_r1_a_signature_inside_the_comment_does_not_lower_the_claim():
    plain = make_docx()
    expected = upload._central_directory_size_and_count(plain)
    noisy = bytearray(plain)
    noisy[-18:-14] = b"PK\x05\x06"
    assert upload._central_directory_size_and_count(bytes(noisy)) == expected


def test_r1_a_normal_docx_still_passes():
    assert upload.detect_kind(make_docx(), ".docx") == "office"


# =====================================================================================================
# R2: the zip64 record is read from where the locator says, and the signature count is capped
# =====================================================================================================

def zip64_with_extensible_data(data: bytes, *, entries: int, size: int, extra: int = 16) -> bytes:
    """A plain zip whose zip64 end record has `extra` bytes of extensible data (so the record is not 56 bytes and
    is not found 56 bytes before the locator); the locator names its true offset. The normal record is left as is."""
    body, eocd = data[:-22], data[-22:]
    rec = (struct.pack("<4sQ2H2L4Q", b"PK\x06\x06", 44 + extra, 45, 45, 0, 0, entries, entries, size, 0)
           + bytes(extra))
    locator = struct.pack("<4sLQL", b"PK\x06\x07", 0, len(body), 1)
    return body + rec + locator + eocd


HUGE = {"entries": 3_000_000, "size": 900_000_000}


def test_r2_the_record_behind_the_locator_offset_is_read():
    data = zip64_with_extensible_data(make_docx(), **HUGE)
    assert data[len(data) - 22 - 20 - 56:][:4] != b"PK\x06\x06"          # not where the old code looked
    assert upload._central_directory_size_and_count(data) == (HUGE["size"], HUGE["entries"])


def test_r2_a_zip64_record_with_extensible_data_is_rejected_before_zipfile_is_built(no_zipfile):
    with pytest.raises(upload.UploadError) as caught:
        upload.detect_kind(zip64_with_extensible_data(make_docx(), **HUGE), ".docx")
    assert caught.value.status == 422 and caught.value.code == "bad_structure"


def test_r2_the_route_answers_422_for_it(client):
    assert_error(post(client, zip64_with_extensible_data(make_docx(), **HUGE), "z64.docx"), 422, "bad_structure")
    assert_nothing_created(client)


def test_r2_a_locator_offset_outside_the_file_does_not_crash():
    data = bytearray(zip64_with_extensible_data(make_docx(), **HUGE))
    loc = len(data) - 22 - 20
    data[loc + 8:loc + 16] = struct.pack("<Q", 2 ** 63)
    upload._central_directory_size_and_count(bytes(data))                  # no exception


def test_r2_more_central_directory_signatures_than_allowed_is_a_bomb_whatever_the_end_record_says(no_zipfile):
    stuffed = b"PK\x01\x02" * 100 + make_docx()
    with pytest.raises(upload.UploadError) as caught:
        upload.detect_kind(stuffed, ".docx", cfg(max_zip_entries=50))
    assert caught.value.status == 422 and caught.value.code == "bad_structure"
    with pytest.raises(upload.UploadError):
        upload.check_zip_limits(stuffed, cfg(max_zip_entries=50))


def test_r2_a_normal_file_is_under_the_signature_cap():
    docx = make_docx()
    assert docx.count(b"PK\x01\x02") < upload.load_upload_settings().max_zip_entries


# =====================================================================================================
# R3: a /Metadata stream that cannot be read is a rejection, never a pass
# =====================================================================================================

def pdf_with_raw_metadata(stream_bytes: bytes, *, filter_name: str = "/FlateDecode") -> bytes:
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import EncodedStreamObject, NameObject
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(ok_pdf(1))))
    stream = EncodedStreamObject()
    stream._data = stream_bytes
    stream[NameObject("/Type")] = NameObject("/Metadata")
    stream[NameObject("/Subtype")] = NameObject("/XML")
    stream[NameObject("/Filter")] = NameObject(filter_name)
    writer._root_object[NameObject("/Metadata")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def compressed_packet_of(total: int, head: bytes) -> bytes:
    """`head` followed by spaces up to `total` bytes once decompressed, compressed in chunks (never all in memory)."""
    comp = zlib.compressobj(9)
    out = [comp.compress(head)]
    chunk = b" " * (1 << 20)
    remaining = total - len(head)
    while remaining > 0:
        step = min(remaining, len(chunk))
        out.append(comp.compress(chunk[:step]))
        remaining -= step
    out.append(comp.flush())
    return b"".join(out)


def test_r3_a_metadata_stream_that_decompresses_to_100_mb_is_rejected_not_passed():
    packet = compressed_packet_of(100_000_000, xmp(title("Project Confidential plan")).encode())
    data = pdf_with_raw_metadata(packet)
    assert len(data) < upload_worker.XMP_MAX_BYTES
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(data)


def test_r3_the_route_rejects_it_as_422(client):
    packet = compressed_packet_of(100_000_000, xmp(title("Project Confidential plan")).encode())
    assert_error(post(client, pdf_with_raw_metadata(packet), "big.pdf"), 422, "bad_structure")
    assert_nothing_created(client)


def test_r3_a_metadata_stream_with_an_unknown_filter_is_rejected():
    data = pdf_with_raw_metadata(b"not a real stream", filter_name="/NoSuchFilter")
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(data)


def test_r3_a_corrupt_flate_metadata_stream_is_rejected():
    data = pdf_with_raw_metadata(b"\x78\x9c" + bytes(range(7, 60)))
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(data)


def test_r3_a_pdf_without_metadata_and_one_with_a_harmless_one_are_still_none():
    assert upload_worker.pdf_confidential_property(ok_pdf(1)) is None
    assert upload_worker.pdf_confidential_property(pdf_with_xmp(xmp(title("Annual report")).encode())) is None


def test_r3_an_unreadable_info_dictionary_is_rejected_too(monkeypatch):
    from pypdf import PdfReader

    def broken(_self):
        raise ValueError("bad info")
    monkeypatch.setattr(PdfReader, "metadata", property(broken))
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(ok_pdf(2))


# =====================================================================================================
# R4: the XMP search is linear, whatever the packet looks like
# =====================================================================================================

def test_r4_20000_unclosed_title_tags_finish_fast():
    packet = xmp("<dc:title>" * 20_000).encode()
    started = time.perf_counter()
    assert upload_worker.xmp_confidential_label(packet) is None
    assert time.perf_counter() - started < 5


def test_r4_20000_unfinished_open_tags_finish_fast():
    packet = xmp("<dc:title " * 20_000).encode()
    started = time.perf_counter()
    upload_worker.xmp_confidential_label(packet)
    assert time.perf_counter() - started < 5


def test_r4_many_closed_tags_finish_fast_and_the_word_in_the_last_one_is_found():
    packet = xmp(title("Annual report") * 5000 + title("Confidential")).encode()
    started = time.perf_counter()
    assert upload_worker.xmp_confidential_label(packet) == "XMP"
    assert time.perf_counter() - started < 5


def test_r4_an_unclosed_tag_is_searched_to_the_end_the_strict_way():
    assert upload_worker.xmp_confidential_label(xmp("<dc:title>" * 100 + "Confidential").encode()) == "XMP"


def test_r4_a_word_outside_the_text_tags_is_now_a_hit():
    # user decision 2026-12-05: whole-text XMP scan
    packet = xmp(title("Annual report") + "<other>Confidential</other>").encode()
    assert upload_worker.xmp_confidential_label(packet) == "XMP"


# =====================================================================================================
# R5: the text of an uploaded PDF is read through run_isolated (JSON reply, spawn handling, env scrub)
# =====================================================================================================

def test_r5_extract_text_of_a_pdf_goes_through_run_isolated_not_the_pickle_parser(monkeypatch):
    from mir import extract
    calls = []

    def fake(op, data, params, *, timeout, memory_mb):
        calls.append((op, params, timeout, memory_mb))
        return "text from the child"
    monkeypatch.setattr(upload, "run_isolated", fake)
    monkeypatch.setattr(extract, "parse_pdf_isolated",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("the pickle based parser was used")))
    assert upload.extract_text(ok_pdf(3), ".pdf") == "text from the child"
    op, params, timeout, memory_mb = calls[0]
    limits = mir_settings.load_extract_settings()
    assert op == "pdf_text" and params["max_pages"] == limits.max_pdf_pages
    assert params["max_stream_bytes"] == int(limits.pdf_max_decompressed_mb * 1024 * 1024)
    assert timeout == limits.pdf_parse_timeout_seconds and memory_mb == limits.pdf_max_memory_mb


def test_r5_the_real_child_reads_the_text_of_a_pdf():
    assert "Industrial" in upload.extract_text(ok_pdf(4), ".pdf")


def test_r5_a_spawn_failure_of_the_text_step_is_503(client, monkeypatch):
    monkeypatch.setattr(upload, "pdf_confidential_property", lambda *a, **k: None)     # only the text step spawns
    ctx = _NoSpawnContext()
    monkeypatch.setattr(upload_worker.multiprocessing, "get_context", lambda *_a, **_k: ctx)
    assert_error(post(client, ok_pdf(5)), 503, "worker_unavailable")
    assert_nothing_created(client)


def test_r5_the_page_limit_still_answers_too_many_pages(client, monkeypatch):
    import dataclasses
    real = mir_settings.load_extract_settings
    monkeypatch.setattr(mir_settings, "load_extract_settings",
                        lambda *a, **k: dataclasses.replace(real(*a, **k), max_pdf_pages=2))
    assert_error(post(client, make_pdf(pages=3, text=LONG_TEXT)), 422, "too_many_pages")


def test_r5_a_password_protected_pdf_is_still_encrypted_422(client):
    assert_error(post(client, make_pdf(encrypt=True)), 422, "encrypted")


def test_r5_a_pdf_with_more_text_than_the_limit_is_a_limit_failure(monkeypatch):
    with pytest.raises(upload.ExtractFailed) as caught:
        upload.extract_text(ok_pdf(6), ".pdf", cfg(max_extracted_chars=50))
    assert caught.value.kind == "limit"


def test_r5_the_child_reply_for_a_pdf_must_be_text():
    with pytest.raises(upload_worker.IsolatedFailure):
        upload_worker.decode_reply(b'["ok", 5]')


def test_r5_the_pdf_child_scrubs_secrets_from_its_environment(monkeypatch):
    monkeypatch.setenv("MIR_TEST_SECRET_TOKEN", "x")
    upload_worker._scrub_environment()
    import os
    assert "MIR_TEST_SECRET_TOKEN" not in os.environ
