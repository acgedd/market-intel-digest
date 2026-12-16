"""Full report, part B: finding download links and forms on a page (contract section 3; the contract itself is at
the top of tests/test_full_report_b.py).

find_report_links and detect_form are pure functions: bytes in, plain data out, no network. The last part checks
what the extract step stores for the full-report step.
"""

from __future__ import annotations

import json

import pytest

from tests.full_report_b_support import (LANDING, PAGE, PDF_URL, Web, add_report, article, fetcher, frs,  # noqa: F401
                                         get, make_engine, page, pdf, pdf_bytes, redirect, status)

BASE = "https://vendor.example/news/ot-white-paper"


def links_of(html: str | bytes, settings, base: str = BASE) -> list[dict]:
    from mir.extract import find_report_links

    body = html if isinstance(html, bytes) else html.encode("utf-8")
    return find_report_links(body, base, settings)


def form_of(html: str | bytes, settings):
    from mir.extract import detect_form

    return detect_form(html if isinstance(html, bytes) else html.encode("utf-8"), settings)


def urls(found: list[dict]) -> list[str]:
    return [x["url"] for x in found]


def shape_ok(found: list[dict]) -> bool:
    return all(set(x) == {"url", "text", "kind"} and x["kind"] in ("pdf", "page") and isinstance(x["text"], str)
               and len(x["text"]) <= 120 and x["url"].startswith(("http://", "https://")) and "#" not in x["url"]
               for x in found)


# ======================================================================
# find_report_links
# ======================================================================

def test_fp01_a_pdf_link_in_the_article_is_a_candidate(frs):
    found = links_of('<p>Read it: <a href="https://vendor.example/files/ot-white-paper.pdf">the full study</a></p>', frs)
    assert found == [{"url": PDF_URL, "text": "the full study", "kind": "pdf"}]


@pytest.mark.parametrize("href, expected", [
    ("/files/r.pdf", "https://vendor.example/files/r.pdf"),
    ("r.pdf", "https://vendor.example/news/r.pdf"),
    ("../files/r.pdf", "https://vendor.example/files/r.pdf"),
    ("//cdn.vendor.example/r.pdf", "https://cdn.vendor.example/r.pdf"),
    ("http://other.example/a/r.pdf", "http://other.example/a/r.pdf"),
    ("/files/R.PDF", "https://vendor.example/files/R.PDF"),
    ("/files/r.Pdf?utm_source=news&v=2", "https://vendor.example/files/r.Pdf?utm_source=news&v=2"),
    ("/files/r.pdf#page=3", "https://vendor.example/files/r.pdf"),
    ("/files/r.pdf?dl=1#top", "https://vendor.example/files/r.pdf?dl=1"),
    ("/files/annual%20report.pdf", "https://vendor.example/files/annual%20report.pdf"),
])
def test_fp01_pdf_links_are_made_absolute_and_lose_only_the_fragment(frs, href, expected):
    found = links_of(f'<a href="{href}">the paper</a>', frs)
    assert found == [{"url": expected, "text": "the paper", "kind": "pdf"}]


@pytest.mark.parametrize("href", [
    "/download?file=report.pdf",          # .pdf only in the query string
    "/files/report.pdf.html",
    "/files/report-pdf",
    "/pdf/overview",
    "/files/reportpdf",
])
def test_a_link_whose_path_does_not_end_in_pdf_is_not_a_pdf_link(frs, href):
    assert links_of(f'<a href="{href}">the paper</a>', frs) == []
    found = links_of(f'<a href="{href}">Download the paper</a>', frs)
    assert [x["kind"] for x in found] == ["page"]


@pytest.mark.parametrize("anchor", [
    '<a href="/resources/wp">Download the white paper</a>',
    '<a href="/resources/wp">DOWNLOAD NOW</a>',
    '<a href="/resources/wp">Get Your Copy</a>',
    '<a href="/resources/wp">Read the whitepaper</a>',
    '<a href="/resources/wp">Our new e-book</a>',
    '<a href="/resources/wp">Free eBook</a>',
    '<a href="/resources/wp">下載完整報告</a>',
    '<a href="/resources/wp">2026 OT 資安白皮書</a>',
    '<a href="/resources/wp" title="Download the report">Learn more</a>',
    '<a href="/resources/wp" aria-label="Get your copy of the report"><img src="/cover.png" alt=""></a>',
    '<a href="/resources/wp"><span>Download</span> <b>the report</b></a>',
    '<a class="btn"\n   href="/resources/wp">\n      Download\n      the   white paper\n   </a>',
])
def test_fp03_a_link_with_a_download_word_is_a_page_candidate(frs, anchor):
    found = links_of(f"<div>{anchor}</div>", frs)
    assert urls(found) == ["https://vendor.example/resources/wp"] and found[0]["kind"] == "page"
    assert shape_ok(found)


def test_fp03_link_text_is_one_line_and_at_most_120_characters(frs):
    found = links_of('<a href="/resources/wp">\n  Download\n\t the   white paper\n</a>'
                     '<a href="/resources/long">Download ' + "very long words " * 30 + "</a>", frs)
    assert found[0]["text"] == "Download the white paper"
    assert found[1]["text"].startswith("Download very long words") and len(found[1]["text"]) <= 120


@pytest.mark.parametrize("anchor", [
    '<a href="/about">About us</a>',
    '<a href="/products/switch">Industrial switches</a>',
    '<a href="/news/2">Next article</a>',
    '<a href="/contact">Contact sales</a>',
    '<a>Download the white paper</a>',                       # no href: nothing to follow
    '<a href="">Download the white paper</a>',
    '<a name="download">Download</a>',
])
def test_fp14_ordinary_links_are_not_candidates(frs, anchor):
    assert links_of(f"<nav>{anchor}</nav>", frs) == []


@pytest.mark.parametrize("href", [
    "javascript:void(0)", "javascript:download('r.pdf')", "JavaScript:alert(1)//r.pdf", "mailto:sales@vendor.example",
    "mailto:sales@vendor.example?subject=report.pdf", "data:application/pdf;base64,JVBERi0xLjQK",
    "data:text/html,<a href=x.pdf>", "ftp://vendor.example/files/r.pdf", "file:///etc/passwd.pdf",
    "tel:+886212345678", "blob:https://vendor.example/1234.pdf", "vbscript:msgbox(1)", " javascript:void(0)",
])
def test_fp13_only_http_and_https_links_are_kept(frs, href):
    assert links_of(f'<a href="{href}">Download the white paper</a>', frs) == []


@pytest.mark.parametrize("href", [
    BASE, BASE + "#download", "#download", "#", "", "/news/ot-white-paper", "ot-white-paper#form",
    "https://vendor.example/news/ot-white-paper#top",
])
def test_fp04_a_link_back_to_the_page_itself_is_dropped(frs, href):
    assert links_of(f'<a href="{href}">Download the white paper</a>', frs) == []


def test_fp04_duplicates_are_dropped_and_the_first_one_wins(frs):
    html = ('<a href="/files/r.pdf">first</a><a href="/files/r.pdf#page=2">second</a>'
            '<a href="https://vendor.example/files/r.pdf">third</a>'
            '<a href="/wp">Download</a><a href="/wp#a">Download again</a>')
    found = links_of(html, frs)
    assert found == [{"url": "https://vendor.example/files/r.pdf", "text": "first", "kind": "pdf"},
                     {"url": "https://vendor.example/wp", "text": "Download", "kind": "page"}]


def test_fp04_pdf_links_come_first_then_pages_each_in_document_order(frs):
    html = ('<a href="/landing-1">Download the report</a><a href="/files/b.pdf">B</a>'
            '<a href="/landing-2">Get your copy</a><a href="/files/a.pdf">A</a>')
    found = links_of(html, frs)
    assert [(x["kind"], x["url"].rsplit("/", 1)[-1]) for x in found] == [
        ("pdf", "b.pdf"), ("pdf", "a.pdf"), ("page", "landing-1"), ("page", "landing-2")]


def test_fp04_at_most_five_candidates(frs):
    many_pdf = "".join(f'<a href="/files/r{i}.pdf">r{i}</a>' for i in range(9))
    assert urls(links_of(many_pdf, frs)) == [f"https://vendor.example/files/r{i}.pdf" for i in range(5)]
    mixed = ("".join(f'<a href="/p{i}">Download {i}</a>' for i in range(4))
             + "".join(f'<a href="/files/r{i}.pdf">r{i}</a>' for i in range(4)))
    found = links_of(mixed, frs)
    assert [x["kind"] for x in found] == ["pdf", "pdf", "pdf", "pdf", "page"]
    assert found[-1]["url"] == "https://vendor.example/p0"
    many_pages = "".join(f'<a href="/p{i}">Download {i}</a>' for i in range(8))
    assert len(links_of(many_pages, frs)) == 5


def test_a_pdf_link_with_a_download_word_is_listed_once_as_pdf(frs):
    found = links_of('<a href="/files/r.pdf">Download the white paper</a>', frs)
    assert found == [{"url": "https://vendor.example/files/r.pdf", "text": "Download the white paper", "kind": "pdf"}]


def test_the_words_come_from_the_settings(tmp_path):
    from tests.full_report_b_support import fr_settings

    only_leaflet = fr_settings(tmp_path, link_words=("leaflet",))
    html = '<a href="/a">Download</a><a href="/b">Product leaflet</a>'
    assert urls(links_of(html, only_leaflet)) == ["https://vendor.example/b"]


@pytest.mark.parametrize("body", [
    b"", b"   ", b"not html at all", b"<", b"<a", b"<a href=", b'<a href="/x.pdf', b"<a href='/x.pdf'>unclosed <div",
    b"<html><body><a href='/files/r.pdf'>ok</a><table><tr><td></div></span></p>",
    b"\xff\xfe\x00\x00<a href='/files/r.pdf'>bytes that are not UTF-8 \xe4\xb8</a>",
    b"<!-- <a href='/files/hidden.pdf'>in a comment</a> -->",
    b"<a href='http://[::1'>Download</a>",                      # a URL that cannot be parsed
    b"<a href='https://exa mple.com/r.pdf'>Download</a>",
    b"<a href='/files/r.pdf'>" + b"<b>" * 3000 + b"deep" + b"</b>" * 3000 + b"</a>",
    b"\x00\x01\x02%PDF-1.4 binary \x00 junk",
    "<a href='/files/報告.pdf'>下載</a>".encode("big5"),
])
def test_broken_html_never_raises(frs, body):
    found = links_of(body, frs)
    assert isinstance(found, list) and len(found) <= 5 and shape_ok(found)
    form_of(body, frs)                                          # returns a dict or None, never raises


def test_a_link_inside_broken_markup_is_still_found(frs):
    found = links_of(b"<html><body><p>text<a href='/files/r.pdf'>ok</a><table><tr><td></div></span>", frs)
    assert urls(found) == ["https://vendor.example/files/r.pdf"]


def test_a_base_url_with_a_query_and_fragment_still_resolves(frs):
    found = links_of('<a href="files/r.pdf">r</a><a href="?download=1">Download</a>', frs,
                     base="https://vendor.example/news/item?id=7#top")
    assert found[0] == {"url": "https://vendor.example/news/files/r.pdf", "text": "r", "kind": "pdf"}
    assert [x["url"] for x in found[1:]] == ["https://vendor.example/news/item?download=1"]


# ======================================================================
# detect_form
# ======================================================================

MARKETO_PAGE = """<html><body><h1>2026 OT security white paper</h1>
<p>Fill in the form to receive the report.</p>
<button class="cta">Get Your Copy Now</button>
<form id="mktoForm_1234"></form>
<script src="//app-ab12.marketo.com/js/forms2/js/forms2.min.js"></script>
<script>MktoForms2.loadForm("//app-ab12.marketo.com", "123-ABC-456", 1234);</script>
</body></html>"""

HTML_FORM_PAGE = """<html><body><h1>Download the report</h1>
<form action="/thanks" method="post">
  <label for="fn">First name</label><input id="fn" type="text" name="first_name">
  <input type="text" name="company">
  <input type="email" name="email">
  <input type="hidden" name="csrf_token" value="abc">
  <input type="submit" value="Send">
</form></body></html>"""


def test_fp05_button_and_form_service_are_reported(frs):
    found = form_of(MARKETO_PAGE, frs)
    assert set(found) == {"signals", "fields", "cta"}
    assert "Marketo" in found["signals"] and found["cta"] == ["Get Your Copy Now"]
    assert found["fields"] == []                               # the fields are loaded by script: none in the HTML
    assert "form" not in found["signals"]                      # the empty <form> has no email input


@pytest.mark.parametrize("snippet, name", [
    ('<script src="https://js.hsforms.net/forms/v2.js"></script>', "HubSpot"),
    ("<script>hbspt.forms.create({portalId: '1', formId: 'x'});</script>", "HubSpot"),
    ('<form id="MKTOFORM_77"></form>', "Marketo"),
    ('<script src="//munchkin.marketo.net/munchkin.js"></script>', "Marketo"),
    ('<iframe src="https://go.pardot.com/l/123/2026-01-01/abc"></iframe>', "Pardot"),
    ('<form name="elqForm" action="https://s123.t.eloqua.com/e/f2"></form>', "Eloqua"),
    ('<div data-form="ELQFORM-9"></div>', "Eloqua"),
])
def test_fp05_each_form_service_is_recognised_in_any_letter_case(frs, snippet, name):
    found = form_of(f"<html><body><p>Report page</p>{snippet}</body></html>", frs)
    assert found is not None and name in found["signals"]
    assert found["cta"] == []                                  # a service alone has no call to action


def test_fp05_two_services_on_one_page_are_both_named(frs):
    found = form_of('<script src="https://js.hsforms.net/forms/v2.js"></script><form id="mktoForm_1"></form>', frs)
    assert {"Marketo", "HubSpot"} <= set(found["signals"])


def test_fp05_a_plain_form_with_an_email_field_lists_its_visible_fields(frs):
    found = form_of(HTML_FORM_PAGE, frs)
    assert "form" in found["signals"]
    assert "email" in found["fields"] and "company" in found["fields"]
    assert any(f in ("first_name", "First name") for f in found["fields"])
    assert "csrf_token" not in found["fields"]                  # hidden inputs are not something a person fills in
    assert all(isinstance(f, str) and f for f in found["fields"])


@pytest.mark.parametrize("field", [
    '<input type="email">',
    '<input type="EMAIL" name="e">',
    '<input type="text" name="work_email">',
    '<input type="text" id="EmailAddress">',
    '<input name="Email">',
])
def test_fp05_an_email_input_is_found_by_type_name_or_id(frs, field):
    found = form_of(f'<form action="/get">{field}<input type="text" name="company"></form>', frs)
    assert found is not None and "form" in found["signals"]


@pytest.mark.parametrize("html", [
    '<form role="search" action="/search"><input type="search" name="q"><button>Search</button></form>',
    '<form action="/search" class="search-form"><input type="text" name="q"></form>',
    '<form action="/search"><input type="search" name="s" placeholder="Search"></form>',
    '<form action="/login"><input type="text" name="user"><input type="password" name="pw"></form>',
    '<form action="/vote"><input type="radio" name="a"></form>',
    "<p>Contact us at sales@vendor.example for the email version.</p>",
    article(),
    "",
])
def test_fp14_a_page_without_a_data_form_or_button_has_nothing(frs, html):
    assert form_of(html, frs) is None


def test_fp05_a_newsletter_form_is_seen_but_has_no_call_to_action(frs):
    """A sign-up box is a form with an email field, but nothing on the page offers the report."""
    html = article('<form action="/subscribe"><input type="email" name="email"><button>Subscribe</button></form>')
    found = form_of(html, frs)
    assert found is not None and found["signals"] == ["form"] and found["cta"] == []
    assert "email" in found["fields"]


@pytest.mark.parametrize("element, text", [
    ("<button>Get Your Copy Now</button>", "Get Your Copy Now"),
    ('<button type="button" class="btn">\n  Download\n  the report\n</button>', "Download the report"),
    ('<a href="#">Download the white paper</a>', "Download the white paper"),
    ('<a href="javascript:void(0)">Get your copy</a>', "Get your copy"),
    ('<a href="JAVASCRIPT:openForm()">下載白皮書</a>', "下載白皮書"),
    ("<a>Download now</a>", "Download now"),
    ('<a class="btn" onclick="openForm()">Request the e-book</a>', "Request the e-book"),
])
def test_fp05_buttons_and_links_without_a_target_are_calls_to_action(frs, element, text):
    found = form_of(f"<div>{element}</div>", frs)
    assert found is not None and found["cta"] == [text] and found["signals"] == [] and found["fields"] == []


@pytest.mark.parametrize("element", [
    '<a href="/resources/wp">Download the white paper</a>',     # a real link: a candidate, not a call to action
    '<a href="https://vendor.example/files/r.pdf">Download</a>',
    "<button>Subscribe</button>", "<button>Search</button>", "<button>Accept cookies</button>",
    '<a href="#">Back to top</a>', '<a href="javascript:void(0)">Menu</a>',
    "<p>Download the white paper today.</p>",                    # plain text is not a button
])
def test_fp05_other_buttons_and_real_links_are_not_calls_to_action(frs, element):
    assert form_of(f"<div>{element}</div>", frs) is None


def test_fp05_at_most_five_calls_to_action_and_twenty_fields(frs):
    buttons = "".join(f"<button>Download part {i}</button>" for i in range(9))
    inputs = "".join(f'<input type="text" name="field_{i}">' for i in range(30))
    found = form_of(f'{buttons}<form action="/get"><input type="email" name="email">{inputs}</form>', frs)
    assert found["cta"] == [f"Download part {i}" for i in range(5)]
    assert len(found["fields"]) == 20


def test_fp05_the_result_is_plain_json_data(frs):
    found = form_of(MARKETO_PAGE + HTML_FORM_PAGE, frs)
    assert json.loads(json.dumps(found, ensure_ascii=False)) == found
    assert all(isinstance(found[key], list) and all(isinstance(x, str) for x in found[key]) for key in found)


def test_fp05_looking_at_a_page_sends_nothing(frs):
    """Both functions only read the bytes they are given: they have no fetcher and no client to send with."""
    import inspect

    from mir import extract

    assert list(inspect.signature(extract.find_report_links).parameters) == ["body", "base_url", "settings", "title"]
    assert list(inspect.signature(extract.detect_form).parameters) == ["body", "settings", "title"]


# ======================================================================
# what the extract step stores
# ======================================================================

def extract_once(engine, web: Web, **kw):
    from datetime import date

    from mir.extract import run_extract

    return run_extract(engine=engine, fetcher=fetcher(web), today=date(2026, 12, 15), run_id="ex1", **kw)


def new_report(engine, url: str = PAGE) -> int:
    """A report straight from the search step: nothing extracted, nothing judged."""
    return add_report(engine, url, links=None, extract_status=None, extracted_text=None, final_url=None,
                      relevance=None, content_type=None)


def test_fp01_the_extract_step_stores_the_links_of_the_page(tmp_path):
    engine = make_engine(tmp_path)
    rid = new_report(engine)
    html = article('<p><a href="/files/ot-white-paper.pdf">Read the study</a> or '
                   '<a href="/resources/ot-white-paper">Download the white paper</a></p>')
    summary = extract_once(engine, Web({PAGE: page(html)}))
    r = get(engine, rid)
    assert summary.counts["ok"] == 1 and r.extract_status == "ok" and "Industrial Ethernet" in r.extracted_text
    assert json.loads(r.report_links) == [
        {"url": PDF_URL, "text": "Read the study", "kind": "pdf"},
        {"url": LANDING, "text": "Download the white paper", "kind": "page"}]
    assert r.form_fields is None
    assert r.report_access is None and r.pdf_sha256 is None       # the extract step downloads no report


def test_fp14_a_page_without_links_is_stored_as_an_empty_list(tmp_path):
    engine = make_engine(tmp_path)
    rid = new_report(engine)
    extract_once(engine, Web({PAGE: page(article('<a href="/about">About us</a>'))}))
    r = get(engine, rid)
    assert r.extract_status == "ok" and r.report_links == "[]" and r.form_fields is None


def test_fp05_the_extract_step_stores_the_form_of_the_page(tmp_path):
    engine = make_engine(tmp_path)
    rid = new_report(engine)
    html = article('<button>Get Your Copy Now</button><form id="mktoForm_1234"></form>'
                   '<script src="//app-ab12.marketo.com/js/forms2/js/forms2.min.js"></script>')
    web = Web({PAGE: page(html)})
    extract_once(engine, web)
    r = get(engine, rid)
    stored = json.loads(r.form_fields)
    assert set(stored) == {"signals", "fields", "cta"}
    assert "Marketo" in stored["signals"] and stored["cta"] == ["Get Your Copy Now"]
    assert r.report_links == "[]"
    assert web.methods() == {"GET"}


def test_fp02_a_report_whose_own_url_is_a_pdf_lists_itself(tmp_path):
    engine = make_engine(tmp_path)
    old_url = "https://vendor.example/go/wp"
    rid = new_report(engine, old_url)
    web = Web({old_url: redirect(PDF_URL, 301), PDF_URL: pdf(pdf_bytes("own"))})
    extract_once(engine, web)
    r = get(engine, rid)
    assert r.extract_status == "ok" and r.final_url == PDF_URL
    assert json.loads(r.report_links) == [{"url": PDF_URL, "text": "", "kind": "pdf"}]
    assert r.form_fields is None


def test_fp02_the_extract_step_still_keeps_no_pdf_file(tmp_path, monkeypatch):
    """Saving the file is the full-report step's job (only for a relevant Full Report)."""
    folder = tmp_path / "pdfs"
    monkeypatch.setenv("MIR_PDF_DIR", str(folder))
    engine = make_engine(tmp_path)
    rid = new_report(engine, PDF_URL)
    extract_once(engine, Web({PDF_URL: pdf(pdf_bytes("own"))}))
    r = get(engine, rid)
    assert json.loads(r.report_links) == [{"url": PDF_URL, "text": "", "kind": "pdf"}]
    assert r.pdf_sha256 is None and r.report_text is None and not folder.exists()


def test_fp06_a_restricted_site_is_still_not_contacted_by_the_extract_step(tmp_path):
    engine = make_engine(tmp_path)
    rid = new_report(engine, "https://cn.gii.tw/report/123")
    web = Web({})
    extract_once(engine, web)
    r = get(engine, rid)
    assert r.extract_status == "restricted" and web.requests == []
    assert r.report_links is None and r.form_fields is None


def test_a_failed_page_stores_no_links(tmp_path):
    engine = make_engine(tmp_path)
    rid = new_report(engine)
    extract_once(engine, Web({PAGE: status(404)}))
    r = get(engine, rid)
    assert r.extract_status == "failed" and "404" in r.extract_error
    assert r.report_links is None and r.form_fields is None


def test_the_extract_activity_rows_are_as_before(tmp_path):
    from mir import db

    engine = make_engine(tmp_path)
    new_report(engine)
    extract_once(engine, Web({PAGE: page(article('<a href="/files/ot-white-paper.pdf">PDF</a>'))}))
    log = db.recent_activity(run_id="ex1", engine=engine)
    assert [row.step for row in reversed(log)] == ["extract", "extract_run"]
    assert all(row.status == "ok" for row in log) and "ok=1" in log[0].reason
