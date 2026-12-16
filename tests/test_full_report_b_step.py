"""Full report, part B: the full-report step, mir.fullreport.run_fullreport (contract section 4; the contract itself
is at the top of tests/test_full_report_b.py).

A real PoliteFetcher runs on a fake web that records every request, so the request log proves what was and was not
contacted. PDFs are a few hundred bytes; each one that is parsed goes through the real child process.
"""

from __future__ import annotations

import inspect
import json
import os
from datetime import UTC, date, datetime

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mir import curation, db
from tests.full_report_b_support import (EVIDENCE_FAILED_PREFIX, EVIDENCE_NO_LINK, EVIDENCE_RESTRICTED_LIST, LANDING,
                                         PAGE, PDF_MARK, PDF_URL, RUN_ID, WEB_TEXT, WHY_INTERNAL, WHY_NO_TEXT,
                                         WHY_NOT_PDF, WHY_ROBOTS, WHY_TIMEOUT, WHY_TOO_LARGE, WHY_TOO_MANY_PAGES,
                                         WHY_UNREADABLE, Web, add_report, article, curate, curation_row, fetcher,
                                         form, fr_settings, frs, get, link, make_engine, page, pdf, pdf_bytes,  # noqa: F401
                                         pdf_dir, redirect, rows, run, sha256, status, stored_files)
from tests.upload_support import make_pdf

SITE = "https://vendor.example"
EMAIL_FORM = ('<form action="/submit" method="post"><input type="text" name="company">'
              '<input type="email" name="email"><input type="submit" value="Send"></form>')


@pytest.fixture
def engine(tmp_path):
    return make_engine(tmp_path)


def nothing_saved(r: db.Report, folder) -> bool:
    return (r.pdf_sha256 is None and r.pdf_url is None and r.pdf_bytes is None and r.pdf_pages is None
            and r.pdf_source is None and r.pdf_fetched_at is None and r.report_text is None
            and stored_files(folder) == [])


def pdf_links(n: int, prefix: str = f"{SITE}/files/r") -> list[dict]:
    return [link(f"{prefix}{i}.pdf") for i in range(n)]


# ======================================================================
# FP-01 ... FP-03: find and keep the PDF
# ======================================================================

def test_fp01_a_pdf_link_is_downloaded_saved_and_recorded(engine, frs, pdf_dir):
    data = pdf_bytes("fp01", pages=2)
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: pdf(data)})
    started = datetime.now(UTC).replace(tzinfo=None)
    s = run(engine, web, frs, today=date(2026, 12, 15), echo=lambda *_: None)
    r = get(engine, rid)
    assert r.report_access == "free" and r.access_evidence == f"下載成功：{PDF_URL}" and r.report_error is None
    assert (r.pdf_url, r.pdf_sha256, r.pdf_bytes, r.pdf_pages, r.pdf_source) == (
        PDF_URL, sha256(data), len(data), 2, "download")
    assert r.pdf_fetched_at is not None
    assert abs((r.pdf_fetched_at.replace(tzinfo=None) - started).total_seconds()) < 600      # UTC, now
    assert PDF_MARK in r.report_text and "variant fp01" in r.report_text
    assert (pdf_dir / f"{sha256(data)}.pdf").read_bytes() == data
    assert stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]
    assert s.run_id == RUN_ID and s.report_ids == [rid] and s.saved == 1
    assert s.counts["free"] == 1 and sum(s.counts.values()) == 1
    assert web.fetched() == [PDF_URL] and web.methods() == {"GET"}
    # nothing else about the report moved: the summary step runs later
    assert r.extracted_text == WEB_TEXT and r.status == "new" and r.summary is None and r.summary_basis is None
    assert r.report_text_used_chars is None and r.content_type == "full_report" and r.relevance_level == "高"


def test_fp01_from_the_page_the_extract_step_read_to_the_saved_pdf(engine, pdf_dir):
    """Both steps with the project's own config/fullreport.toml (settings=None)."""
    from mir.extract import run_extract

    data = pdf_bytes("fp01-chain")
    rid = add_report(engine, links=None, extract_status=None, extracted_text=None, final_url=None, relevance=None,
                     content_type=None)
    web = Web({PAGE: page(article('<p>The study is <a href="/files/ot-white-paper.pdf">here</a>.</p>')),
               PDF_URL: pdf(data)})
    run_extract(engine=engine, fetcher=fetcher(web), today=date(2026, 12, 15), run_id="ex1")
    assert get(engine, rid).pdf_sha256 is None
    with Session(engine) as session, session.begin():              # what the relevance step decides
        r = session.get(db.Report, rid)
        r.relevance_level, r.content_type = "中", "full_report"
    s = run(engine, web, None)
    r = get(engine, rid)
    assert s.counts["free"] == 1 and r.report_access == "free" and r.pdf_sha256 == sha256(data)
    assert web.fetched() == [PAGE, PDF_URL]                        # the page once (extract), the file once


def test_fp02_a_report_whose_url_is_a_pdf(engine, frs, pdf_dir):
    from mir.extract import run_extract

    data = pdf_bytes("fp02")
    rid = add_report(engine, PDF_URL, links=None, extract_status=None, extracted_text=None, final_url=None,
                     relevance=None, content_type=None)
    run_extract(engine=engine, fetcher=fetcher(Web({PDF_URL: pdf(data)})), today=date(2026, 12, 15), run_id="ex1")
    with Session(engine) as session, session.begin():
        r = session.get(db.Report, rid)
        r.relevance_level, r.content_type = "高", "full_report"
    web = Web({PDF_URL: pdf(data)})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "free" and r.pdf_url == PDF_URL and r.pdf_sha256 == sha256(data)
    assert stored_files(pdf_dir) == [f"{sha256(data)}.pdf"] and web.fetched() == [PDF_URL]


def test_fp02_a_stored_link_to_the_report_itself_is_downloaded(engine, frs, pdf_dir):
    data = pdf_bytes("fp02-own")
    rid = add_report(engine, PDF_URL, links=[link(PDF_URL, text="")])
    run(engine, Web({PDF_URL: pdf(data)}), frs)
    assert get(engine, rid).report_access == "free" and stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]


def test_fp03_one_click_to_the_report_page_finds_the_pdf(engine, frs, pdf_dir):
    data = pdf_bytes("fp03")
    rid = add_report(engine, links=[link(LANDING, "page")])
    web = Web({LANDING: page(article('<a class="btn" href="/files/ot-white-paper.pdf">PDF version</a>')),
               PDF_URL: pdf(data)})
    s = run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "free" and r.access_evidence == f"下載成功：{PDF_URL}"
    assert r.pdf_url == PDF_URL and r.pdf_sha256 == sha256(data) and s.saved == 1
    assert web.fetched() == [LANDING, PDF_URL] and web.methods() == {"GET"}


def test_fp03_a_download_link_that_answers_with_the_pdf_itself_is_saved(engine, frs, pdf_dir):
    data = pdf_bytes("fp03-direct")
    go = f"{SITE}/download?id=42"
    rid = add_report(engine, links=[link(go, "page")])
    run(engine, Web({go: pdf(data)}), frs)
    r = get(engine, rid)
    assert r.report_access == "free" and r.pdf_url == go and r.pdf_sha256 == sha256(data)


def test_fp03_the_saved_address_is_the_one_after_redirects(engine, frs, pdf_dir):
    data = pdf_bytes("fp03-moved")
    final = "https://cdn.vendor.example/assets/ot-white-paper-v2.pdf"
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: redirect(final), final: pdf(data)})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "free" and r.pdf_url == final and r.access_evidence == f"下載成功：{final}"
    assert web.fetched() == [PDF_URL, final]


def test_fp03_a_pdf_is_recognised_by_its_first_bytes_when_the_server_names_another_type(engine, frs, pdf_dir):
    data = pdf_bytes("fp03-octet")
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(data, "application/octet-stream")}), frs)
    assert get(engine, rid).report_access == "free" and stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]


def test_the_first_good_pdf_ends_the_search(engine, frs, pdf_dir):
    data = pdf_bytes("second")
    bad, good, never = (f"{SITE}/files/{name}.pdf" for name in ("gone", "good", "never"))
    rid = add_report(engine, links=[link(bad), link(good), link(never)])
    web = Web({good: pdf(data), never: pdf(pdf_bytes("never"))})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "free" and r.pdf_url == good and r.report_error is None
    assert web.fetched() == [bad, good]
    assert stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]


# ======================================================================
# FP-04: one level, three connections
# ======================================================================

def test_fp04_three_connections_then_stop(engine, frs, pdf_dir):
    links = pdf_links(5)
    rid = add_report(engine, links=links)
    web = Web({})                                                  # every file answers 404
    s = run(engine, web, frs)
    r = get(engine, rid)
    assert web.fetched() == [x["url"] for x in links[:3]]
    assert r.report_access == "failed" and "HTTP 404" in r.report_error and nothing_saved(r, pdf_dir)
    assert s.counts["failed"] == 1 and s.saved == 0


def test_fp04_redirect_hops_and_robots_requests_are_not_counted(engine, frs, pdf_dir):
    links = pdf_links(5)
    moved = [f"{SITE}/moved/r{i}.pdf" for i in range(5)]
    rid = add_report(engine, links=links)
    web = Web({x["url"]: redirect(to) for x, to in zip(links, moved)})
    run(engine, web, frs)
    assert web.fetched() == [links[0]["url"], moved[0], links[1]["url"], moved[1], links[2]["url"], moved[2]]
    assert [str(r.url) for r in web.requests].count(f"{SITE}/robots.txt") == 1
    assert get(engine, rid).report_access == "failed"


def test_fp04_robots_files_of_three_sites_do_not_use_up_the_connections(engine, frs, pdf_dir):
    links = [link(f"https://site{i}.example/r.pdf") for i in range(5)]
    add_report(engine, links=links)
    web = Web({})
    run(engine, web, frs)
    assert web.fetched() == [x["url"] for x in links[:3]]
    assert len(web.requests) == 6                                  # three robots.txt, three files


def test_fp04_the_limit_comes_from_the_settings(engine, tmp_path, pdf_dir):
    links = pdf_links(4)
    add_report(engine, links=links)
    web = Web({})
    run(engine, web, fr_settings(tmp_path, max_connections_per_report=1))
    assert web.fetched() == [links[0]["url"]]


def test_fp04_a_page_found_on_the_report_page_is_not_followed(engine, frs, pdf_dir):
    second = f"{SITE}/resources/second-step"
    hidden = f"{SITE}/files/behind-two-clicks.pdf"
    rid = add_report(engine, links=[link(LANDING, "page")])
    web = Web({LANDING: page(article(f'<a href="{second}">Download the white paper</a>')),
               second: page(article(f'<a href="{hidden}">PDF</a>')),
               hidden: pdf(pdf_bytes("hidden"))})
    run(engine, web, frs)
    r = get(engine, rid)
    assert web.fetched() == [LANDING]                              # one level only
    assert r.report_access in ("failed", "unknown") and nothing_saved(r, pdf_dir)


def test_fp04_pdf_links_of_the_landing_page_are_tried_after_the_stored_candidates(engine, frs, pdf_dir):
    stored = f"{SITE}/files/ot-old-link.pdf"                       # names the report as well as the others do
    data = pdf_bytes("landing")
    rid = add_report(engine, links=[link(LANDING, "page"), link(stored)])
    web = Web({LANDING: page(article('<a href="/files/ot-white-paper.pdf">PDF</a>')), PDF_URL: pdf(data)})
    run(engine, web, frs)
    assert web.fetched() == [LANDING, stored, PDF_URL]
    assert get(engine, rid).report_access == "free"


def test_fp04_the_limit_also_cuts_the_links_found_on_the_landing_page(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link(LANDING, "page")])
    body = "".join(f'<a href="/files/r{i}.pdf">part {i}</a>' for i in range(5))
    web = Web({LANDING: page(article(body))})
    run(engine, web, frs)
    assert web.fetched() == [LANDING, f"{SITE}/files/r0.pdf", f"{SITE}/files/r1.pdf"]
    assert get(engine, rid).report_access == "failed"


def test_fp04_reading_an_old_report_again_counts_as_one_connection(engine, frs, pdf_dir):
    rid = add_report(engine, links=None)
    body = "".join(f'<a href="/files/r{i}.pdf">part {i}</a>' for i in range(5))
    web = Web({PAGE: page(article(body))})
    run(engine, web, frs)
    assert web.fetched() == [PAGE, f"{SITE}/files/r0.pdf", f"{SITE}/files/r1.pdf"]
    assert get(engine, rid).report_access == "failed"


# ======================================================================
# FP-05: a form means "personal data required"; nothing is ever sent
# ======================================================================

def test_fp05_button_and_form_service_mean_personal_data_required(engine, frs, pdf_dir):
    rid = add_report(engine, links=(), form_fields=form(("Marketo",), (), ("Get Your Copy Now",)))
    web = Web({})
    s = run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "form_required" and r.report_error is None
    assert "Marketo" in r.access_evidence and "Get Your Copy Now" in r.access_evidence and PAGE in r.access_evidence
    assert web.requests == [] and nothing_saved(r, pdf_dir)
    assert s.counts["form_required"] == 1 and s.saved == 0


def test_fp05_a_form_on_the_report_page_counts_without_a_button(engine, frs, pdf_dir):
    """The landing page was reached through a download link, so its form is what stands before the report."""
    rid = add_report(engine, links=[link(LANDING, "page")])
    web = Web({LANDING: page(article(EMAIL_FORM))})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "form_required" and LANDING in r.access_evidence and r.report_error is None
    assert web.fetched() == [LANDING] and nothing_saved(r, pdf_dir)


def test_fp05_the_form_is_read_and_never_sent(engine, frs, pdf_dir):
    submit = f"{SITE}/submit"
    add_report(engine, links=[link(LANDING, "page")])
    web = Web({LANDING: page(article(EMAIL_FORM + "<button>Get Your Copy Now</button>"
                                     '<form id="mktoForm_9" action="https://app.marketo.example/save"></form>')),
               submit: pdf(pdf_bytes("behind-the-form"))})
    run(engine, web, frs)
    assert web.methods() == {"GET"}
    assert all(request.read() == b"" for request in web.requests)        # no body: nothing was filled in
    assert submit not in web.fetched() and "app.marketo.example" not in web.hosts()
    assert stored_files(pdf_dir) == []


def test_fp05_the_module_has_no_way_to_send_a_form():
    from mir import fullreport

    source = inspect.getsource(fullreport)
    for forbidden in (".post(", ".put(", ".patch(", '"POST"', "'POST'", '"PUT"', "'PUT'", "urlopen",
                      "httpx.Client(", "httpx.post", "httpx.request"):
        assert forbidden not in source, f"mir.fullreport must only read pages through PoliteFetcher: found {forbidden}"


def test_fp05_an_old_report_gets_its_form_read_from_the_page(engine, frs, pdf_dir):
    rid = add_report(engine, links=None)
    html = article('<button>Get Your Copy Now</button><script src="https://js.hsforms.net/forms/v2.js"></script>')
    web = Web({PAGE: page(html)})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "form_required" and "HubSpot" in r.access_evidence
    assert "Get Your Copy Now" in r.access_evidence and PAGE in r.access_evidence
    assert r.report_links == "[]" and json.loads(r.form_fields)["cta"] == ["Get Your Copy Now"]
    assert web.fetched() == [PAGE] and web.methods() == {"GET"}


def test_fp05_a_sign_up_box_without_a_button_for_the_report_is_not_personal_data_required(engine, frs, pdf_dir):
    rid = add_report(engine, links=(), form_fields=form(("form",), ("email",), ()))
    web = Web({})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "unknown" and EVIDENCE_NO_LINK in r.access_evidence and web.requests == []


def test_fp05_a_sign_up_box_does_not_hide_a_failed_download(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()], form_fields=form(("form",), ("email",), ()))
    run(engine, Web({}), frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and "HTTP 404" in r.report_error


@pytest.mark.parametrize("code", [404, 402, 500])
def test_fp05_a_form_with_a_button_wins_over_a_failed_or_paid_link(engine, frs, pdf_dir, code):
    rid = add_report(engine, links=[link()], form_fields=form())
    run(engine, Web({PDF_URL: status(code)}), frs)
    r = get(engine, rid)
    assert r.report_access == "form_required" and "Marketo" in r.access_evidence
    # what was tried and failed stays visible; a link behind a paywall is not a failed attempt
    assert r.report_error == (None if code == 402 else f"HTTP {code}：{PDF_URL}")


def test_fp05_a_pdf_that_can_be_downloaded_wins_over_a_form(engine, frs, pdf_dir):
    data = pdf_bytes("free-next-to-form")
    rid = add_report(engine, links=[link()], form_fields=form())
    run(engine, Web({PDF_URL: pdf(data)}), frs)
    r = get(engine, rid)
    assert r.report_access == "free" and r.pdf_sha256 == sha256(data)


# ======================================================================
# FP-06, FP-07: paid
# ======================================================================

def test_fp06_a_restricted_site_is_paid_and_never_contacted(engine, frs, pdf_dir):
    elsewhere = "https://cdn.other.example/report.pdf"
    rid = add_report(engine, "https://cn.gii.tw/report/123", links=[link(elsewhere)], extract_status="restricted",
                     extracted_text=None, extract_error="restricted site (gii.tw): link and snippet only")
    web = Web({elsewhere: pdf(pdf_bytes("paid-site")), "https://cn.gii.tw/report/123": page(article())})
    s = run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "paid" and EVIDENCE_RESTRICTED_LIST in r.access_evidence and r.report_error is None
    assert web.requests == [] and nothing_saved(r, pdf_dir)       # not even robots.txt, not even another site
    assert s.counts["paid"] == 1


def test_fp06_the_list_is_checked_now_even_if_the_page_was_read_before(engine, frs, pdf_dir):
    """The site was added to the list after this report was extracted, and it was never looked at for links."""
    url = "https://www.dataintelo.com/report/industrial-ethernet"
    rid = add_report(engine, url, links=None)
    web = Web({url: page(article('<a href="/files/r.pdf">PDF</a>'))})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "paid" and EVIDENCE_RESTRICTED_LIST in r.access_evidence and web.requests == []


@pytest.mark.parametrize("code", [401, 402])
def test_fp06_a_page_that_asked_for_login_or_payment_is_paid_without_a_request(engine, frs, pdf_dir, code):
    rid = add_report(engine, links=None, extract_status="restricted", extracted_text=None,
                     extract_error=f"HTTP {code} (login or payment required)")
    web = Web({PAGE: page(article('<a href="/files/ot-white-paper.pdf">PDF</a>')), PDF_URL: pdf(pdf_bytes("x"))})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "paid" and f"HTTP {code}" in r.access_evidence and r.report_error is None
    assert web.requests == [] and nothing_saved(r, pdf_dir)


@pytest.mark.parametrize("code", [401, 402])
def test_fp07_a_pdf_link_that_asks_for_login_or_payment_is_paid(engine, frs, pdf_dir, code):
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: status(code)})
    s = run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "paid" and f"HTTP {code}" in r.access_evidence and r.report_error is None
    assert nothing_saved(r, pdf_dir) and s.counts["paid"] == 1 and web.fetched() == [PDF_URL]


def test_fp07_a_link_to_a_restricted_site_is_paid_and_never_contacted(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link("https://www.dataintelo.com/files/report.pdf")])
    web = Web({"https://www.dataintelo.com/files/report.pdf": pdf(pdf_bytes("paid"))})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "paid" and EVIDENCE_RESTRICTED_LIST in r.access_evidence
    assert web.requests == [] and nothing_saved(r, pdf_dir)


def test_fp07_paid_is_reported_before_another_links_failure(engine, frs, pdf_dir):
    wall, gone = f"{SITE}/members/report.pdf", f"{SITE}/files/gone.pdf"
    rid = add_report(engine, links=[link(gone), link(wall)])
    run(engine, Web({wall: status(402)}), frs)
    r = get(engine, rid)
    assert r.report_access == "paid" and "HTTP 402" in r.access_evidence and r.report_error == f"HTTP 404：{gone}"


def test_fp07_a_free_copy_after_a_paid_link_is_still_free(engine, frs, pdf_dir):
    wall, good = f"{SITE}/members/report.pdf", f"{SITE}/files/public.pdf"
    data = pdf_bytes("public")
    rid = add_report(engine, links=[link(wall), link(good)])
    run(engine, Web({wall: status(401), good: pdf(data)}), frs)
    assert get(engine, rid).report_access == "free" and stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]


def test_fp07_a_refused_403_is_a_failure_not_paid(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: status(403)}), frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and "HTTP 403" in r.report_error


# ======================================================================
# FP-08 ... FP-13: failures, each with its reason; nothing is saved
# ======================================================================

def failed(engine, rid: int, why: str, folder) -> db.Report:
    r = get(engine, rid)
    assert r.report_access == "failed", (r.report_access, r.access_evidence)
    assert why in r.report_error, r.report_error
    assert r.access_evidence.startswith(EVIDENCE_FAILED_PREFIX) and why in r.access_evidence
    assert len(r.report_error) <= 500 and nothing_saved(r, folder)
    [row] = rows(engine, "fullreport")
    assert row.status == "error" and why in row.error
    assert f"report_id={rid}" in row.reason and "access=failed" in row.reason
    return r


def test_fp08_robots_txt_forbids_the_file(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: pdf(pdf_bytes("robots"))}, robots={"vendor.example": "User-agent: *\nDisallow: /files/\n"})
    run(engine, web, frs)
    failed(engine, rid, WHY_ROBOTS, pdf_dir)
    assert web.fetched() == []                                     # only robots.txt was read


def test_fp08_a_rule_for_our_own_agent_counts(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    rules = "User-agent: MIR-Digest\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    web = Web({PDF_URL: pdf(pdf_bytes("robots2"))}, robots={"vendor.example": rules})
    run(engine, web, frs)
    failed(engine, rid, WHY_ROBOTS, pdf_dir)
    assert web.fetched() == []


def test_fp09_a_file_declared_larger_than_the_limit_is_not_downloaded(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    body = b"%PDF-1.4\n" + b"0" * (2 * 1024 * 1024)                # the test limit is 1 MB
    run(engine, Web({PDF_URL: pdf(body)}), frs)
    failed(engine, rid, WHY_TOO_LARGE, pdf_dir)


def test_fp09_a_file_that_grows_past_the_limit_while_downloading_is_dropped(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])

    def chunks():
        yield b"%PDF-1.4\n"
        for _ in range(4):
            yield b"0" * (400 * 1024)

    def endless():
        return httpx.Response(200, content=chunks(), headers={"content-type": "application/pdf"})
    web = Web({PDF_URL: endless})
    run(engine, web, frs)
    failed(engine, rid, WHY_TOO_LARGE, pdf_dir)
    assert "content-length" not in endless().headers               # the size was not declared


def test_fp10_a_password_protected_pdf_is_not_saved(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(make_pdf(encrypt=True))}), frs)
    failed(engine, rid, WHY_UNREADABLE, pdf_dir)


def test_fp10_a_broken_pdf_is_not_saved(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(b"%PDF-1.4 this is not a real document")}), frs)
    failed(engine, rid, WHY_UNREADABLE, pdf_dir)


def test_fp11_a_pdf_with_more_pages_than_the_limit_is_not_saved(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: pdf(pdf_bytes("three-pages", pages=3))})
    run(engine, web, frs, fetch=fetcher(web, max_pdf_pages=2))
    failed(engine, rid, WHY_TOO_MANY_PAGES, pdf_dir)


def test_fp11_a_pdf_at_the_page_limit_is_saved(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: pdf(pdf_bytes("two-pages", pages=2))})
    run(engine, web, frs, fetch=fetcher(web, max_pdf_pages=2))
    r = get(engine, rid)
    assert r.report_access == "free" and r.pdf_pages == 2


def test_fp12_a_pdf_link_that_answers_with_a_web_page_is_a_failure(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: page(article('<p>Please <a href="/login">log in</a> to download.</p>'))})
    run(engine, web, frs)
    failed(engine, rid, WHY_NOT_PDF, pdf_dir)


def test_fp12_a_web_page_served_as_a_pdf_is_not_saved_either(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: lambda: httpx.Response(200, text=article(), headers={"content-type": "application/pdf"})})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and nothing_saved(r, pdf_dir)
    assert WHY_UNREADABLE in r.report_error or WHY_NOT_PDF in r.report_error


def test_fp12_a_page_behind_a_pdf_link_is_not_searched_for_more_links(engine, frs, pdf_dir):
    real = f"{SITE}/files/real.pdf"
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: page(article(f'<a href="{real}">the real file</a>')), real: pdf(pdf_bytes("real"))})
    run(engine, web, frs)
    failed(engine, rid, WHY_NOT_PDF, pdf_dir)
    assert web.fetched() == [PDF_URL]


@pytest.mark.parametrize("url", [
    "http://intranet.corp/reports/secret.pdf", "http://localhost/admin/export.pdf", "http://nas.lan/share/r.pdf",
    "http://127.0.0.1:8000/x.pdf", "http://169.254.169.254/latest/meta-data/x.pdf", "http://v6local.test/x.pdf",
])
def test_fp13_a_link_to_an_internal_address_is_never_contacted(engine, frs, pdf_dir, url):
    rid = add_report(engine, links=[link(url)])
    web = Web({url: pdf(pdf_bytes("internal"))})
    run(engine, web, frs)
    failed(engine, rid, WHY_INTERNAL, pdf_dir)
    assert web.requests == []                                      # no robots.txt, no file


def test_fp13_a_redirect_to_an_internal_address_is_not_followed(engine, frs, pdf_dir):
    inside = "http://169.254.169.254/latest/meta-data/report.pdf"
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: redirect(inside), inside: pdf(pdf_bytes("metadata"))})
    run(engine, web, frs)
    failed(engine, rid, WHY_INTERNAL, pdf_dir)
    assert "169.254.169.254" not in web.hosts()


def test_fp13_an_internal_pdf_link_on_the_landing_page_is_not_contacted(engine, frs, pdf_dir):
    inside = "http://intranet.corp/reports/secret.pdf"
    rid = add_report(engine, links=[link(LANDING, "page")])
    web = Web({LANDING: page(article(f'<a href="{inside}">internal copy</a>')), inside: pdf(pdf_bytes("inside"))})
    run(engine, web, frs)
    failed(engine, rid, WHY_INTERNAL, pdf_dir)
    assert web.hosts() == {"vendor.example"}


def test_fp13_a_stored_link_with_another_scheme_is_never_requested(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link("file:///etc/passwd.pdf"), link("ftp://vendor.example/r.pdf")])
    web = Web({})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and web.requests == [] and nothing_saved(r, pdf_dir)


def test_a_pdf_with_too_little_text_is_not_saved(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(make_pdf(text="Cover page only"))}), frs)
    failed(engine, rid, WHY_NO_TEXT, pdf_dir)


def test_a_scanned_pdf_without_text_is_not_saved(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(make_pdf(image_only=True))}), frs)
    failed(engine, rid, WHY_NO_TEXT, pdf_dir)


def test_the_text_limit_comes_from_the_settings(engine, tmp_path, pdf_dir):
    data = make_pdf(text="OT security white paper")
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(data)}), fr_settings(tmp_path, min_pdf_text_chars=5))
    assert get(engine, rid).report_access == "free" and stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]


def test_a_download_that_times_out_is_a_failure(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: httpx.ReadTimeout("too slow")}), frs)
    failed(engine, rid, WHY_TIMEOUT, pdf_dir)


def test_a_network_error_is_a_failure(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: httpx.ConnectError("connection refused")}), frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and r.report_error and nothing_saved(r, pdf_dir)


def test_the_reasons_of_every_attempt_are_kept_in_order(engine, frs, pdf_dir):
    gone, web_page = f"{SITE}/files/gone.pdf", f"{SITE}/files/page.pdf"
    rid = add_report(engine, links=[link(gone), link(web_page)])
    run(engine, Web({web_page: page(article())}), frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and "；" in r.report_error
    assert 0 <= r.report_error.index("HTTP 404") < r.report_error.index(WHY_NOT_PDF)
    assert r.access_evidence.startswith(EVIDENCE_FAILED_PREFIX) and "HTTP 404" in r.access_evidence
    assert WHY_NOT_PDF not in r.access_evidence                    # the evidence names the first reason only


def test_the_stored_reason_is_never_longer_than_500_characters(engine, frs, pdf_dir):
    links = [link(f"{SITE}/files/{'very-long-name-' * 25}{i}.pdf") for i in range(3)]
    rid = add_report(engine, links=links)
    run(engine, Web({}), frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and 0 < len(r.report_error) <= 500 and "HTTP 404" in r.report_error


# ======================================================================
# FP-14, FP-15: nothing to find, and reports that are not handled at all
# ======================================================================

def test_fp14_no_link_and_no_form_is_unknown(engine, frs, pdf_dir):
    rid = add_report(engine, links=())
    web = Web({})
    s = run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "unknown" and EVIDENCE_NO_LINK in r.access_evidence and r.report_error is None
    assert web.requests == [] and nothing_saved(r, pdf_dir) and s.counts["unknown"] == 1
    [row] = rows(engine, "fullreport")
    assert row.status == "ok" and row.error is None and "access=unknown" in row.reason


def test_fp14_an_old_report_whose_page_has_nothing_is_unknown(engine, frs, pdf_dir):
    rid = add_report(engine, links=None)
    web = Web({PAGE: page(article('<a href="/about">About us</a>'))})
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "unknown" and r.report_links == "[]" and r.form_fields is None
    assert web.fetched() == [PAGE]


def test_fp15_low_relevance_and_other_types_are_never_downloaded(engine, frs, pdf_dir):
    low = add_report(engine, f"{SITE}/a", links=[link()], relevance="低")
    off = add_report(engine, f"{SITE}/b", links=[link()], relevance="無關")
    news = add_report(engine, f"{SITE}/c", links=[link()], content_type="news")
    short = add_report(engine, f"{SITE}/d", links=[link()], content_type="short_article")
    untyped = add_report(engine, f"{SITE}/e", links=[link()], content_type=None)
    unjudged = add_report(engine, f"{SITE}/f", links=[link()], relevance=None)
    web = Web({PDF_URL: pdf(pdf_bytes("fp15"))})
    everything = [low, off, news, short, untyped, unjudged]
    for ids in (None, everything):                                  # asking for them by id changes nothing
        s = run(engine, web, frs, ids=ids, redo=True)
        assert s.report_ids == [] and sum(s.counts.values()) == 0 and s.saved == 0
    assert web.requests == [] and stored_files(pdf_dir) == []
    for rid in everything:
        r = get(engine, rid)
        assert r.report_access is None and r.access_evidence is None and r.report_error is None
        assert r.pdf_sha256 is None and r.report_text is None
    assert rows(engine, "fullreport") == []


def test_fp15_uploads_and_excluded_reports_are_not_handled(engine, frs, pdf_dir):
    upload = add_report(engine, "upload://1", links=[link()], source_type="upload", internal_only=True)
    excluded = add_report(engine, f"{SITE}/x", links=[link()], status="excluded", status_reason="too old")
    web = Web({PDF_URL: pdf(pdf_bytes("fp15b"))})
    s = run(engine, web, frs, ids=[upload, excluded])
    assert s.report_ids == [] and web.requests == []
    assert get(engine, upload).report_access is None and get(engine, excluded).report_access is None


def test_fp15_medium_relevance_is_handled_and_the_levels_come_from_the_settings(engine, tmp_path, pdf_dir):
    medium = add_report(engine, links=())
    with Session(engine) as session, session.begin():
        session.get(db.Report, medium).relevance_level = "中"
    assert run(engine, Web({}), fr_settings(tmp_path, relevance_levels=("高",))).report_ids == []
    assert get(engine, medium).report_access is None
    assert run(engine, Web({}), fr_settings(tmp_path)).report_ids == [medium]
    assert get(engine, medium).report_access == "unknown"


def test_fp15_a_report_already_tried_is_left_alone(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()], report_access="unknown", access_evidence="沒有找到下載連結")
    web = Web({PDF_URL: pdf(pdf_bytes("later"))})
    assert run(engine, web, frs).report_ids == [] and web.requests == []
    assert get(engine, rid).report_access == "unknown"


def test_fp15_the_type_the_client_chose_decides(engine, frs, pdf_dir):
    """Manual Full Report on an automatic News: handled. Manual News on an automatic Full Report: not handled."""
    made_full = add_report(engine, f"{SITE}/made-full", links=[link()], content_type="news")
    made_news = add_report(engine, f"{SITE}/made-news", links=[link()], content_type="full_report")
    curate(engine, made_full, user_content_type="full_report")
    curate(engine, made_news, user_content_type="news")
    data = pdf_bytes("manual-type")
    web = Web({PDF_URL: pdf(data)})
    s = run(engine, web, frs)
    assert s.report_ids == [made_full] and web.fetched() == [PDF_URL]
    assert get(engine, made_full).report_access == "free"
    assert get(engine, made_full).content_type == "news"            # the automatic type is not rewritten
    assert get(engine, made_news).report_access is None and get(engine, made_news).pdf_sha256 is None


# ======================================================================
# FP-16, FP-29: one file per content, named by its sha256, in the PDF folder only
# ======================================================================

def test_fp16_two_reports_with_the_same_pdf_share_one_file(engine, frs, pdf_dir):
    data = pdf_bytes("shared")
    first_url, second_url = f"{SITE}/files/a.pdf", "https://mirror.example/copy/b.pdf"
    first = add_report(engine, f"{SITE}/news/1", links=[link(first_url)])
    second = add_report(engine, f"{SITE}/news/2", links=[link(second_url)])
    s = run(engine, Web({first_url: pdf(data), second_url: pdf(data)}), frs)
    a, b = get(engine, first), get(engine, second)
    assert a.report_access == b.report_access == "free" and s.counts["free"] == 2
    assert a.pdf_sha256 == b.pdf_sha256 == sha256(data) and (a.pdf_url, b.pdf_url) == (first_url, second_url)
    assert a.report_text == b.report_text and PDF_MARK in b.report_text
    assert stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]
    assert (pdf_dir / f"{sha256(data)}.pdf").read_bytes() == data


def test_fp16_a_file_that_is_already_there_is_not_written_again(engine, frs, pdf_dir):
    data = pdf_bytes("already-there")
    pdf_dir.mkdir(parents=True)
    target = pdf_dir / f"{sha256(data)}.pdf"
    target.write_bytes(data)
    os.utime(target, ns=(1_600_000_000 * 10 ** 9, 1_600_000_000 * 10 ** 9))
    rid = add_report(engine, links=[link()])
    s = run(engine, Web({PDF_URL: pdf(data)}), frs)
    r = get(engine, rid)
    assert r.report_access == "free" and r.pdf_sha256 == sha256(data) and PDF_MARK in r.report_text
    assert s.saved == 0 and target.read_bytes() == data
    assert target.stat().st_mtime_ns > 1_600_000_000 * 10 ** 9     # marked as just used: not removed as an old file
    assert stored_files(pdf_dir) == [target.name]


def test_fp16_different_pdfs_get_different_files(engine, frs, pdf_dir):
    one, two = pdf_bytes("one"), pdf_bytes("two")
    add_report(engine, f"{SITE}/news/1", links=[link(f"{SITE}/files/1.pdf")])
    add_report(engine, f"{SITE}/news/2", links=[link(f"{SITE}/files/2.pdf")])
    s = run(engine, Web({f"{SITE}/files/1.pdf": pdf(one), f"{SITE}/files/2.pdf": pdf(two)}), frs)
    assert stored_files(pdf_dir) == sorted([f"{sha256(one)}.pdf", f"{sha256(two)}.pdf"]) and s.saved == 2


def test_fp29_the_file_is_named_by_its_content_and_nothing_is_written_anywhere_else(engine, frs, pdf_dir, tmp_path):
    data = pdf_bytes("fp29")
    hostile = f"{SITE}/files/..%2F..%2Fevil.pdf?name=../../evil.pdf"
    add_report(engine, f"{SITE}/news/1", links=[link(hostile)], title="../../OT security white paper")
    add_report(engine, f"{SITE}/news/2", links=[link(f"{SITE}/files/gone.pdf")])
    add_report(engine, f"{SITE}/news/3", links=[link(f"{SITE}/files/broken.pdf")])
    before = {p for p in tmp_path.rglob("*") if p.is_file()}
    assert not pdf_dir.exists()
    run(engine, Web({hostile: pdf(data), f"{SITE}/files/broken.pdf": pdf(b"%PDF-1.4 broken")}), frs)
    new = {p for p in tmp_path.rglob("*") if p.is_file()} - before
    outside = [p for p in new if pdf_dir not in p.parents and not p.name.startswith("frb.db")]
    assert outside == []                                           # only the database and the PDF folder
    assert stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]        # no temporary file, no failed download
    assert len(sha256(data)) == 64 and sha256(data) == sha256(data).lower()
    assert not list(tmp_path.rglob("evil*"))


def test_fp29_the_stored_file_can_be_found_again_from_the_database(engine, frs, pdf_dir):
    from mir import fullreport

    data = pdf_bytes("lookup")
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(data)}), frs)
    assert fullreport.pdf_path(get(engine, rid).pdf_sha256).read_bytes() == data


# ======================================================================
# FP-26: what the client chose is never overwritten
# ======================================================================

def test_fp26_a_manual_access_stays_while_the_automatic_one_is_written(engine, frs, pdf_dir):
    data = pdf_bytes("fp26")
    rid = add_report(engine, links=[link()])
    curate(engine, rid, user_report_access="paid")
    run(engine, Web({PDF_URL: pdf(data)}), frs)
    r, row = get(engine, rid), curation_row(engine, rid)
    assert r.report_access == "free" and r.pdf_sha256 == sha256(data)          # the automatic value
    assert row.user_report_access == "paid" and row.user_content_type is None  # the client's value, untouched
    assert curation.effective_access(r, row) == "paid"
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(db.CurationHistory)) == 0
        assert session.scalar(select(func.count()).select_from(db.ReportCuration)) == 1


def test_fp26_no_curation_row_is_created_by_the_step(engine, frs, pdf_dir):
    rid = add_report(engine, links=())
    run(engine, Web({}), frs)
    assert get(engine, rid).report_access == "unknown" and curation_row(engine, rid) is None


# ======================================================================
# FP-27: activity rows; one report never stops the run
# ======================================================================

def test_fp27_every_report_has_one_row_and_a_failed_one_is_an_error(engine, frs, pdf_dir):
    good, gone, bare = (f"{SITE}/files/{n}.pdf" for n in ("good", "gone", "bare"))
    ok_id = add_report(engine, f"{SITE}/news/1", links=[link(good)])
    bad_id = add_report(engine, f"{SITE}/news/2", links=[link(gone)])
    none_id = add_report(engine, f"{SITE}/news/3", links=())
    s = run(engine, Web({good: pdf(pdf_bytes("fp27"))}), frs)
    assert s.report_ids == [ok_id, bad_id, none_id]
    assert (s.counts["free"], s.counts["failed"], s.counts["unknown"]) == (1, 1, 1) and s.saved == 1
    per_report = rows(engine, "fullreport")
    assert len(per_report) == 3
    by_id = {rid: next(r for r in per_report if f"report_id={rid}" in r.reason) for rid in s.report_ids}
    assert "access=free" in by_id[ok_id].reason and by_id[ok_id].status == "ok" and by_id[ok_id].error is None
    assert "access=unknown" in by_id[none_id].reason and by_id[none_id].status == "ok"
    assert "access=failed" in by_id[bad_id].reason and by_id[bad_id].status == "error"
    assert by_id[bad_id].error and "HTTP 404" in by_id[bad_id].error
    assert get(engine, bad_id).report_error in by_id[bad_id].error or by_id[bad_id].error in get(engine, bad_id).report_error
    [run_row] = rows(engine, "fullreport_run")
    assert all(f"{value}=1" in run_row.reason for value in ("free", "failed", "unknown"))
    last = db.recent_activity(1, run_id=RUN_ID, engine=engine)[0]
    assert last.step == "fullreport_run"


def test_fp27_a_run_with_nothing_to_do_still_writes_its_run_row(engine, frs, pdf_dir):
    s = run(engine, Web({}), frs)
    assert s.report_ids == [] and rows(engine, "fullreport") == [] and len(rows(engine, "fullreport_run")) == 1


def test_fp27_an_unexpected_error_for_one_report_does_not_stop_the_run(engine, frs, pdf_dir):
    boom, good = f"{SITE}/files/boom.pdf", f"{SITE}/files/good.pdf"
    data = pdf_bytes("after-the-error")
    first = add_report(engine, f"{SITE}/news/1", links=[link(boom)])
    second = add_report(engine, f"{SITE}/news/2", links=[link(good)])
    web = Web({good: pdf(data)})
    polite = fetcher(web)
    real_fetch = polite.fetch

    def fetch(url):
        if url == boom:
            raise RuntimeError("kaboom-unexpected-7731")
        return real_fetch(url)
    polite.fetch = fetch
    s = run(engine, web, frs, fetch=polite)                         # must not raise
    a, b = get(engine, first), get(engine, second)
    assert s.report_ids == [first, second]
    assert a.report_access == "failed" and "kaboom-unexpected-7731" in a.report_error and a.pdf_sha256 is None
    assert b.report_access == "free" and b.pdf_sha256 == sha256(data)
    error_rows = [r for r in rows(engine, "fullreport") if r.status == "error"]
    assert len(error_rows) == 1 and "kaboom-unexpected-7731" in error_rows[0].error
    assert len(rows(engine, "fullreport_run")) == 1


def test_fp27_a_key_like_string_in_an_error_is_masked_everywhere_it_is_stored(engine, frs, pdf_dir):
    secret = "sk-" + "ant-" + "abc123def456ghi789"
    rid = add_report(engine, links=[link()])
    web = Web({})
    polite = fetcher(web)

    def fetch(url):
        raise RuntimeError(f"proxy said api_key={secret}")
    polite.fetch = fetch
    run(engine, web, frs, fetch=polite)
    r = get(engine, rid)
    assert r.report_access == "failed" and r.report_error
    assert secret not in r.report_error and secret not in (r.access_evidence or "")   # both are shown on the page
    text = " ".join(f"{row.reason} {row.error}" for row in db.recent_activity(50, run_id=RUN_ID, engine=engine))
    assert secret not in text


# ======================================================================
# FP-28: reports collected before part B, redo, ids, limit
# ======================================================================

def test_fp28_an_old_report_is_read_again_once_and_then_handled_like_any_other(engine, frs, pdf_dir):
    data = pdf_bytes("fp28")
    rid = add_report(engine, "https://short.example/x", links=None, final_url=PAGE)
    html = article('<a href="/files/ot-white-paper.pdf">Download the white paper (PDF)</a>')
    web = Web({PAGE: page(html), PDF_URL: pdf(data)})
    s = run(engine, web, frs)
    r = get(engine, rid)
    assert s.report_ids == [rid] and r.report_access == "free" and r.pdf_sha256 == sha256(data)
    assert web.fetched() == [PAGE, PDF_URL]                        # the page after redirects, not the short link
    stored = json.loads(r.report_links)
    assert [(x["url"], x["kind"]) for x in stored] == [(PDF_URL, "pdf")]
    assert r.extracted_text == WEB_TEXT                            # the stored web text is not replaced
    again = run(engine, web, frs)
    assert again.report_ids == [] and web.fetched() == [PAGE, PDF_URL]


def test_fp28_an_old_report_without_a_final_url_uses_its_url(engine, frs, pdf_dir):
    rid = add_report(engine, links=None, final_url=None)
    web = Web({PAGE: page(article())})
    run(engine, web, frs)
    assert web.fetched() == [PAGE] and get(engine, rid).report_access == "unknown"


def test_fp28_redo_tries_a_failed_report_again(engine, frs, pdf_dir):
    data = pdf_bytes("redo")
    rid = add_report(engine, links=[link()])
    run(engine, Web({}), frs)
    assert get(engine, rid).report_access == "failed" and get(engine, rid).report_error
    web = Web({PDF_URL: pdf(data)})
    assert run(engine, web, frs).report_ids == [] and web.requests == []       # not without --redo
    s = run(engine, web, frs, redo=True, ids=[rid])
    r = get(engine, rid)
    assert s.report_ids == [rid] and r.report_access == "free" and r.report_error is None
    assert r.access_evidence == f"下載成功：{PDF_URL}" and r.pdf_sha256 == sha256(data)


def test_fp28_redo_replaces_the_old_pdf_columns_and_removes_the_old_file(engine, frs, pdf_dir):
    old, new = pdf_bytes("old-edition"), pdf_bytes("new-edition", pages=2)
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(old)}), frs)
    assert get(engine, rid).pdf_sha256 == sha256(old)
    os.utime(pdf_dir / f"{sha256(old)}.pdf", (1_600_000_000, 1_600_000_000))     # saved long ago
    run(engine, Web({PDF_URL: pdf(new)}), frs, redo=True)
    r = get(engine, rid)
    assert (r.pdf_sha256, r.pdf_bytes, r.pdf_pages) == (sha256(new), len(new), 2)
    assert "variant new-edition" in r.report_text and "variant old-edition" not in r.report_text
    assert stored_files(pdf_dir) == [f"{sha256(new)}.pdf"]


def test_fp28_redo_still_only_takes_relevant_full_reports(engine, frs, pdf_dir):
    news = add_report(engine, links=[link()], content_type="news", report_access="unknown")
    web = Web({PDF_URL: pdf(pdf_bytes("x"))})
    assert run(engine, web, frs, redo=True, ids=[news]).report_ids == [] and web.requests == []


def test_ids_and_limit_choose_the_reports_in_id_order(engine, frs, pdf_dir):
    ids = [add_report(engine, f"{SITE}/news/{i}", links=()) for i in range(4)]
    assert run(engine, Web({}), frs, ids=[ids[2], ids[0]], limit=1).report_ids == [ids[0]]
    assert run(engine, Web({}), frs, ids=[ids[2]]).report_ids == [ids[2]]
    assert run(engine, Web({}), frs, limit=1).report_ids == [ids[1]]
    assert run(engine, Web({}), frs).report_ids == [ids[3]]
    assert all(get(engine, rid).report_access == "unknown" for rid in ids)


def test_a_run_gets_a_run_id_of_its_own_when_none_is_given(engine, frs, pdf_dir):
    from mir import fullreport

    add_report(engine, links=())
    s = fullreport.run_fullreport(engine=engine, settings=frs, fetcher=fetcher(Web({})))
    assert s.run_id and len(rows(engine, "fullreport", s.run_id)) == 1
