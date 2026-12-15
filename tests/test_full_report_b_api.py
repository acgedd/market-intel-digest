"""Full report, part B: what the API shows (has_pdf, summary_source, the detail fields) and the PDF route
GET /api/reports/{id}/pdf (contract sections 7 and 8; the contract itself is at the top of tests/test_full_report_b.py).

A temporary database, a login made up at run time, and MIR_PDF_DIR inside tmp_path. The "PDF" files here are a few
bytes: the route only sends what is on disk, it never parses it.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from urllib.parse import unquote

import pytest
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from mir import db
from tests.full_report_b_support import pdf_dir  # noqa: F401  (fixture)
from tests.test_curate_api import (CSRF, LIST_URL, account, add_report, classify, client, curation_list,  # noqa: F401
                                   make_client, mir_db)

TEXT_MARK = "ZQXREPORTTEXTMARK"
WEB_MARK = "ZQXWEBTEXTMARK"
LISTS = (LIST_URL, "/api/reports")
PDF_ROUTE = "/api/reports/{report_id}/pdf"
SENTENCE = "The switch market is expected to reach USD 5.8 billion by 2030."
ATTR_CHARS = r"[A-Za-z0-9!#$&+.^_`|~%-]"
DISPOSITION = re.compile(r'^(inline|attachment); filename="report-(\d+)\.pdf"; filename\*=UTF-8\'\'(' + ATTR_CHARS
                         + r"+)\.pdf$")


def fake_pdf(tag: str = "a") -> bytes:
    return b"%PDF-1.4\n% test file " + tag.encode() + b"\n" + bytes(range(256)) + b"\n%%EOF\n"


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def put_on_disk(folder, data: bytes) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sha_of(data)}.pdf").write_bytes(data)
    return sha_of(data)


def add_pdf_report(client, rid: int, folder, data: bytes | None = None, **fields) -> bytes:
    """A Full Report whose PDF is saved and whose summary was written from it."""
    data = fake_pdf(str(rid)) if data is None else data
    base = dict(content_type="full_report", report_access="free", summary_basis="report_pdf",
                pdf_sha256=put_on_disk(folder, data), pdf_bytes=len(data), pdf_pages=12, pdf_source="download",
                pdf_url=f"https://example.com/files/r{rid}.pdf", pdf_fetched_at=datetime(2026, 12, 14, 3, 0),
                access_evidence=f"下載成功：https://example.com/files/r{rid}.pdf",
                report_text=f"{SENTENCE} " + "Body of the report without figures. " * 40 + TEXT_MARK,
                report_text_used_chars=None, extracted_text=f"A page that announces the report. {WEB_MARK}")
    base.update(fields)
    add_report(client, rid, **base)
    return data


def set_report(client, rid: int, **fields) -> None:
    with Session(client.app.state.engine) as session, session.begin():
        for name, value in fields.items():
            setattr(session.get(db.Report, rid), name, value)


def detail(client, rid: int) -> dict:
    r = client.get(f"/api/reports/{rid}")
    assert r.status_code == 200, r.text
    return r.json()


def listed(client, url: str) -> dict[int, dict]:
    r = client.get(url, params={"page_size": 100, "include_hidden": "true"} if url == "/api/reports" else
                   {"page_size": 100})
    assert r.status_code == 200, r.text
    return {item["id"]: item for item in r.json()["items"]}


def keys_in(value) -> set[str]:
    """Every key anywhere in a JSON value."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_in(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys_in(v)}
    return set()


def error_rows(client) -> list:
    return [r for r in db.recent_activity(500, engine=client.app.state.engine) if r.status == "error"]


def get_pdf(client, rid: int | str = 1, **params):
    return client.get(f"/api/reports/{rid}/pdf", params=params or None)


# ======================================================================
# FP-17, FP-18: has_pdf and summary_source on the lists and the detail
# ======================================================================

def seed_sources(client, folder) -> dict[int, tuple[bool, str | None]]:
    """Reports of every kind; returns id -> (has_pdf, summary_source) as the API must show them."""
    add_pdf_report(client, 1, folder)                                              # Full Report, read in full
    add_report(client, 2, content_type="full_report")                              # Full Report, page only
    add_report(client, 3, content_type="news")
    add_report(client, 4, content_type="full_report", summary_basis="snippet_only")
    add_report(client, 5, content_type="full_report", status="new", summary=None, summary_basis=None)
    add_report(client, 6, content_type="news")                                     # the client says Full Report
    add_report(client, 7, content_type="full_report")                              # the client says News
    add_report(client, 8, content_type="short_article", summary_basis="snippet_only")
    add_report(client, 9)                                                          # not judged
    add_pdf_report(client, 10, folder, summary_basis="full_text")                  # PDF saved, summary from the page
    add_pdf_report(client, 11, folder, content_type="news")                        # summary from a PDF, typed News
    assert classify(client, {"content_type": "full_report"}, 6).status_code == 200
    assert classify(client, {"content_type": "news"}, 7).status_code == 200
    return {1: (True, "report_pdf"), 2: (False, "web_intro"), 3: (False, None), 4: (False, "web_intro"),
            5: (False, None), 6: (False, "web_intro"), 7: (False, None), 8: (False, None), 9: (False, None),
            10: (True, "web_intro"), 11: (True, "report_pdf")}


@pytest.mark.parametrize("url", LISTS)
def test_fp17_fp18_both_lists_show_whether_a_pdf_is_saved_and_what_the_summary_was_written_from(client, pdf_dir, url):
    expected = seed_sources(client, pdf_dir)
    items = listed(client, url)
    assert {rid: (items[rid]["has_pdf"], items[rid]["summary_source"]) for rid in expected} == expected
    assert all(type(item["has_pdf"]) is bool for item in items.values())


def test_fp17_fp18_the_detail_shows_the_same_two_values(client, pdf_dir):
    expected = seed_sources(client, pdf_dir)
    got = {rid: (detail(client, rid)["has_pdf"], detail(client, rid)["summary_source"]) for rid in expected}
    assert got == expected


def test_fp18_news_and_short_articles_are_shown_exactly_as_before(client, pdf_dir):
    seed_sources(client, pdf_dir)
    for url in LISTS:
        items = listed(client, url)
        assert items[3]["snippet_only"] is False and items[8]["snippet_only"] is True
        assert items[4]["snippet_only"] is True                    # the old flag is still there for a Full Report
        assert items[3]["summary_source"] is None and items[8]["summary_source"] is None
    assert detail(client, 3)["summary_basis"] == "full_text" and detail(client, 8)["summary_basis"] == "snippet_only"


def test_fp18_changing_the_type_by_hand_changes_the_label_at_once(client):
    add_report(client, 1, content_type="news")
    assert detail(client, 1)["summary_source"] is None
    assert classify(client, {"content_type": "full_report"}).status_code == 200
    assert detail(client, 1)["summary_source"] == "web_intro"
    assert curation_list(client)["items"][0]["summary_source"] == "web_intro"
    assert classify(client, {"content_type": None}).status_code == 200
    assert detail(client, 1)["summary_source"] is None


def test_fp17_the_detail_has_the_pdf_fields(client, pdf_dir):
    data = add_pdf_report(client, 1, pdf_dir)
    body = detail(client, 1)
    assert body["has_pdf"] is True and body["summary_source"] == "report_pdf" and body["summary_basis"] == "report_pdf"
    assert (body["pdf_pages"], body["pdf_bytes"], body["pdf_source"]) == (12, len(data), "download")
    assert body["pdf_url"] == "https://example.com/files/r1.pdf"
    assert body["access_evidence"] == "下載成功：https://example.com/files/r1.pdf"
    assert body["report_error"] is None and body["report_access"] == "free"
    assert body["report_text_cut"] is False and body["report_text_used_chars"] is None


def test_fp18_a_report_without_a_pdf_has_empty_pdf_fields(client):
    add_report(client, 1, content_type="full_report")
    body = detail(client, 1)
    assert body["has_pdf"] is False
    assert all(body[name] is None for name in ("pdf_pages", "pdf_bytes", "pdf_source", "pdf_url", "access_evidence",
                                               "report_error", "report_text_used_chars"))
    assert body["report_text_cut"] is False


def test_fp20_the_detail_says_when_only_the_first_part_was_read(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir, report_text="字" * 5000 + TEXT_MARK, report_text_used_chars=3000)
    add_pdf_report(client, 2, pdf_dir, report_text="字" * 5000, report_text_used_chars=5000)
    cut, whole = detail(client, 1), detail(client, 2)
    assert cut["report_text_cut"] is True and cut["report_text_used_chars"] == 3000
    assert whole["report_text_cut"] is False and whole["report_text_used_chars"] == 5000
    assert cut["summary_source"] == "report_pdf"


def test_fp19_a_failed_download_shows_its_reason_and_the_original_link(client):
    add_report(client, 1, content_type="full_report", report_access="failed", url="https://example.com/news/wp",
               access_evidence="取得失敗：HTTP 404", report_error="HTTP 404；連結不是 PDF")
    body = detail(client, 1)
    assert body["report_access"] == "failed" and body["report_error"] == "HTTP 404；連結不是 PDF"
    assert body["access_evidence"] == "取得失敗：HTTP 404" and body["url"] == "https://example.com/news/wp"
    assert body["summary_source"] == "web_intro" and body["has_pdf"] is False       # not 全文
    for url in LISTS:
        item = listed(client, url)[1]
        assert (item["report_access"], item["summary_source"], item["has_pdf"]) == ("failed", "web_intro", False)
        assert item["url"] == "https://example.com/news/wp"


def test_fp21_a_pdf_that_was_too_expensive_to_read_is_still_there_with_the_reason(client, pdf_dir):
    note = "預估費用 US$0.62 超過單份上限 US$0.5，沒有讀全文"
    add_pdf_report(client, 1, pdf_dir, summary_basis="full_text", report_error=note)
    body = detail(client, 1)
    assert body["has_pdf"] is True and body["summary_source"] == "web_intro" and body["report_error"] == note
    assert body["report_access"] == "free" and body["report_text_cut"] is False
    assert get_pdf(client, 1).status_code == 200


def test_fp22_a_pdf_report_without_a_summary_is_not_labelled(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir, status="new", summary=None, summary_basis=None)
    assert detail(client, 1)["summary_source"] is None and detail(client, 1)["has_pdf"] is True
    for url in LISTS:
        assert listed(client, url)[1]["summary_source"] is None


def test_fp26_the_manual_access_is_shown_and_the_automatic_one_is_kept(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir)
    assert classify(client, {"report_access": "paid"}).status_code == 200
    body = detail(client, 1)
    assert body["report_access"] == "paid" and body["has_pdf"] is True
    state = client.get("/api/reports/1/curation").json()["curation"]
    assert state["report_access"] == {"value": "paid", "auto": "free", "user": "paid"}
    assert curation_list(client, access="paid")["total"] == 1 and curation_list(client, access="free")["total"] == 0


@pytest.mark.parametrize("stored", ["../../x", "..\\..\\x", "0" * 63, "0" * 65, "A" * 64, "g" * 64, " " * 64, "x",
                                    "0" * 63 + "\n"])
def test_fp29_a_stored_name_that_is_not_64_hex_characters_counts_as_no_pdf(client, pdf_dir, stored):
    add_pdf_report(client, 1, pdf_dir)
    set_report(client, 1, pdf_sha256=stored)
    assert detail(client, 1)["has_pdf"] is False
    assert all(listed(client, url)[1]["has_pdf"] is False for url in LISTS)


# ======================================================================
# the PDF text never leaves the API
# ======================================================================

def test_fp25_the_pdf_text_is_in_no_response(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir, cited_numbers=json.dumps([{"number": "5.8", "quote": SENTENCE}]),
                   key_numbers=json.dumps([{"type": "市場規模", "value": "5.8 billion", "quote": SENTENCE}]),
                   summary="市場規模達 5.8 billion 美元。", key_points="[]", readers="[]")
    answers = [client.get("/api/reports/1"), client.get("/api/reports", params={"include_hidden": "true"}),
               client.get(LIST_URL), client.get("/api/reports/1/curation"), client.get("/api/reports/filters"),
               client.get("/api/newsletter")]
    for r in answers:
        assert r.status_code == 200, r.text
        assert TEXT_MARK not in r.text and WEB_MARK not in r.text, r.url
        found = keys_in(r.json())
        assert "report_text" not in found and "extracted_text" not in found, r.url
        assert "pdf_sha256" not in found, r.url                    # the file name on the server is not needed either


def test_fp17_numbers_of_a_pdf_summary_are_found_in_the_pdf_text(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir, cited_numbers=json.dumps([{"number": "5.8", "quote": SENTENCE}]),
                   summary="市場規模達 5.8 billion 美元。", key_points="[]", readers="[]")
    [evidence] = detail(client, 1)["number_evidence"]
    assert evidence["number"] == "5.8" and evidence["found"] is True and evidence["cited_by_ai"] is True
    assert "5.8 billion" in evidence["source_sentence"] and evidence["omitted"] is False


def test_fp17_a_number_the_ai_did_not_cite_is_looked_up_in_the_pdf_text_too(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir, cited_numbers="[]", summary="市場規模達 5.8 billion 美元。", key_points="[]",
                   readers="[]")
    [evidence] = detail(client, 1)["number_evidence"]
    assert evidence["cited_by_ai"] is False and evidence["found"] is True
    assert "5.8 billion" in evidence["source_sentence"]


def test_fp18_numbers_of_a_page_summary_are_still_looked_up_on_the_page(client, pdf_dir):
    """The PDF arrived later: the summary was written from the page, so the page is what it is checked against."""
    add_pdf_report(client, 1, pdf_dir, summary_basis="full_text", cited_numbers="[]",
                   summary="市場規模達 5.8 billion 美元。", key_points="[]", readers="[]")
    [evidence] = detail(client, 1)["number_evidence"]
    assert evidence["found"] is False and evidence["source_sentence"] is None


def quoted(body: dict) -> set[str]:
    """Every piece of source text one detail shows (the same string counts once)."""
    shown = {e[key] for e in body["number_evidence"] for key in ("source_sentence", "ai_quote")}
    shown |= {item["quote"] for field in ("cited_numbers", "key_numbers") for item in body[field]}
    return {text for text in shown if text}


def figures(count: int) -> tuple[list[str], str]:
    sentences = [f"Segment number {i} of the market reached USD {i}.5 billion in revenue during the year under review."
                 for i in range(11, 11 + count)]
    cited = json.dumps([{"number": f"{i}.5", "quote": s} for i, s in zip(range(11, 11 + count), sentences)])
    return sentences, cited


def test_fp17_quotes_from_the_pdf_text_have_the_same_2000_character_cap(client, pdf_dir):
    sentences, cited = figures(40)
    text = "\n".join(sentences) + "\n" + "Closing remarks without figures. " * 200 + TEXT_MARK
    assert len(text) * 30 // 100 > 2000
    add_pdf_report(client, 1, pdf_dir, report_text=text, cited_numbers=cited, summary="各區塊營收如引用。",
                   key_points="[]", readers="[]")
    body = detail(client, 1)
    shown = quoted(body)
    assert 10 <= len(shown) < 40 and sum(len(s) for s in shown) <= 2000
    assert any(e["omitted"] for e in body["number_evidence"])
    assert all(e["found"] for e in body["number_evidence"])       # left out for length, not "not in the source"
    assert TEXT_MARK not in json.dumps(body, ensure_ascii=False)


def test_fp17_the_30_percent_cap_is_counted_on_the_pdf_text_not_on_the_page(client, pdf_dir):
    sentences, cited = figures(6)
    text = "\n".join(sentences)                                    # about 600 characters: 30 % is about 180
    limit = len(text) * 30 // 100
    assert limit < 2000 and len(sentences[0]) < limit < len(sentences[0]) * 3
    add_pdf_report(client, 1, pdf_dir, report_text=text, cited_numbers=cited, summary="各區塊營收如引用。",
                   key_points="[]", readers="[]", extracted_text="A long page. " * 2000)
    body = detail(client, 1)
    shown = quoted(body)
    assert 1 <= len(shown) and sum(len(s) for s in shown) <= limit
    assert any(e["omitted"] for e in body["number_evidence"])


# ======================================================================
# FP-23, FP-24: GET /api/reports/{id}/pdf
# ======================================================================

def test_fp23_the_pdf_opens_in_the_browser(client, pdf_dir):
    data = add_pdf_report(client, 1, pdf_dir, title="OT Security Outlook 2027")
    r = get_pdf(client, 1)
    assert r.status_code == 200 and r.content == data
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["content-disposition"] == (
        "inline; filename=\"report-1.pdf\"; filename*=UTF-8''OT%20Security%20Outlook%202027.pdf")


def test_fp23_download_1_makes_it_an_attachment(client, pdf_dir):
    data = add_pdf_report(client, 7, pdf_dir, title="Report")
    r = get_pdf(client, 7, download="1")
    assert r.status_code == 200 and r.content == data
    assert r.headers["content-disposition"] == "attachment; filename=\"report-7.pdf\"; filename*=UTF-8''Report.pdf"
    assert r.headers["content-type"] == "application/pdf" and r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("value", ["0", "2", "true", "True", "yes", "", " 1", "1 ", "01", "1.0", "-1", "inline",
                                   "attachment", "1;", "1%0d%0aX-Injected: 1"])
def test_fp23_any_other_download_value_is_refused(client, pdf_dir, value):
    add_pdf_report(client, 1, pdf_dir)
    r = client.get(f"/api/reports/1/pdf?download={value}")
    assert r.status_code == 422, r.text
    assert not r.content.startswith(b"%PDF") and "x-injected" not in r.headers


def test_fp23_an_unknown_query_parameter_does_not_change_the_answer(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir, title="Report")
    r = client.get("/api/reports/1/pdf?path=../../etc/passwd&file=x.pdf&sha=" + "0" * 64)
    assert r.status_code == 200 and r.headers["content-disposition"].startswith('inline; filename="report-1.pdf"')


def decoded_name(r) -> tuple[str, str, str]:
    """(inline|attachment, the report id in filename=, the title in filename*=) of a PDF answer."""
    header = r.headers["content-disposition"]
    assert header.isascii() and "\r" not in header and "\n" not in header
    m = DISPOSITION.match(header)
    assert m, header
    return m.group(1), m.group(2), unquote(m.group(3), encoding="utf-8", errors="strict")


def test_fp23_a_chinese_title_is_percent_encoded_in_the_file_name(client, pdf_dir):
    add_pdf_report(client, 3, pdf_dir, title="2026 工業網路資安白皮書（完整版）")
    assert decoded_name(get_pdf(client, 3)) == ("inline", "3", "2026 工業網路資安白皮書（完整版）")
    assert decoded_name(get_pdf(client, 3, download="1")) == ("attachment", "3", "2026 工業網路資安白皮書（完整版）")


@pytest.mark.parametrize("title, expected", [
    ('Q4/Report\\2026"final"', "Q4Report2026final"),
    ("Line one\r\nX-Injected: yes", "Line oneX-Injected: yes"),
    ("tab\there\x0bvertical\x7fdel\x1funit", "tabhereverticaldelunit"),
    ("../../etc/passwd", "....etcpasswd"),
    ("..\\..\\windows\\win.ini", "....windowswin.ini"),
    ('"; filename="evil.exe', "; filename=evil.exe"),
    ("100% sure; really?", "100% sure; really?"),
    ("UTF-8''x.exe", "UTF-8''x.exe"),
])
def test_fp23_separators_control_characters_and_quotes_are_removed_from_the_title(client, pdf_dir, title, expected):
    add_pdf_report(client, 1, pdf_dir, title=title)
    r = get_pdf(client, 1)
    assert r.status_code == 200
    assert decoded_name(r) == ("inline", "1", expected)
    assert "x-injected" not in r.headers
    assert r.headers["content-disposition"].count('"') == 2        # only the two around report-1.pdf
    assert r.headers["content-disposition"].count("filename=") == 1


@pytest.mark.parametrize("title", [None, "", '"', "/", "\\", "\r\n", '"/\\"', "\t"])
def test_fp23_an_empty_title_becomes_report_and_its_number(client, pdf_dir, title):
    add_pdf_report(client, 5, pdf_dir, title=title)
    r = get_pdf(client, 5)
    assert r.headers["content-disposition"] == "inline; filename=\"report-5.pdf\"; filename*=UTF-8''report-5.pdf"


def test_fp24_without_a_login_the_pdf_is_refused(make_client, pdf_dir):
    anonymous = make_client(log_in=False)
    data = add_pdf_report(anonymous, 1, pdf_dir)
    for url in ("/api/reports/1/pdf", "/api/reports/1/pdf?download=1", "/api/reports/999/pdf",
                "/api/reports/1/pdf?download=nonsense", f"/api/reports/{2 ** 63}/pdf"):
        r = anonymous.get(url)
        assert r.status_code == 401, url
        assert r.json() == {"detail": "請先登入", "code": "auth.not_logged_in"}
        assert data not in r.content and b"%PDF" not in r.content
    assert make_client().get("/api/reports/1/pdf").status_code == 200       # the same file, once logged in


def test_fp24_a_login_that_was_ended_no_longer_gets_the_pdf(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir)
    assert get_pdf(client, 1).status_code == 200
    assert client.post("/api/auth/logout", json={}).status_code == 204
    assert get_pdf(client, 1).status_code == 401


def test_fp24_a_report_that_does_not_exist_is_not_found(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir)
    r = get_pdf(client, 999)
    assert r.status_code == 404 and r.json()["code"] == "report.not_found"
    for rid in (2 ** 63 - 1, 0, -1, -(2 ** 70), 2):                # in range, but there is no such report
        r = get_pdf(client, rid)
        assert r.status_code == 404 and r.json()["code"] == "report.not_found", rid


def test_fp24_a_report_without_a_pdf_is_not_found_either(client, pdf_dir):
    add_report(client, 1, content_type="full_report")
    add_report(client, 2, content_type="full_report", report_access="failed", report_error="HTTP 404")
    for rid in (1, 2):
        r = get_pdf(client, rid)
        assert r.status_code == 404 and r.json()["code"] == "report.pdf_not_found"
        assert isinstance(r.json()["detail"], str) and r.json()["detail"].strip()
        assert str(pdf_dir) not in r.text and "pdfs" not in r.text


@pytest.mark.parametrize("rid", ["abc", "1.5", str(2 ** 63), "9" * 40, "1e3", "0x10"])
def test_fp24_a_bad_report_number_is_refused_before_anything_is_looked_up(client, pdf_dir, rid):
    add_pdf_report(client, 1, pdf_dir)
    r = client.get(f"/api/reports/{rid}/pdf")
    assert r.status_code == 422, r.text
    assert not r.content.startswith(b"%PDF")


def test_fp16_two_reports_with_the_same_file_both_open_it(client, pdf_dir):
    data = fake_pdf("shared")
    add_pdf_report(client, 1, pdf_dir, data)
    add_pdf_report(client, 2, pdf_dir, data)
    assert [p.name for p in pdf_dir.iterdir()] == [f"{sha_of(data)}.pdf"]
    first, second = get_pdf(client, 1), get_pdf(client, 2)
    assert first.status_code == second.status_code == 200 and first.content == second.content == data
    assert 'filename="report-1.pdf"' in first.headers["content-disposition"]
    assert 'filename="report-2.pdf"' in second.headers["content-disposition"]


def test_fp29_a_tampered_name_never_reaches_a_file_outside_the_folder(client, pdf_dir, tmp_path):
    add_pdf_report(client, 1, pdf_dir)
    secret = b"%PDF-1.4 SECRET-OUTSIDE-THE-FOLDER"
    outside = (pdf_dir / ".." / ".." / "x.pdf").resolve()
    outside.write_bytes(secret)
    (pdf_dir / "x.pdf").write_bytes(secret)
    assert tmp_path in outside.parents
    for stored in ("../../x", "..\\..\\x", "x", "../x", str(outside)[:-4], str(outside), "x.pdf/../x"):
        set_report(client, 1, pdf_sha256=stored)
        r = get_pdf(client, 1)
        assert r.status_code == 404 and r.json()["code"] == "report.pdf_not_found", stored
        assert b"SECRET" not in r.content


@pytest.mark.parametrize("make_name", [
    lambda sha: sha[:63], lambda sha: sha + "0", lambda sha: sha.upper(), lambda sha: sha[:63] + "g",
    lambda sha: sha + ".pdf", lambda sha: " " + sha[:63], lambda sha: sha[:63] + "\n", lambda sha: sha + "\n",
], ids=["63", "65", "upper", "not-hex", "with-suffix", "space", "newline-63", "newline-65"])
def test_fp29_a_name_of_the_wrong_shape_is_no_pdf_even_when_such_a_file_exists(client, pdf_dir, make_name):
    data = add_pdf_report(client, 1, pdf_dir)
    name = make_name(sha_of(data))
    try:
        (pdf_dir / f"{name}.pdf").write_bytes(data)                # a file with exactly that name is there
    except OSError:
        pass                                                       # the file system refuses the name: fine
    set_report(client, 1, pdf_sha256=name)
    r = get_pdf(client, 1)
    assert r.status_code == 404 and r.json()["code"] == "report.pdf_not_found"
    assert not r.content.startswith(b"%PDF")


def test_fp29_a_file_missing_from_the_folder_is_not_found_and_is_recorded_as_an_error(client, pdf_dir):
    data = add_pdf_report(client, 4, pdf_dir)
    (pdf_dir / f"{sha_of(data)}.pdf").unlink()
    before = len(error_rows(client))
    r = get_pdf(client, 4)
    assert r.status_code == 404 and r.json()["code"] == "report.pdf_not_found"
    new = error_rows(client)[:len(error_rows(client)) - before]
    assert len(new) == 1 and "report_id=4" in new[0].reason and new[0].error
    assert str(pdf_dir) not in r.text                              # the answer does not say where files are kept


def test_fp29_a_missing_folder_is_handled_the_same_way(client, pdf_dir, tmp_path, monkeypatch):
    add_pdf_report(client, 1, pdf_dir)
    monkeypatch.setenv("MIR_PDF_DIR", str(tmp_path / "never-created"))
    r = get_pdf(client, 1)
    assert r.status_code == 404 and r.json()["code"] == "report.pdf_not_found"
    assert not (tmp_path / "never-created").exists()               # reading never creates the folder


def test_fp29_the_route_reads_the_folder_named_by_the_environment_at_request_time(client, pdf_dir, tmp_path, monkeypatch):
    data = add_pdf_report(client, 1, pdf_dir)
    moved = tmp_path / "moved"
    put_on_disk(moved, data)
    (pdf_dir / f"{sha_of(data)}.pdf").unlink()
    monkeypatch.setenv("MIR_PDF_DIR", str(moved))
    assert get_pdf(client, 1).content == data


def test_fp24_a_folder_in_place_of_the_file_is_not_served(client, pdf_dir):
    data = add_pdf_report(client, 1, pdf_dir)
    target = pdf_dir / f"{sha_of(data)}.pdf"
    target.unlink()
    target.mkdir()
    r = get_pdf(client, 1)
    assert r.status_code == 404 and r.json()["code"] == "report.pdf_not_found"


@pytest.mark.parametrize("url", ["/api/reports/1/pdf/", "/api/reports/1/pdf/?download=1", "/api/reports/1/pdf//",
                                 "/api/reports/1/pdf/x", "/api/reports/1/pdf.pdf", "/api/reports/1/PDF"])
def test_fp24_only_the_exact_address_answers(client, pdf_dir, url):
    add_pdf_report(client, 1, pdf_dir)
    r = client.get(url, follow_redirects=False)
    assert r.status_code == 404, f"{url} -> {r.status_code}"
    assert not r.content.startswith(b"%PDF")


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_fp24_the_pdf_route_only_reads(client, pdf_dir, method):
    data = add_pdf_report(client, 1, pdf_dir)
    r = client.request(method, "/api/reports/1/pdf", headers=CSRF, json={})
    assert r.status_code == 405, r.text
    assert (pdf_dir / f"{sha_of(data)}.pdf").read_bytes() == data


def test_fp24_the_route_is_registered_as_a_read_route_that_needs_a_login(client):
    routes = [r for r in client.app.routes if isinstance(r, APIRoute) and r.path == PDF_ROUTE]
    assert len(routes) == 1
    assert routes[0].methods <= {"GET", "HEAD"} and "GET" in routes[0].methods
    writes = {(m, r.path) for r in client.app.routes if isinstance(r, APIRoute) for m in r.methods
              if m not in ("GET", "HEAD")}
    assert not [path for _method, path in writes if path.endswith("/pdf")]


def test_fp24_opening_a_pdf_changes_no_report(client, pdf_dir, mir_db):
    import sqlite3

    add_pdf_report(client, 1, pdf_dir)

    def snapshot():
        con = sqlite3.connect(mir_db)
        try:
            return (con.execute("SELECT * FROM reports").fetchall(),
                    con.execute("SELECT * FROM report_curation").fetchall())
        finally:
            con.close()
    before = snapshot()
    assert get_pdf(client, 1).status_code == 200 and get_pdf(client, 1, download="1").status_code == 200
    assert snapshot() == before
