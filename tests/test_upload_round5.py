"""s20 upload backend, round 5: the XMP packet of a PDF is checked the strictest simple way.

Rules under test: only no filter or exactly FlateDecode (no DecodeParms) is accepted, anything else is rejected;
the packet is read as text in every plausible encoding and searched whole for the Confidential word.
New tests only; the locked s20 tests are not changed. No network, no real AI, no key-like literals.
"""

from __future__ import annotations

import io
import time
import zlib

import pytest

from mir import upload_worker
from tests.upload_support import ok_pdf


def build_pdf(stream_bytes: bytes, extra: dict | None = None, *, filter_name: str | None = None) -> bytes:
    """A small PDF whose catalog /Metadata is a stream with exactly the given bytes and dictionary entries."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import EncodedStreamObject, NameObject
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(ok_pdf(1))))
    stream = EncodedStreamObject()
    stream._data = stream_bytes
    stream[NameObject("/Type")] = NameObject("/Metadata")
    stream[NameObject("/Subtype")] = NameObject("/XML")
    if filter_name is not None:
        stream[NameObject("/Filter")] = NameObject(filter_name)
    for key, value in (extra or {}).items():
        stream[NameObject(key)] = value
    writer._root_object[NameObject("/Metadata")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def plain(packet: str | bytes, encoding: str = "utf-8") -> bytes:
    data = packet.encode(encoding) if isinstance(packet, str) else packet
    return build_pdf(data)


HEAD = '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF>'
TAIL = "</rdf:RDF></x:xmpmeta><?xpacket end='w'?>"


def packet(inner: str) -> str:
    return f"{HEAD}{inner}{TAIL}"


# ---------- the word is found wherever it hides ----------

def test_r5_long_attribute_open_tag_with_the_word_in_the_body_is_rejected():
    inner = '<dc:title ' + 'a="' + "x" * 2000 + '"><rdf:li>Confidential</rdf:li></dc:title>'
    assert upload_worker.pdf_confidential_property(plain(packet(inner))) == "XMP"


def test_r5_misnested_and_unclosed_tags_are_rejected():
    inner = "<dc:title><rdf:Alt></dc:title><rdf:li>Confidential<dc:subject>"
    assert upload_worker.pdf_confidential_property(plain(packet(inner))) == "XMP"


def test_r5_a_prefix_other_than_dc_is_rejected():
    inner = '<x:title xmlns:x="http://purl.org/dc/elements/1.1/">Confidential</x:title>'
    assert upload_worker.pdf_confidential_property(plain(packet(inner))) == "XMP"


def test_r5_attribute_form_keywords_is_rejected():
    inner = "<rdf:Description pdf:Keywords='Confidential'/>"
    assert upload_worker.pdf_confidential_property(plain(packet(inner))) == "XMP"


@pytest.mark.parametrize("word", ["Conf&#105;dential", "Conf&#x69;dential", "Confid&#101;ntial", "Conf&amp;#105;dential"])
def test_r5_entity_escaped_word_is_rejected(word):
    assert upload_worker.pdf_confidential_property(plain(packet(f"<dc:title>{word}</dc:title>"))) == "XMP"


@pytest.mark.parametrize("encoding", ["utf-32-le", "utf-32-be", "utf-16-le", "utf-16-be", "utf-32", "utf-16"])
def test_r5_wide_encodings_are_rejected(encoding):
    text = packet("<dc:title>Confidential</dc:title>")
    assert upload_worker.pdf_confidential_property(plain(text, encoding)) == "XMP"


def test_r5_cdata_is_rejected():
    inner = "<dc:title><![CDATA[Confidential]]></dc:title>"
    assert upload_worker.pdf_confidential_property(plain(packet(inner))) == "XMP"
    split = "<dc:title>Conf<![CDATA[]]>idential</dc:title>"
    assert upload_worker.pdf_confidential_property(plain(packet(split))) == "XMP"


def test_r5_the_chinese_word_is_rejected_in_utf8_and_big5():
    text = packet("<dc:title>機密 報告</dc:title>")
    assert upload_worker.pdf_confidential_property(plain(text)) == "XMP"
    assert upload_worker.pdf_confidential_property(plain(text, "big5")) == "XMP"


def test_r5_the_word_in_a_msip_label_name_is_rejected():
    inner = '<rdf:Description MSIP_Label_0a1b_Name="Confidential"/>'
    assert upload_worker.pdf_confidential_property(plain(packet(inner))) == "XMP"


def test_r5_a_word_outside_the_text_tags_is_rejected_too():
    inner = "<dc:title>Annual report</dc:title><other>Confidential</other>"
    assert upload_worker.pdf_confidential_property(plain(packet(inner))) == "XMP"


def test_r5_clean_packets_are_accepted_in_every_encoding():
    text = packet("<dc:title>Annual report</dc:title><pdf:Keywords>ethernet, gateway</pdf:Keywords>")
    for encoding in ("utf-8", "utf-16", "utf-32", "big5"):
        assert upload_worker.pdf_confidential_property(plain(text, encoding)) is None


def test_r5_a_clean_flate_packet_is_accepted_with_flate_names():
    raw = zlib.compress(packet("<dc:title>Annual report</dc:title>").encode())
    assert upload_worker.pdf_confidential_property(build_pdf(raw, filter_name="/FlateDecode")) is None
    assert upload_worker.pdf_confidential_property(build_pdf(raw, filter_name="/Fl")) is None


def test_r5_a_one_element_flate_array_is_accepted_and_still_searched():
    from pypdf.generic import ArrayObject, NameObject
    clean = zlib.compress(packet("<dc:title>Annual report</dc:title>").encode())
    bad = zlib.compress(packet("<dc:title>Confidential</dc:title>").encode())
    one = {"/Filter": ArrayObject([NameObject("/FlateDecode")])}
    assert upload_worker.pdf_confidential_property(build_pdf(clean, one)) is None
    assert upload_worker.pdf_confidential_property(build_pdf(bad, one)) == "XMP"


# ---------- anything but plain or plain flate is rejected ----------

def test_r5_decode_parms_are_rejected():
    from pypdf.generic import DictionaryObject, NameObject, NumberObject
    parms = DictionaryObject({NameObject("/Predictor"): NumberObject(1)})
    raw = zlib.compress(packet("<dc:title>Annual report</dc:title>").encode())
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(build_pdf(raw, {"/DecodeParms": parms}, filter_name="/FlateDecode"))


def test_r5_asciihex_and_filter_chains_are_rejected():
    from pypdf.generic import ArrayObject, NameObject
    hexed = b"3C783E3C2F783E>"
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(build_pdf(hexed, filter_name="/ASCIIHexDecode"))
    chain = {"/Filter": ArrayObject([NameObject("/ASCIIHexDecode"), NameObject("/FlateDecode")])}
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(build_pdf(hexed, chain))


def test_r5_truncated_and_corrupt_flate_are_rejected():
    raw = zlib.compress(packet("<dc:title>Annual report</dc:title>" * 50).encode())
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(build_pdf(raw[: len(raw) // 2], filter_name="/FlateDecode"))
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(build_pdf(b"\x78\x9c" + bytes(range(7, 60)), filter_name="/FlateDecode"))


def test_r5_a_flate_bomb_is_rejected():
    comp = zlib.compressobj(9)
    parts = [comp.compress(b" " * (1 << 20)) for _ in range(8)] + [comp.flush()]
    bomb = b"".join(parts)
    assert len(bomb) < upload_worker.XMP_MAX_BYTES
    with pytest.raises(upload_worker.LimitExceeded):
        upload_worker.pdf_confidential_property(build_pdf(bomb, filter_name="/FlateDecode"))


# ---------- linear time ----------

def test_r5_one_mib_of_msip_prefix_finishes_fast():
    raw = (b"MSIP_Label_" * (upload_worker.XMP_MAX_BYTES // 11 + 1))[: upload_worker.XMP_MAX_BYTES]
    started = time.perf_counter()
    assert upload_worker.xmp_confidential_label(raw) is None
    assert time.perf_counter() - started < 2


def test_r5_one_mib_of_unclosed_title_tags_finishes_fast():
    raw = (b"<dc:title " * (upload_worker.XMP_MAX_BYTES // 10 + 1))[: upload_worker.XMP_MAX_BYTES]
    started = time.perf_counter()
    assert upload_worker.xmp_confidential_label(raw) is None
    assert time.perf_counter() - started < 2


def test_r5_one_mib_through_the_pdf_path_finishes_fast():
    raw = (b"<dc:title " * (upload_worker.XMP_MAX_BYTES // 10 + 1))[: upload_worker.XMP_MAX_BYTES]
    started = time.perf_counter()
    assert upload_worker.pdf_confidential_property(plain(raw)) is None
    assert time.perf_counter() - started < 2
