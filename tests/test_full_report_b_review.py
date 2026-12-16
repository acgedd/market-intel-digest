"""Full report, part B: the rules added after the two reviews (the contract is at the top of
tests/test_full_report_b.py; sections 2, 3, 4, 6, 7 and 8 name them).

1. Which links and files count: links outside the content, "is this PDF the report", forms, user names in links.
2. Retry of transient failures and the cap on reports per run.
3. Limits: one download as a whole, the text of a PDF, hosts written with a trailing dot.
4. A different PDF for the same report: the summary and the old file.
5. The cost cap of one report also stops rewrites.
6. What the API shows, and how the PDF route sends a file.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session

from mir import db, extract, fullreport, summarize
from mir.settings import SettingsError, load_extract_settings, load_fullreport_settings
from tests import test_extract as te
from tests import test_full_report_b_summary as fs
from tests import test_summarize as ts
from tests.full_report_b_support import (FULLREPORT_TOML, LANDING, PAGE, PDF_URL, Web, add_report, article,
                                         fetcher, form, fr_settings, frs, get, link, make_engine, page, pdf,  # noqa: F401
                                         pdf_bytes, pdf_dir, redirect, rows, run, sha256, status, stored_files)
from tests.test_curate_api import account, client, make_client, mir_db  # noqa: F401  (fixtures)
from tests.test_curate_api import add_report as add_api_report
from tests.test_curate_api import classify
from tests.test_full_report_b_api import (add_pdf_report, detail, error_rows, fake_pdf, get_pdf, listed, set_report,
                                          sha_of)
from tests.upload_support import make_pdf

SITE = "https://vendor.example"
TERMS_URL = f"{SITE}/files/terms-and-conditions.pdf"
TERMS_TEXT = ("These terms and conditions govern the use of this web site. The laws of the State of Delaware apply. "
              "Information technology services are provided as is, without a warranty for operational use. " * 4)
NOT_THE_REPORT = "PDF 與報告不符"
LONG_TITLE = "2025 State of Operational Technology and Cybersecurity Report"
LONG_URL = f"{SITE}/docs/report-state-of-ot-cybersecurity-2025.pdf"
PLAIN_TEXT = "Chapter one. Managed switches and gateways are described in general words for every reader. " * 4


@pytest.fixture
def engine(tmp_path):
    return make_engine(tmp_path)


def links_of(html: str, settings) -> list[str]:
    return [x["url"] for x in extract.find_report_links(html.encode(), f"{SITE}/news/report", settings)]


def set_fields(engine, rid: int, **fields) -> None:
    with Session(engine) as session, session.begin():
        for name, value in fields.items():
            setattr(session.get(db.Report, rid), name, value)


# ======================================================================
# 1a. links outside the content of the page
# ======================================================================

@pytest.mark.parametrize("before, after", [
    ("<header>", "</header>"), ("<nav>", "</nav>"), ("<footer>", "</footer>"),
    ('<div role="navigation">', "</div>"), ('<div role="contentinfo">', "</div>"), ('<div role="banner">', "</div>"),
    ('<section role="Banner region">', "</section>"),
    ("<footer><div><ul><li><span>", "</span></li></ul></div></footer>"),
])
def test_fp01_links_in_the_header_the_menu_and_the_footer_are_not_candidates(frs, before, after):
    outside = '<a href="/files/terms.pdf">Terms</a><a href="/brochures">Download our brochures</a>'
    inside = '<p><a href="/files/report.pdf">The report</a> <a href="/get">Download</a></p>'
    expected = [f"{SITE}/files/report.pdf", f"{SITE}/get"]
    assert links_of(f"<html><body>{before}{outside}{after}{inside}</body></html>", frs) == expected
    assert links_of(f"<html><body>{inside}{before}{outside}{after}</body></html>", frs) == expected


def test_fp01_a_link_inside_an_element_with_another_role_is_still_a_candidate(frs):
    html = '<div role="main"><a role="button" href="/files/report.pdf">Download</a></div>'
    assert links_of(html, frs) == [f"{SITE}/files/report.pdf"]


# ======================================================================
# 1b. the PDF has to be the report
# ======================================================================

def test_fp01_a_pdf_that_is_not_the_report_is_not_saved(engine, frs, pdf_dir):
    rid = add_report(engine, title=LONG_TITLE, links=[link(TERMS_URL, text="Terms")])
    run(engine, Web({TERMS_URL: pdf(make_pdf(text=TERMS_TEXT))}), frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and r.report_error == f"{NOT_THE_REPORT}：{TERMS_URL}"
    assert r.pdf_sha256 is None and r.report_text is None and stored_files(pdf_dir) == []
    [row] = rows(engine, "fullreport")
    assert row.status == "error" and NOT_THE_REPORT in row.error


def test_fp01_the_next_candidate_is_tried_after_a_pdf_that_does_not_match(engine, frs, pdf_dir):
    data = make_pdf(text=PLAIN_TEXT)
    rid = add_report(engine, title=LONG_TITLE, links=[link(TERMS_URL, text="Terms"), link(LONG_URL, text="Download")])
    web = Web({TERMS_URL: pdf(make_pdf(text=TERMS_TEXT)), LONG_URL: pdf(data)})
    run(engine, web, frs)
    r = get(engine, rid)
    assert web.fetched() == [TERMS_URL, LONG_URL]
    assert r.report_access == "free" and r.pdf_url == LONG_URL and r.report_error is None
    assert stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]


def test_fp02_the_reports_own_address_is_accepted_without_comparing_titles(engine, frs, pdf_dir):
    own = f"{SITE}/files/doc-4711.pdf"
    data = make_pdf(text=PLAIN_TEXT)
    stored = add_report(engine, own, title="Quantum radar for harbours", links=[link(own, text="")])
    old = add_report(engine, f"{SITE}/go/4711", final_url=own, title="Quantum radar for harbours", links=None)
    run(engine, Web({own: pdf(data)}), frs)
    assert get(engine, stored).report_access == "free" and get(engine, old).report_access == "free"


def test_fp02_an_old_report_whose_page_answers_with_a_pdf_is_accepted_too(engine, frs, pdf_dir):
    """Never looked at before, and its address turns out to lead to a PDF somewhere else."""
    final = "https://cdn.vendor.example/x/4711.pdf"
    rid = add_report(engine, f"{SITE}/go/4711", title="Quantum radar for harbours", links=None)
    run(engine, Web({f"{SITE}/go/4711": redirect(final), final: pdf(make_pdf(text=PLAIN_TEXT))}), frs)
    assert get(engine, rid).report_access == "free" and get(engine, rid).pdf_url == final


def matches(settings, title, *, link_text="", url=f"{SITE}/files/doc.pdf", pdf_title=None, text="") -> bool:
    from mir.title_match import pdf_matches_title

    return pdf_matches_title(title, link_text=link_text, urls=(url,), pdf_title=pdf_title, text=text, settings=settings)


@pytest.mark.parametrize("title, found_in", [
    (LONG_TITLE, {"link_text": "Download", "url": LONG_URL}),                         # only the file name says it
    (LONG_TITLE, {"link_text": "Operational technology and cybersecurity: the state of play"}),
    (LONG_TITLE, {"pdf_title": "State of Operational Technology and Cybersecurity"}),
    (LONG_TITLE, {"text": "The state of operational technology in 2025."}),
    (LONG_TITLE, {"url": f"{SITE}/StateOfOTCybersecurity2025.pdf"}),                  # words run together
    ("Industrial Ethernet Market Outlook", {"text": "INDUSTRIAL  ETHERNET adoption keeps growing."}),
    ("OT security white paper", {"url": f"{SITE}/ot-security.pdf"}),                  # one usable word: half is one
    ("Switch migration report", {"text": "Plan the migration in three steps."}),       # two usable words: one is half
    ("2026 台灣智慧製造白皮書", {"link_text": "下載智慧製造報告"}),
    ("2026 台灣智慧製造白皮書", {"text": "本報告說明智 慧 製 造\n的現況。"}),                    # a PDF with loose spacing
    ("工業網路資安白皮書", {"url": f"{SITE}/%E5%B7%A5%E6%A5%AD%E7%B6%B2%E8%B7%AF.pdf"}),    # 工業網路, percent-encoded
    ("2025 Annual Report", {"url": f"{SITE}/annual-report-2025.pdf"}),                # nothing but general words
    ("Global Market Report 2026", {"pdf_title": "Global market report"}),
    ("Industrial Automation Outlook", {"url": f"{SITE}/industrial-automation-market-conditions.pdf"}),
    ("OT Cybersecurity Maturity Study", {"url": f"{SITE}/ot-cybersecurity-policy-study.pdf", "text": "Maturity levels."}),
])
def test_fp01_a_pdf_that_names_the_report_matches(frs, title, found_in):
    assert matches(frs, title, **found_in) is True


@pytest.mark.parametrize("title, found_in", [
    (LONG_TITLE, {"link_text": "Download the report", "text": PLAIN_TEXT}),
    (LONG_TITLE, {"link_text": "Download the 2025 report", "text": "State of the technology in 2025."}),   # general words
    (LONG_TITLE, {"text": "Cybersecurity is mentioned once."}),                       # one of five words is not enough
    (LONG_TITLE, {"text": PLAIN_TEXT * 40 + "operational technology cybersecurity"}),   # after the first 3,000 characters
    (LONG_TITLE, {"link_text": "Terms", "url": TERMS_URL, "text": TERMS_TEXT}),
    (LONG_TITLE, {"link_text": "Terms", "url": TERMS_URL, "text": "Operational technology and cybersecurity terms."}),
    ("Industrial Ethernet Market Outlook 2027", {"text": "The market outlook for 2027 is bright."}),
    ("2026 台灣智慧製造白皮書", {"link_text": "下載白皮書", "text": "2026 台灣食品加工年報"}),
    ("2025 Annual Report", {"url": f"{SITE}/product-catalog.pdf", "text": "Our annual report of 2025 is elsewhere."}),
    ("Ethernet switch security", {"url": f"{SITE}/privacy-policy.pdf", "text": "Ethernet switch security"}),
    ("Ethernet switch security", {"url": f"{SITE}/General_Conditions_2025.pdf", "text": "Ethernet switch security"}),
])
def test_fp01_a_pdf_about_something_else_does_not_match(frs, title, found_in):
    assert matches(frs, title, **found_in) is False


@pytest.mark.parametrize("title", [None, "", "   ", "White Paper", "The report", "白皮書", "---"])
def test_fp01_a_title_without_a_usable_word_accepts_the_pdf(frs, title):
    assert matches(frs, title, text=PLAIN_TEXT) is True


def test_fp01_a_report_about_terms_or_privacy_still_matches_its_own_pdf(frs):
    assert matches(frs, "Data privacy in connected factories", url=f"{SITE}/data-privacy-factories.pdf") is True


def test_fp01_the_words_and_the_number_of_matches_come_from_the_settings(frs):
    title, text = "Harbour crane automation sensors", "Crane automation in practice."
    assert matches(frs, title, text=text) is True
    assert matches(dataclasses.replace(frs, min_title_match_words=3), title, text=text) is False
    assert matches(dataclasses.replace(frs, title_stop_words=("crane",)), title, text=text) is False


# ======================================================================
# 1c. form_required needs a form and a button; failed attempts stay visible
# ======================================================================

@pytest.mark.parametrize("found", [
    form(("Marketo",), (), ()), form(("form",), ("email",), ()), form((), (), ("Get Your Copy Now",)),
], ids=["tracker alone", "newsletter form alone", "button alone"])
def test_fp05_half_the_evidence_on_the_reports_page_is_not_personal_data_required(engine, frs, pdf_dir, found):
    rid = add_report(engine, links=(), form_fields=found)
    run(engine, Web({}), frs)
    assert get(engine, rid).report_access == "unknown"


@pytest.mark.parametrize("body", [
    '<script src="//munchkin.marketo.net/munchkin.js"></script>', "<button>Download now</button>",
], ids=["tracker alone", "button alone"])
def test_fp05_half_the_evidence_on_a_landing_page_is_not_either(engine, frs, pdf_dir, body):
    rid = add_report(engine, links=[link(LANDING, "page")])
    run(engine, Web({LANDING: page(article(body))}), frs)
    r = get(engine, rid)
    assert r.report_access == "unknown" and LANDING in r.access_evidence


def test_fp05_a_form_service_and_a_button_on_a_landing_page_count(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link(LANDING, "page", text="Read more")])
    body = '<form id="mktoForm_1"></form><button>Get Your Copy Now</button>'
    run(engine, Web({LANDING: page(article(body))}), frs)
    r = get(engine, rid)
    assert r.report_access == "form_required" and LANDING in r.access_evidence
    assert "Marketo" in r.access_evidence and "Get Your Copy Now" in r.access_evidence


EMAIL_FORM = '<form action="/send"><input type="email" name="email"></form>'


def test_fp05_an_email_form_alone_counts_only_behind_a_download_link(engine, frs, pdf_dir):
    asked = add_report(engine, f"{SITE}/news/1", links=[link(LANDING, "page", text="Download the white paper")])
    other = add_report(engine, f"{SITE}/news/2", links=[link(LANDING, "page", text="")])
    run(engine, Web({LANDING: page(article(EMAIL_FORM))}), frs)
    assert get(engine, asked).report_access == "form_required"
    assert get(engine, other).report_access == "unknown"


def test_fp05_an_email_form_next_to_a_pdf_link_is_a_sign_up_box(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link(LANDING, "page", text="Download the white paper")])
    run(engine, Web({LANDING: page(article(EMAIL_FORM + f'<a href="{PDF_URL}">PDF</a>'))}), frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and "HTTP 404" in r.report_error


def test_fp05_the_failed_attempts_are_listed_next_to_form_required_and_paid(engine, frs, pdf_dir):
    gone, wall = f"{SITE}/files/gone.pdf", f"{SITE}/members/report.pdf"
    asked = add_report(engine, f"{SITE}/news/1", links=[link(gone)], form_fields=form())
    paid = add_report(engine, f"{SITE}/news/2", links=[link(gone), link(wall)])
    run(engine, Web({wall: status(402)}), frs)
    a, p = get(engine, asked), get(engine, paid)
    assert a.report_access == "form_required" and a.report_error == f"HTTP 404：{gone}"
    assert p.report_access == "paid" and p.report_error == f"HTTP 404：{gone}"
    assert all(r.status == "ok" for r in rows(engine, "fullreport"))        # still not a failed report


# ======================================================================
# 1d. a link that holds a user name or password
# ======================================================================

@pytest.mark.parametrize("href", ["https://user:pass@vendor.example/r.pdf", "https://user@vendor.example/r.pdf",
                                  "//user:pass@vendor.example/r.pdf", "https://:pass@vendor.example/r.pdf"])
def test_fp13_a_link_with_a_user_name_or_password_is_not_a_candidate(frs, href):
    assert links_of(f'<a href="{href}">Download</a>', frs) == []


def test_fp13_a_stored_link_with_a_password_is_never_requested_and_not_counted(engine, frs, pdf_dir):
    data = pdf_bytes("after-credentials")
    secret = "https://user:hunter2@vendor.example/r.pdf"
    rid = add_report(engine, links=[link(secret), link()])
    web = Web({PDF_URL: pdf(data)})
    run(engine, web, dataclasses.replace(frs, max_connections_per_report=1))
    assert web.fetched() == [PDF_URL] and get(engine, rid).report_access == "free"
    alone = add_report(engine, f"{SITE}/news/2", links=[link(secret)])
    web = Web({})
    run(engine, web, frs)
    r = get(engine, alone)
    assert web.requests == [] and r.report_access == "failed" and "連結含帳號密碼" in r.report_error
    assert "hunter2" not in r.report_error + r.access_evidence
    assert all("hunter2" not in f"{row.reason} {row.error}" for row in rows(engine, "fullreport"))


def test_fp13_a_redirect_to_an_address_with_a_password_saves_nothing(engine, frs, pdf_dir):
    secret = "https://user:hunter2@cdn.vendor.example/ot-security.pdf"
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: redirect(secret), secret: pdf(pdf_bytes("behind")),
                     "https://cdn.vendor.example/ot-security.pdf": pdf(pdf_bytes("behind"))}), frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and "連結含帳號密碼" in r.report_error and stored_files(pdf_dir) == []
    assert "hunter2" not in r.report_error + r.access_evidence and r.pdf_url is None


# ======================================================================
# 2. retry of transient failures, and a cap per run
# ======================================================================

TRANSIENT = {
    "timeout": httpx.ReadTimeout("slow"), "network": httpx.ConnectError("refused"),
    "500": status(500), "503": status(503),
}


@pytest.mark.parametrize("answer", TRANSIENT.values(), ids=TRANSIENT.keys())
def test_fp28_a_transient_failure_is_tried_again_twice_without_redo(engine, frs, pdf_dir, answer):
    rid = add_report(engine, links=[link()])
    handled = [run(engine, Web({PDF_URL: answer}), frs).report_ids for _ in range(5)]
    assert handled == [[rid], [rid], [rid], [], []]                          # the first try and two retries
    r = get(engine, rid)
    assert r.report_access == "failed" and r.report_retries == 2


def test_fp28_a_retry_that_works_ends_it(engine, frs, pdf_dir):
    data = pdf_bytes("second-try")
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: status(503)}), frs)
    assert get(engine, rid).report_retries is None                           # the first try is not a retry
    run(engine, Web({PDF_URL: pdf(data)}), frs)
    r = get(engine, rid)
    assert r.report_access == "free" and r.report_error is None and r.report_retries == 1
    assert run(engine, Web({}), frs).report_ids == []


def test_fp28_a_file_that_could_not_be_written_is_tried_again(engine, frs, pdf_dir, monkeypatch):
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: pdf(pdf_bytes("disk"))})
    with monkeypatch.context() as patched:
        patched.setattr(fullreport, "_write_pdf", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
        run(engine, web, frs)
    assert "寫入失敗" in get(engine, rid).report_error
    assert run(engine, web, frs).report_ids == [rid] and get(engine, rid).report_access == "free"


FINAL_ERRORS = ["robots.txt 不允許：u", "檔案太大（x）：u", "連結不是 PDF：u", "PDF 無法讀取（x）：u", "頁數超過上限（x）：u",
                "內部位址（x）：u", "沒有可讀文字（x）：u", "PDF 與報告不符：u", "文字過長：u", "HTTP 404：u", "HTTP 403：u",
                "連結含帳號密碼：u", "RuntimeError: x", "結果無法寫入資料庫（x）", "", None]


def test_fp28_other_failures_are_final_until_redo(engine, frs, pdf_dir):
    for i, error in enumerate(FINAL_ERRORS):
        add_report(engine, f"{SITE}/news/{i}", links=(), report_access="failed", report_error=error)
    mixed = add_report(engine, f"{SITE}/news/mixed", links=(), report_access="failed",
                       report_error="逾時（20 秒）：u；HTTP 404：v")           # one final reason is enough
    asked = add_report(engine, f"{SITE}/news/form", links=(), report_access="form_required", report_error="HTTP 503：u")
    assert run(engine, Web({}), frs).report_ids == []
    again = add_report(engine, f"{SITE}/news/again", links=(), report_access="failed",
                       report_error="逾時（20 秒）：u；HTTP 502：v；連線失敗（ConnectError）：w")
    assert run(engine, Web({}), frs).report_ids == [again]
    assert {mixed, asked} <= set(run(engine, Web({}), frs, redo=True).report_ids)


def test_fp28_the_number_of_retries_comes_from_the_settings_and_redo_starts_again(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    none = dataclasses.replace(frs, max_retries=0)
    slow = Web({PDF_URL: status(503)})
    run(engine, slow, none)
    assert run(engine, slow, none).report_ids == []
    run(engine, slow, frs)
    run(engine, slow, frs)
    assert get(engine, rid).report_retries == 2 and run(engine, slow, frs).report_ids == []
    run(engine, slow, frs, redo=True)
    assert not get(engine, rid).report_retries and run(engine, slow, frs).report_ids == [rid]


def test_fp28_asking_by_id_explains_a_report_whose_retries_are_used_up(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()], report_access="failed", report_error="HTTP 503：u", report_retries=2)
    s = run(engine, Web({}), frs, ids=[rid])
    assert s.report_ids == [] and "--redo" in s.skipped[0]


def test_fp28_a_limit_never_lets_failing_reports_block_the_others(engine, frs, pdf_dir):
    """The first three keep failing in a way that is worth a retry; the rest still get their turn first."""
    failing = [add_report(engine, f"{SITE}/news/f{i}", links=[link(f"{SITE}/files/f{i}.pdf")]) for i in range(3)]
    others = [add_report(engine, f"{SITE}/news/o{i}", links=()) for i in range(5)]
    web = Web({f"{SITE}/files/f{i}.pdf": status(503) for i in range(3)})
    done = [run(engine, web, frs, limit=3) for _ in range(6)]
    assert [s.report_ids for s in done] == [failing, others[:3], others[3:] + failing[:1],
                                            failing[1:] + failing[:1], failing[1:], []]
    assert [s.waiting for s in done] == [5, 5, 2, 0, 0, 0]


def test_fp28_reports_still_without_a_summary_come_before_the_backlog(engine, frs, pdf_dir):
    """Their summary is written after this step in the same run, so the PDF is worth most now."""
    old = add_report(engine, f"{SITE}/news/1", links=(), summary="Written from the page.", summary_basis="full_text")
    new = add_report(engine, f"{SITE}/news/2", links=())
    assert run(engine, Web({}), frs, limit=1).report_ids == [new]
    assert run(engine, Web({}), frs, limit=1).report_ids == [old]


def pipeline_run(engine, monkeypatch, settings):
    """The pipeline over everything that waits, as the weekly schedule calls it (no search result, no AI)."""
    from mir.pipeline import run_pipeline
    from tests import test_pipeline as tp

    monkeypatch.setattr("mir.pipeline.load_fullreport_settings", lambda: settings)
    s = run_pipeline(["MT-01"], all_pending=True, engine=engine, config=tp.CONFIG, search_settings=tp.SEARCH_SETTINGS,
                     search_client=tp.FakeTavily([{"results": []}]), llm_client=tp.FakeLLM([], []),
                     fetcher=fetcher(Web({})), today=tp.TODAY)
    return {x.key: x for x in s.steps}["fullreport"]


def test_fp28_one_pipeline_run_handles_at_most_max_reports_per_run(engine, frs, pdf_dir, monkeypatch):
    ids = [add_report(engine, f"{SITE}/news/{i}", links=(), status="summarized", summary="已有摘要。" * 10,
                      summary_basis="full_text", cited_numbers="[]", key_points="[]", readers="[]",
                      summary_prompt_version="summarize_v1", filtered_at=db._utcnow()) for i in range(5)]
    add_report(engine, f"{SITE}/news/slow", links=[link(f"{SITE}/files/slow.pdf")], report_access="failed",
               report_error="HTTP 503：u", status="summarized", summary="已有摘要。" * 10, summary_basis="full_text",
               cited_numbers="[]", key_points="[]", readers="[]", summary_prompt_version="summarize_v1",
               filtered_at=db._utcnow())
    two = dataclasses.replace(frs, max_reports_per_run=2)
    steps = [pipeline_run(engine, monkeypatch, two) for _ in range(4)]
    assert [x.count for x in steps] == [2, 2, 2, 0]                          # the retry is part of the third run
    assert [x.params.get("waiting") for x in steps] == [4, 2, None, None]
    assert "還有 4 篇" in steps[0].detail and "還有" not in steps[2].detail
    assert all(get(engine, rid).report_access == "unknown" for rid in ids)


def test_fp28_the_command_line_has_no_limit_of_its_own(engine, frs, pdf_dir):
    ids = [add_report(engine, f"{SITE}/news/{i}", links=()) for i in range(4)]
    s = run(engine, Web({}), dataclasses.replace(frs, max_reports_per_run=1))
    assert s.report_ids == ids and s.waiting == 0


# ======================================================================
# 3. limits
# ======================================================================

def slow_fetcher(web, clock, **changes):
    settings = dataclasses.replace(te.SETTINGS, **changes)
    return te.fetcher_for(web, clock=clock, settings=settings)


def trickle(clock, seconds: float, *, chunks: int = 10, headers=None, chunk: bytes = b"0" * 10):
    """An answer that sends a few bytes every `seconds`: no single wait is long, the whole takes forever."""
    def body():
        yield b"%PDF-1.4\n"
        for _ in range(chunks):
            clock.now += seconds
            yield chunk
    return lambda: httpx.Response(200, content=body(), headers=headers or {"content-type": "application/pdf"})


def test_fp09_a_download_that_never_ends_is_stopped_as_a_timeout(engine, frs, pdf_dir):
    clock = te.FakeClock()
    rid = add_report(engine, links=[link()])
    web = Web({PDF_URL: trickle(clock, 4)})
    run(engine, web, frs, fetch=slow_fetcher(web, clock, max_download_seconds=30))
    r = get(engine, rid)
    assert r.report_access == "failed" and r.report_error.startswith("逾時（30 秒）")
    assert 30 < clock.now < 40                                              # stopped at the limit, not at the end


def test_a_compressed_answer_that_never_yields_a_byte_is_stopped_too():
    """The text of a gzip answer can stay empty for ever; the limit looks at what arrives, not at what comes out."""
    clock = te.FakeClock()

    def endless():
        yield b"\x1f\x8b\x08\x08\x00\x00\x00\x00\x00\x03"                    # a gzip header with a file name
        while True:
            clock.now += 4
            yield b"a"                                                      # ... that never ends
            assert clock.now < 1000, "the download was not stopped"
    web = Web({PDF_URL: lambda: httpx.Response(200, content=endless(), headers={
        "content-type": "application/pdf", "content-encoding": "gzip"})})
    with pytest.raises(httpx.TimeoutException):
        slow_fetcher(web, clock, max_download_seconds=30).fetch(PDF_URL)
    assert clock.now < 60


def test_the_extract_step_calls_it_a_timeout_that_is_worth_a_retry():
    clock = te.FakeClock()
    web = Web({PAGE: trickle(clock, 4, headers={"content-type": "text/html"})})
    outcome = extract.extract_url(PAGE, slow_fetcher(web, clock, max_download_seconds=30), te.TODAY)
    assert outcome.status == db.EXTRACT_FAILED and outcome.reason == "timeout after 30s"
    assert extract.is_retryable(outcome.reason)


def test_a_download_within_the_limit_is_complete():
    clock = te.FakeClock()
    web = Web({PDF_URL: trickle(clock, 2)})
    _, body, _, _ = slow_fetcher(web, clock, max_download_seconds=30).fetch(PDF_URL)
    assert body == b"%PDF-1.4\n" + b"0" * 100


def write(tmp_path: Path, text: str, name: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_the_download_time_limit_is_a_setting_with_a_default(tmp_path):
    from tests.test_settings import EXTRACT_VALID

    assert load_extract_settings(write(tmp_path, EXTRACT_VALID, "e.toml")).max_download_seconds == 120
    given = load_extract_settings(write(tmp_path, EXTRACT_VALID + "max_download_seconds = 45\n", "e.toml"))
    assert given.max_download_seconds == 45
    for bad in ("0", "-5", '"long"', "true"):
        with pytest.raises(SettingsError, match="max_download_seconds"):
            load_extract_settings(write(tmp_path, EXTRACT_VALID + f"max_download_seconds = {bad}\n", "e.toml"))
    assert load_extract_settings().max_download_seconds == 120


@pytest.mark.parametrize("host", ["gii.tw.", "www.gii.tw.", "CN.GII.TW.", "gii.tw.."])
def test_fp06_a_trailing_dot_does_not_get_around_the_restricted_list(engine, frs, pdf_dir, host):
    assert te.SETTINGS.is_restricted(host)
    own = add_report(engine, f"https://{host}/report", links=[link()])
    linked = add_report(engine, f"{SITE}/news/2", links=[link(f"https://{host}/r.pdf")])
    web = Web({})
    run(engine, web, frs)
    assert web.requests == []
    assert get(engine, own).report_access == get(engine, linked).report_access == "paid"


def test_fp06_the_host_of_a_url_has_no_trailing_dot():
    assert extract._host("https://www.vendor.example./x") == "vendor.example"
    assert extract._host("not a url") == ""


def test_fp11_a_pdf_with_too_much_text_is_not_saved(engine, frs, pdf_dir):
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(pdf_bytes("long"))}), dataclasses.replace(frs, max_pdf_text_chars=250))
    r = get(engine, rid)
    assert r.report_access == "failed" and r.report_error == f"文字過長：{PDF_URL}"
    assert r.report_text is None and stored_files(pdf_dir) == []


NEW_SETTINGS = {"max_retries": (2, 0), "max_reports_per_run": (40, 1), "min_title_match_words": (2, 1),
                "max_pdf_text_chars": (3_000_000, 1)}


@pytest.mark.parametrize("key", NEW_SETTINGS)
def test_the_new_numbers_have_defaults_and_are_checked(tmp_path, key):
    default, lowest = NEW_SETTINGS[key]
    top = f"{key} = {{}}\n" + FULLREPORT_TOML
    assert getattr(load_fullreport_settings(write(tmp_path, FULLREPORT_TOML, "f.toml")), key) == default
    assert getattr(load_fullreport_settings(write(tmp_path, top.format(lowest), "f.toml")), key) == lowest
    assert getattr(load_fullreport_settings(), key) == default
    for bad in (lowest - 1, "2.5", '"many"', "true"):
        with pytest.raises(SettingsError, match=key):
            load_fullreport_settings(write(tmp_path, top.format(bad), "f.toml"))


@pytest.mark.parametrize("key", ["title_stop_words", "title_generic_words", "other_document_words"])
def test_the_new_word_lists_have_defaults_and_are_checked(tmp_path, key):
    project = getattr(load_fullreport_settings(), key)
    assert project and project == getattr(load_fullreport_settings(write(tmp_path, FULLREPORT_TOML, "f.toml")), key)
    given = load_fullreport_settings(write(tmp_path, f'{key} = ["Abc", "報告"]\n' + FULLREPORT_TOML, "f.toml"))
    assert getattr(given, key) == ("abc", "報告")
    for bad in ('"abc"', "[1]"):
        with pytest.raises(SettingsError, match=key):
            load_fullreport_settings(write(tmp_path, f"{key} = {bad}\n" + FULLREPORT_TOML, "f.toml"))


def test_the_project_stop_words_hold_the_words_every_report_title_has():
    words = set(load_fullreport_settings().title_stop_words)
    assert {"the", "and", "for", "with", "from", "report", "white", "paper", "whitepaper", "download", "pdf", "new",
            "報告", "白皮書"} <= words


def test_fp12_a_body_that_only_claims_to_be_a_pdf_is_refused_before_it_is_parsed(engine, frs, pdf_dir, monkeypatch):
    monkeypatch.setattr(fullreport, "parse_pdf_isolated", lambda *_: pytest.fail("must not be parsed"))
    rid = add_report(engine, links=[link()])
    body = b"\n\n" + pdf_bytes("shifted")                                    # pypdf would read it
    run(engine, Web({PDF_URL: pdf(body)}), frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and "連結不是 PDF" in r.report_error and stored_files(pdf_dir) == []


# ======================================================================
# 4. redo finds a different PDF
# ======================================================================

def summarized_from_pdf(engine, folder, data: bytes, url: str = PAGE) -> int:
    rid = add_report(engine, url, links=[link()])
    run(engine, Web({PDF_URL: pdf(data)}), fr_settings(folder))
    set_fields(engine, rid, status="summarized", summary="依全文寫的摘要。", summary_basis="report_pdf", summary_check="ok",
               report_text_used_chars=100, key_points="[]", readers="[]", cited_numbers="[]", summary_en="English")
    return rid


def test_fp28_a_different_pdf_resets_a_summary_that_was_written_from_the_old_one(engine, frs, pdf_dir, tmp_path):
    old, new = pdf_bytes("old"), pdf_bytes("new", pages=2)
    rid = summarized_from_pdf(engine, tmp_path, old)
    run(engine, Web({PDF_URL: pdf(new)}), frs, redo=True, run_id="redo")
    r = get(engine, rid)
    assert r.status == "new" and r.summary is None and r.summary_basis is None and r.summary_en is None
    assert r.report_text_used_chars is None
    assert r.pdf_sha256 == sha256(new) and r.pdf_pages == 2 and "variant new" in r.report_text
    [reset] = rows(engine, "summarize_reset", "redo")
    assert f"report_id={rid}" in reset.reason
    assert stored_files(pdf_dir) == [f"{sha256(new)}.pdf"]                   # the old file is gone
    with Session(engine) as session:                                        # the next summary run takes it
        assert [x.id for x in summarize.select_for_summary(session, ("高",))] == [rid]


def test_fp28_the_same_pdf_again_changes_no_summary(engine, frs, pdf_dir, tmp_path):
    data = pdf_bytes("same")
    rid = summarized_from_pdf(engine, tmp_path, data)
    run(engine, Web({PDF_URL: pdf(data)}), frs, redo=True, run_id="redo")
    r = get(engine, rid)
    assert r.status == "summarized" and r.summary and r.report_text_used_chars == 100
    assert rows(engine, "summarize_reset", "redo") == [] and stored_files(pdf_dir) == [f"{sha256(data)}.pdf"]


def test_fp28_a_different_pdf_leaves_a_summary_written_from_the_page(engine, frs, pdf_dir, tmp_path):
    rid = summarized_from_pdf(engine, tmp_path, pdf_bytes("old"))
    set_fields(engine, rid, summary_basis="full_text", report_text_used_chars=None)
    run(engine, Web({PDF_URL: pdf(pdf_bytes("new"))}), frs, redo=True, run_id="redo")
    assert get(engine, rid).summary and rows(engine, "summarize_reset", "redo") == []


def test_fp16_an_old_file_another_report_still_uses_is_kept(engine, frs, pdf_dir):
    old, new = pdf_bytes("shared"), pdf_bytes("new")
    first = add_report(engine, f"{SITE}/news/1", links=[link()])
    second = add_report(engine, f"{SITE}/news/2", links=[link()])
    run(engine, Web({PDF_URL: pdf(old)}), frs)
    run(engine, Web({PDF_URL: pdf(new)}), frs, redo=True, ids=[first])
    assert stored_files(pdf_dir) == sorted([f"{sha256(old)}.pdf", f"{sha256(new)}.pdf"])
    run(engine, Web({PDF_URL: pdf(new)}), frs, redo=True, ids=[second])
    assert stored_files(pdf_dir) == [f"{sha256(new)}.pdf"]


def test_fp16_an_old_file_that_cannot_be_removed_is_logged_and_the_run_goes_on(engine, frs, pdf_dir, monkeypatch):
    old, new = pdf_bytes("locked"), pdf_bytes("new")
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: pdf(old)}), frs)
    real_unlink = Path.unlink

    def unlink(self, *args, **kw):
        if self.name == f"{sha256(old)}.pdf":
            raise PermissionError(13, "in use", str(self))
        return real_unlink(self, *args, **kw)
    monkeypatch.setattr(Path, "unlink", unlink)
    run(engine, Web({PDF_URL: pdf(new)}), frs, redo=True, run_id="redo")     # must not raise
    assert get(engine, rid).pdf_sha256 == sha256(new) and get(engine, rid).report_access == "free"
    [bad] = [r for r in rows(engine, "fullreport", "redo") if r.status == "error"]
    assert f"report_id={rid}" in bad.reason and "PermissionError" in bad.error
    assert str(pdf_dir) not in f"{bad.reason} {bad.error}"                   # the folder is not written down


def test_fp27_the_file_of_a_result_that_could_not_be_stored_does_not_stay_behind(engine, frs, pdf_dir, monkeypatch):
    add_report(engine, links=[link()])
    real_store = fullreport._store

    def store(engine_, report_id, result):
        if result.pdf is not None:
            raise ValueError("refused")
        return real_store(engine_, report_id, result)
    monkeypatch.setattr(fullreport, "_store", store)
    run(engine, Web({PDF_URL: pdf(pdf_bytes("orphan"))}), frs)
    assert stored_files(pdf_dir) == []


# ======================================================================
# 5. the cost cap of one report also stops rewrites
# ======================================================================

CAP_NOTE = "超過單份費用上限，沒有重寫"
WRONG = ts.output(summary="讀者認為這份報告的實用度提高 33%，市場持續成長。" * 3)
VAGUE = ts.V3_READERS[:3] + (("主管", 3, "有助於投資決策。"),)


def cap_between(engine, first_answer: str, text: str, reads: float, settings=ts.SETTINGS):
    """Settings whose cap allows one read of `text` and a first answer, but not `reads` reads on top of it."""
    probe = fs.add(engine, title="Probe", report_text=text)
    client_ = ts.FakeClient(first_answer, first_answer)
    s = summarize.summarize_reports(ts.CONFIG, settings, engine=engine, client=client_, run_id="probe", ids=[probe])
    first_cost = s.rows[0].cost_usd / len(client_.calls)
    estimate = summarize.estimate_text_cost_usd(text, settings)
    return dataclasses.replace(settings, max_cost_usd_per_report=max(estimate, first_cost + estimate * reads))


def test_fp21_no_rewrite_when_it_would_go_over_the_cap_of_one_report(engine):
    settings = cap_between(engine, WRONG, fs.PDF_TEXT, 0.5)
    rid = fs.add(engine)
    client_ = ts.FakeClient(WRONG, ts.output())
    fs.run(engine, client_, settings)
    r = fs.get(engine, rid)
    assert len(client_.calls) == 1                                          # the first answer is kept
    assert r.summary_basis == "report_pdf" and "33%" in r.summary and r.summary_check == "needs_review"
    assert "「33」" in r.summary_check_note and CAP_NOTE in r.summary_check_note
    assert [a for a in fs.activity(engine) if a.status == "error" and CAP_NOTE in (a.error or "")
            and f"report_id={rid}" in a.reason]


def test_fp21_a_rewrite_that_fits_under_the_cap_is_made_as_before(engine):
    settings = cap_between(engine, WRONG, fs.PDF_TEXT, 1.5)
    rid = fs.add(engine)
    client_ = ts.FakeClient(WRONG, ts.output())
    fs.run(engine, client_, settings)
    assert len(client_.calls) == 2 and fs.get(engine, rid).summary_check == "ok"


def test_fp21_the_reasons_are_not_rewritten_over_the_cap_either(engine):
    settings = cap_between(engine, ts.output_v3(), fs.PDF_TEXT, 0.5, ts.SETTINGS_V3)
    rid = fs.add(engine)
    client_ = ts.FakeClient(ts.output_v3(readers=VAGUE), ts.reasons_json(("主管", "CAGR 7.2%。")))
    fs.run(engine, client_, settings)
    r = fs.get(engine, rid)
    assert len(client_.calls) == 1 and "有助於投資決策。" in r.readers
    assert r.summary_check == "needs_review" and r.summary_check_note == CAP_NOTE
    assert "有助於" in r.reader_reason_flag and CAP_NOTE in r.reader_reason_flag


def test_fp21_the_quality_check_does_not_clear_that_mark(engine):
    from mir.quality import run_quality
    from tests.test_quality import QUALITY

    settings = cap_between(engine, ts.output_v3(), fs.PDF_TEXT, 0.5, ts.SETTINGS_V3)
    rid = fs.add(engine)
    fs.run(engine, ts.FakeClient(ts.output_v3(readers=VAGUE)), settings)
    run_quality(ts.CONFIG, QUALITY, settings, engine=engine)
    r = fs.get(engine, rid)
    assert r.summary_check == "needs_review" and r.summary_check_note == CAP_NOTE


def test_fp21_a_summary_from_the_web_page_is_rewritten_whatever_the_cap(engine):
    rid = fs.add(engine, report_text=None, web=ts.SOURCE)
    client_ = ts.FakeClient(WRONG, ts.output())
    fs.run(engine, client_, dataclasses.replace(ts.SETTINGS, max_cost_usd_per_report=0.0000001))
    assert len(client_.calls) == 2 and fs.get(engine, rid).summary_check == "ok"


# ======================================================================
# 6. what the API shows, and how the file is sent
# ======================================================================

def test_fp18_an_internal_upload_is_never_called_web_intro(client, pdf_dir):
    add_api_report(client, 1, content_type="full_report", source_type="upload", url="upload://1", internal_only=True)
    add_pdf_report(client, 2, pdf_dir, source_type="upload", url="upload://2", internal_only=True)
    assert detail(client, 1)["summary_source"] is None and detail(client, 2)["summary_source"] is None
    for url in ("/api/reports", "/api/curation/reports"):
        assert [listed(client, url)[i]["summary_source"] for i in (1, 2)] == [None, None]


def test_fp26_the_evidence_is_not_shown_next_to_a_different_manual_access(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir)
    evidence = detail(client, 1)["access_evidence"]
    assert evidence.startswith("下載成功")
    assert classify(client, {"report_access": "paid"}).status_code == 200
    assert detail(client, 1)["access_evidence"] is None
    assert classify(client, {"report_access": "free"}).status_code == 200    # the same as the automatic value
    assert detail(client, 1)["access_evidence"] == evidence
    assert classify(client, {"report_access": None}).status_code == 200
    assert detail(client, 1)["access_evidence"] == evidence


def test_fp20_numbers_are_looked_up_only_in_the_part_the_summary_was_written_from(client, pdf_dir, monkeypatch):
    from mir.api import routes_reports

    seen = []
    real = routes_reports.find_source_sentence
    monkeypatch.setattr(routes_reports, "find_source_sentence",
                        lambda source, *a, **kw: seen.append(len(source)) or real(source, *a, **kw))
    late = "The market reaches USD 5.8 billion by 2030."
    text = "Body without figures. " * 100 + late
    fields = dict(report_text=text, cited_numbers="[]", summary="市場規模達 5.8 billion 美元。", key_points="[]",
                  readers="[]")
    add_pdf_report(client, 1, pdf_dir, report_text_used_chars=500, **fields)
    add_pdf_report(client, 2, pdf_dir, report_text_used_chars=len(text), **fields)
    assert detail(client, 1)["number_evidence"][0]["found"] is False and max(seen) <= 500
    assert detail(client, 2)["number_evidence"][0]["found"] is True
    # how much was read is not known: the limit of the summary step
    set_report(client, 2, report_text_used_chars=None, report_text="x" * 300_000 + " " + late)
    seen.clear()
    assert detail(client, 2)["number_evidence"][0]["found"] is False and max(seen) <= 300_000


def test_fp29_a_file_that_is_not_a_pdf_any_more_is_not_served(client, pdf_dir):
    data = add_pdf_report(client, 3, pdf_dir)
    (pdf_dir / f"{sha_of(data)}.pdf").write_bytes(b"<html>%PDF-1.4 replaced</html>")
    before = len(error_rows(client))
    r = get_pdf(client, 3)
    assert r.status_code == 404 and r.json()["code"] == "report.pdf_not_found" and b"replaced" not in r.content
    new = error_rows(client)[:len(error_rows(client)) - before]
    assert len(new) == 1 and "report_id=3" in new[0].reason


def test_fp29_an_empty_or_too_large_file_is_not_served(client, pdf_dir):
    data = add_pdf_report(client, 1, pdf_dir)
    target = pdf_dir / f"{sha_of(data)}.pdf"
    client.app.state.pdf_max_bytes = len(data)
    assert get_pdf(client, 1).status_code == 200                            # exactly at the limit
    client.app.state.pdf_max_bytes = len(data) - 1
    assert get_pdf(client, 1).status_code == 404
    client.app.state.pdf_max_bytes = None
    target.write_bytes(b"")
    assert get_pdf(client, 1).status_code == 404


def test_fp23_the_file_is_sent_in_pieces_with_the_headers_of_the_contract_only(client, pdf_dir, monkeypatch):
    from mir.api import routes_reports

    monkeypatch.setattr(routes_reports, "PDF_CHUNK_BYTES", 1000)
    data = fake_pdf("large") + b"0123456789" * 5000
    add_pdf_report(client, 1, pdf_dir, data, title="Report")
    pieces = []
    real = routes_reports._pdf_chunks

    def spy(handle, size):
        for piece in real(handle, size):
            pieces.append(len(piece))
            yield piece
    monkeypatch.setattr(routes_reports, "_pdf_chunks", spy)
    r = client.get("/api/reports/1/pdf", headers={"Range": "bytes=0-4"})
    assert r.status_code == 200 and r.content == data                       # no partial answers
    assert max(pieces) <= 1000 and sum(pieces) == len(data)
    assert r.headers["content-length"] == str(len(data))
    assert not {"etag", "last-modified", "accept-ranges", "content-range"} & set(r.headers)
    (pdf_dir / f"{sha_of(data)}.pdf").unlink()                              # the file was closed (Windows would refuse)
