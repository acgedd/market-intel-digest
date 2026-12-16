"""Full report, part B, second round of review fixes ([R2] in the contract at the top of tests/test_full_report_b.py):
which links, buttons and PDFs count. Everything about a page goes from its HTML through the step to the stored
report, with the project's own config/fullreport.toml.

1. Is this PDF the report: documents that must not be taken for it, and reports that must be.
2. Which links and buttons offer the report, and what asks for personal data.
3. An outage stays worth another try.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from mir import db, extract, fullreport
from mir.settings import SUMMARIZE_SETTINGS_PATH, SettingsError, load_fullreport_settings, load_summarize_settings
from tests.full_report_b_support import (FULLREPORT_TOML, PDF_URL, Web, add_report, article, fetcher, form, get, link,
                                         make_engine, page, pdf, pdf_bytes, pdf_dir, run, status,  # noqa: F401
                                         stored_files)

SITE = "https://vendor.example"
NOT_THE_REPORT = "PDF 與報告不符"
FILLER = "Chapter one describes the general setup in plain words for every reader of this document. " * 4


@pytest.fixture
def engine(tmp_path):
    return make_engine(tmp_path)


@pytest.fixture(scope="module")
def project():
    return load_fullreport_settings()


def fake_parser(monkeypatch, text: str, title: str | None = None) -> None:
    """The text of the PDF as given (the tiny PDFs of these tests cannot hold Chinese)."""
    monkeypatch.setattr(fullreport, "parse_pdf_isolated", lambda body, url, settings: extract.Outcome(
        db.EXTRACT_OK, text=text, title=title, final_url=url, content_type="pdf", pages=3))


def through(engine, settings, monkeypatch, *, title, html, files, url=f"{SITE}/resources/report", publisher=None,
            text="", pdf_title=None):
    """One report whose page has never been looked at: page HTML in, stored report out."""
    fake_parser(monkeypatch, text + " " + FILLER if text.isascii() else text + "。內容" * 100, pdf_title)
    rid = add_report(engine, url, title=title, publisher=publisher, links=None)
    web = Web({url: page(article(html, title=title))} | {f: pdf(pdf_bytes(f)) for f in files})
    run(engine, web, settings)
    return get(engine, rid), web


# ======================================================================
# 1. is this PDF the report
# ======================================================================

FORTINET = "2026 State of OT Cybersecurity Report | Fortinet"
WRONG = {
    "vendor brief": (FORTINET, "https://www.fortinet.com", "Fortinet", "/files/sb-sd-wan.pdf",
                     "Secure SD-WAN for branches", "Fortinet Secure SD-WAN solution brief. Copyright 2026 Fortinet"),
    "vendor brief, host unknown": (FORTINET, SITE, None, "/files/sb-sd-wan.pdf", "Secure SD-WAN for branches",
                                   "Fortinet Secure SD-WAN solution brief. Copyright 2026 Fortinet"),
    "customer story": ("OT Cybersecurity Report | Rockwell Automation", "https://www.rockwellautomation.com",
                       "Rockwell Automation", "/files/brewery.pdf", "Read more",
                       "Rockwell Automation helps a brewery reduce its energy use"),
    "press kit": ("Industrial Ethernet Switch Report | Moxa", "https://www.moxa.com", "Moxa", "/files/about-moxa.pdf",
                  "About us", "Moxa press kit. Moxa, industrial networking since 1987"),
    "company profile": ("2026 製造業資安趨勢白皮書", SITE, None, "/files/company-profile.pdf", "公司簡介",
                        "本公司服務全球製造業客戶超過三十年，提供自動化設備"),
    "company profile, general title": ("2026 全球市場趨勢報告", SITE, None, "/files/company.pdf", "公司簡介",
                                       "公司簡介：布局全球市場，據點遍及三十國"),
    "any file of the site": ("Resources | Moxa", "https://www.moxa.com", "Moxa", "/files/eds-4008.pdf", "Moxa resources",
                             "Moxa resources for partners"),
    "cited reference": ("Cyber security of OT networks: A tutorial, survey of attacks and overview of current ...",
                        "https://arxiv.org", "arXiv.org", "/ref/stuxnet_FEP_22Dec2010.pdf", "Link",
                        "Stuxnet 0.5 and the attacks on current networks: a security analysis"),
    "another year": ("2026 State of OT Cybersecurity Report", SITE, None, "/files/state-of-ot-cybersecurity-2024.pdf",
                     "Last edition", "State of OT cybersecurity 2024"),
    "words in another sense": ("Operational Technology Report", SITE, None, "/files/legal.pdf", "Legal",
                               "Use of information technology for operational purposes"),
    "general title in passing": ("2025 Annual Report", SITE, None, "/files/products.pdf", "Products",
                                 "Products and services. " * 20 + "See also our 2025 Annual Report."),
    "no title": ("", SITE, None, "/files/anything.pdf", "Open", "Anything at all"),
}


@pytest.mark.parametrize("case", WRONG)
def test_fp01_another_document_is_never_taken_for_the_report(engine, project, pdf_dir, monkeypatch, case):
    title, host, publisher, path, link_text, text = WRONG[case]
    r, web = through(engine, project, monkeypatch, title=title, url=f"{host}/resources/report", publisher=publisher,
                     html=f'<p><a href="{path}">{link_text}</a></p>', files=[host + path], text=text)
    assert r.report_access == "failed" and NOT_THE_REPORT in r.report_error, (r.report_access, r.access_evidence)
    assert host + path in web.fetched()                    # it was looked at, and refused for what it is
    assert r.report_text is None and stored_files(pdf_dir) == []


RIGHT = {
    "survey with its site name": ("SME CRA Survey Report | ENISA", "https://www.enisa.europa.eu", "ENISA",
                                  "/files/SME CRA survey report.pdf", "", "SME survey results on the CRA"),
    "only the text says it": ("A Unified Approach to OT Cybersecurity: ISA/IEC 62443 Position Paper | OT Cyber Coalition",
                              "https://www.otcybercoalition.org", "OT Cyber Coalition", "/_files/ugd/f4142c_f64af5ef.pdf",
                              "READ HERE", "A unified approach to OT cybersecurity. ISA/IEC 62443. Position paper"),
    "words spread over the text": ("NIS2 white paper, guide to the EU directive | Valuemate", "https://valuemate.com",
                                   "Valuemate", "/wp-content/valuemate-wp-nis2-en.pdf", "Download the PDF",
                                   "What NIS2 means: the new EU rules. The directive applies to medium companies"),
    "file name is part of the title": ("Design Zone for Manufacturing - Water Utilities Cisco Reference Guide - Cisco",
                                       "https://www.cisco.com", "Cisco",
                                       "/c/dam/docs/water-utilities-cisco-reference-guide.pdf", "PDF",
                                       "Water utilities. Last updated in March"),
    "english file of a chinese title": ("2026 OT 資安現況報告：製造業成為頭號攻擊目標", SITE, None,
                                        "/files/2026-state-of-ot-security.pdf", "PDF",
                                        "State of OT security 2026. Operational technology in manufacturing"),
    "only file behind a chinese download link": ("趨勢科技發布工控資安報告", SITE, None, "/files/ics-cyber.pdf", "下載報告",
                                                 "Trend Micro on ICS and OT cybersecurity, the yearly view"),
    "short terms": ("5G and AI in OT: 2026 report", SITE, None, "/files/5g-ai-ot.pdf", "Open", "How factories use them"),
    "general title on the cover": ("2026 Global Industry Outlook", SITE, None, "/files/gio26.pdf", "Open",
                                   "2026 Global Industry Outlook. Executive summary"),
    "privacy policy in the link text": ("The State of Industrial Security Report", SITE, None,
                                        "/files/state-of-industrial-security.pdf",
                                        "Get the paper. See our privacy policy", "Industrial security in numbers"),
    "chinese title in the link": ("2026 工業網路資安白皮書", SITE, None, "/files/wp01.pdf", "工業網路資安白皮書（PDF）",
                                  "工業網路資安的三個重點"),
    "chinese title on the cover": ("2026 製造業資安趨勢白皮書", SITE, None, "/files/wp02.pdf", "開啟",
                                   "2026 製 造 業 資 安 趨 勢\n白皮書 第一章"),
    "written apart": ("2026 State of OT Cybersecurity Report", SITE, None, "/files/state-of-ot-cyber-security-2026.pdf",
                      "Open", "The state of cyber security in OT"),
}


@pytest.mark.parametrize("case", RIGHT)
def test_fp01_the_report_itself_is_recognised(engine, project, pdf_dir, monkeypatch, case):
    title, host, publisher, path, link_text, text = RIGHT[case]
    newsletter = '<form action="/news"><input type="email" name="email"><button>Subscribe</button></form>'
    r, _ = through(engine, project, monkeypatch, title=title, url=f"{host}/resources/report", publisher=publisher,
                   html=f'<p><a href="{path}">{link_text}</a></p>{newsletter}', text=text,
                   files=[host + path, (host + path).replace(" ", "%20")])
    assert r.report_access == "free", (r.report_access, r.report_error, r.access_evidence)
    assert len(stored_files(pdf_dir)) == 1


GATE = '<form id="mktoForm_1"><input type="email" name="email"></form><button>Download the report</button>'


def test_fp05_the_free_pdfs_of_a_gated_page_are_not_taken_from_their_text_alone(engine, project, pdf_dir, monkeypatch):
    """A related paper of the same vendor talks about the same things; on a page with a form that is no evidence."""
    html, files = '<p><a href="/files/x1.pdf">Related</a></p>', [f"{SITE}/files/x1.pdf"]
    title, text = "Harbour crane automation sensors report", "Sensors, automation, crane and harbour basics"
    open_page, _ = through(engine, project, monkeypatch, title=title, html=html, files=files, text=text, url=f"{SITE}/a")
    gated, _ = through(engine, project, monkeypatch, title=title, html=html + GATE, files=files, text=text,
                       url=f"{SITE}/b")
    assert open_page.report_access == "free"
    assert gated.report_access == "form_required" and NOT_THE_REPORT in gated.report_error and gated.pdf_sha256 is None


def test_fp01_the_only_file_rule_needs_one_file_on_the_same_site(engine, project, pdf_dir, monkeypatch):
    title, text = "趨勢科技發布工控資安報告", "Trend Micro on ICS and OT cybersecurity, the yearly view"
    two = '<a href="/files/a.pdf">下載報告</a> <a href="/files/b.pdf">下載簡報</a>'
    r, _ = through(engine, project, monkeypatch, title=title, html=two, text=text, url=f"{SITE}/two",
                   files=[f"{SITE}/files/a.pdf", f"{SITE}/files/b.pdf"])
    assert r.report_access == "failed" and r.pdf_sha256 is None
    away = "https://elsewhere.example/a.pdf"
    r, _ = through(engine, project, monkeypatch, title=title, html=f'<a href="{away}">下載報告</a>', text=text,
                   url=f"{SITE}/away", files=[away])
    assert r.report_access == "failed"
    cdn = "https://cdn.vendor.example/a.pdf"
    r, _ = through(engine, project, monkeypatch, title=title, html=f'<a href="{cdn}">下載報告</a>', text=text,
                   url="https://www.vendor.example/cdn", files=[cdn])
    assert r.report_access == "free"


def test_fp01_two_sites_under_one_country_suffix_are_not_the_same_site():
    from mir.title_match import same_site

    assert same_site("www.a.com.tw", "files.a.com.tw") and same_site("a.example", "cdn.a.example")
    assert not same_site("a.com.tw", "b.com.tw") and not same_site("a.co.uk", "b.co.uk")
    assert not same_site("a.example", "b.example") and not same_site("", "")


def test_fp02_the_own_address_is_compared_without_fragments(engine, project, pdf_dir):
    own = f"{SITE}/files/doc-4711.pdf"
    first = add_report(engine, own + "#page=2", title="Quantum radar for harbours", links=[link(own, text="")])
    other = add_report(engine, own + "?v=2", title="Quantum radar for harbours", links=[link(own + "?v=2#top", text="")])
    answer = pdf(pdf_bytes("own"))
    run(engine, Web({own: answer, own + "?v=2": answer, own + "?v=2#top": answer}), project)
    assert get(engine, first).report_access == "free" and get(engine, other).report_access == "free"


# ======================================================================
# 2. which links and buttons offer the report
# ======================================================================

def links_of(html: str, settings, title: str | None = None) -> list[str]:
    body = f"<html><body>{html}</body></html>".encode()
    return [x["url"] for x in extract.find_report_links(body, f"{SITE}/news/report", settings, title=title)]


def test_fp03_link_words_start_at_the_beginning_of_a_word(project):
    assert links_of('<a href="/a">Facebook</a><a href="/b">Notebooks</a>', project) == []
    assert links_of('<a href="/a">Downloads</a><a href="/b">Our ebooks</a><a href="/c">免費下載區</a>', project) == [
        f"{SITE}/a", f"{SITE}/b", f"{SITE}/c"]
    buttons = b"<html><body><button>Share on Facebook</button><button>Our eBook</button></body></html>"
    assert extract.detect_form(buttons, project)["cta"] == ["Our eBook"]


@pytest.mark.parametrize("host", ["www.facebook.com", "x.com", "twitter.com", "tw.linkedin.com", "youtu.be",
                                  "social-plugins.line.me", "t.me", "www.threads.net"])
def test_fp03_a_social_site_is_never_a_candidate(project, host):
    html = f'<a href="https://{host}/share">Download the report</a><a href="https://{host}/r.pdf">PDF</a>'
    assert links_of(html, project) == []
    assert len(links_of(html, dataclasses.replace(project, ignored_link_hosts=()))) == 2


def test_fp03_a_share_link_costs_no_connection(engine, project, pdf_dir, monkeypatch):
    html = '<a href="https://www.facebook.com/sharer">Facebook</a><p>Text</p>'
    r, web = through(engine, project, monkeypatch, title="OT security report", html=html, files=[])
    assert r.report_access == "unknown" and web.hosts() == {"vendor.example"} and len(web.fetched()) == 1


WANTED, OTHER = '<a href="/files/report.pdf">The report</a>', '<a href="/files/legal.pdf">Legal</a>'


@pytest.mark.parametrize("html, expected", [
    (f"<header>{OTHER}<main>{WANTED}</main>", ["report"]),                               # <header> never closed
    (f"<main><article><header><h1>T</h1>{WANTED}</header></article></main><footer>{OTHER}</footer>", ["report"]),
    (f"<article><p>x</p><footer>{WANTED}</footer></article>", ["report"]),
    (f'<div role="banner">{OTHER}<div role="main">{WANTED}</div></div>', ["report"]),
    (f"<main><nav>{OTHER}</nav>{WANTED}</main>", ["report"]),                              # a menu is always frame
    (f"<nav>{OTHER}<main>{WANTED}</main></nav>", ["report"]),
    (f"<main><nav><header>{OTHER}</header></nav></main>", []),
    (f"<header>{OTHER}</header><footer>{OTHER}</footer>", []),
    (f"<header>{OTHER}</header><p>{WANTED}</p>", ["report"]),
])
def test_fp01_the_nearest_frame_or_content_element_decides(project, html, expected):
    assert links_of(html, project) == [f"{SITE}/files/{name}.pdf" for name in expected]


@pytest.mark.parametrize("words", ["Read the Report", "Read the full report", "See the full report", "Get the report",
                                   "Access the report", "View the report", "Get access", "完整報告", "取得報告", "閱讀報告",
                                   "索取報告"])
def test_fp03_more_ways_to_offer_the_report(project, words):
    assert links_of(f'<a href="/go">{words}</a>', project) == [f"{SITE}/go"]


def test_fp05_a_button_that_jumps_to_the_form_asks_for_personal_data(engine, project, pdf_dir, monkeypatch):
    fields = "".join(f'<input name="{n}">' for n in ("first_name", "last_name", "organization", "job_title"))
    html = f'<a href="#form">Read the Report</a><form id="form"><input type="email" name="email">{fields}</form>'
    r, web = through(engine, project, monkeypatch, title="Ransomware in manufacturing", html=html, files=[])
    assert r.report_access == "form_required" and "Read the Report" in r.access_evidence
    assert web.methods() == {"GET"} and "job_title" in json.loads(r.form_fields)["fields"]


LAND = f"{SITE}/lp/ot"


@pytest.mark.parametrize("script, access", [
    ("<script>mktoForm.load(1234);</script>", "form_required"),
    ("<script>hbspt.forms.create({});</script>", "form_required"),
    ("<script>munchkin.init('1');</script>", "unknown"),
    ("<script>pardot.track();</script>", "unknown"),
    ("<script>eloqua.track();</script>", "unknown"),
    ("<p>nothing</p>", "unknown"),
])
def test_fp05_the_form_script_of_a_landing_page_is_enough_a_tracker_is_not(engine, project, pdf_dir, script, access):
    rid = add_report(engine, links=[link(LAND, "page", text="Download the White Paper")])
    run(engine, Web({LAND: page(article(script))}), project)
    assert get(engine, rid).report_access == access
    other = add_report(engine, f"{SITE}/news/2", links=[link(LAND, "page", text="")])
    run(engine, Web({LAND: page(article(script))}), project)
    assert get(engine, other).report_access == "unknown"           # nobody promised a report there


@pytest.mark.parametrize("anchor", [
    '<a href="/get">Download Sample PDF</a>', '<a href="/get">Download brochure</a>', '<a href="/files/x.pdf">Free sample</a>',
    '<a href="/request-sample/ot">Download now</a>', '<a href="/files/ot-flyer.pdf">PDF</a>', '<a href="/get">下載試閱</a>',
    '<a href="/files/press-kit.pdf">Open</a>', '<a href="/get">Download the table of contents</a>',
])
def test_fp03_samples_and_brochures_are_not_a_way_to_the_report(project, anchor):
    assert links_of(anchor, project) == []


def test_fp03_unless_the_title_has_the_word(project):
    html = '<a href="/files/sample-preparation.pdf">Open</a><a href="/get">Download the sample study</a>'
    assert links_of(html, project, title="Sample preparation in food plants") == [
        f"{SITE}/files/sample-preparation.pdf", f"{SITE}/get"]
    assert links_of('<a href="/files/resampled.pdf">Open</a>', project) == [f"{SITE}/files/resampled.pdf"]   # whole words


def test_fp05_the_shop_page_of_a_market_report_does_not_ask_for_personal_data(engine, project, pdf_dir, monkeypatch):
    html = ('<form><input type="email" name="email"></form><button>Request sample</button><button>Download Sample PDF</button>'
            '<a href="/request-sample">Download Sample PDF</a>')
    r, web = through(engine, project, monkeypatch, title="Industrial Ethernet Market", html=html, files=[])
    assert r.report_access == "unknown" and len(web.fetched()) == 1


def test_fp03_a_landing_page_that_turns_out_to_offer_a_sample_is_ignored(engine, project, pdf_dir):
    moved = f"{SITE}/request-sample/ot"
    rid = add_report(engine, links=[link(LAND, "page", text="Download the report")], title="OT security report")
    run(engine, Web({LAND: lambda: httpx.Response(302, headers={"location": moved}),
                     moved: page(article('<form><input type="email" name="email"></form>'))}), project)
    assert get(engine, rid).report_access == "unknown"


def test_fp01_the_extract_step_knows_the_title_of_the_page(engine):
    url = f"{SITE}/news/x"
    rid = add_report(engine, url, links=None, extract_status=None, extracted_text=None, final_url=None, title=None)
    html = article('<a href="/files/sample-preparation.pdf">Open</a><a href="/files/brochure.pdf">Download</a>',
                   title="Sample preparation in food plants")
    extract.run_extract(engine=engine, fetcher=fetcher(Web({url: page(html)})), today=date(2026, 12, 15), run_id="x")
    assert [x["url"] for x in json.loads(get(engine, rid).report_links)] == [f"{SITE}/files/sample-preparation.pdf"]


SURVEY = "Sygnia Released the 2026 CISO Survey: The State of Incident Response Readiness"
CRYPTO, BRIEF = f"{SITE}/up/Security-in-Crypto-2026-2.pdf", f"{SITE}/up/IR_Solution-Brief_Aug-2025.pdf"
DATASHEET, SURVEY_PAGE = f"{SITE}/up/retainer.pdf", f"{SITE}/guides-and-tools/ciso-survey-2026/"
SURVEY_HTML = (f'<a href="{CRYPTO}">Guides and tools The Crypto Threat Environment</a>'
               f'<a href="{BRIEF}">Incident Response and Retainer</a>'
               f'<a href="{DATASHEET}">Datasheet Incident Response and Retainer</a>'
               + "".join(f'<a href="{SITE}/up/unrelated-{i}.pdf">Guide {i}</a>' for i in range(8))
               + f'<a href="{SURVEY_PAGE}">Download the 2026 CISO Survey</a>')


def test_fp03_the_link_that_names_the_report_is_kept_and_tried_before_unrelated_files(engine, project, pdf_dir,
                                                                                     monkeypatch):
    report_file = f"{SITE}/up/ciso-survey-2026.pdf"
    fake_parser(monkeypatch, "The 2026 CISO survey. The state of incident response readiness. " + FILLER)
    rid = add_report(engine, f"{SITE}/news/ciso", title=SURVEY, publisher="Sygnia", links=None)
    web = Web({f"{SITE}/news/ciso": page(article(SURVEY_HTML, title=SURVEY)), report_file: pdf(pdf_bytes("survey")),
               SURVEY_PAGE: page(article(f'<a href="/up/other.pdf">Other</a><a href="{report_file}">PDF</a>'))})
    run(engine, web, project)
    r = get(engine, rid)
    assert web.fetched() == [f"{SITE}/news/ciso", SURVEY_PAGE, report_file]
    assert r.report_access == "free" and r.pdf_url == report_file
    stored = json.loads(r.report_links)
    assert len(stored) == 5 and stored[0]["url"] == SURVEY_PAGE
    assert not {BRIEF, DATASHEET} & {x["url"] for x in stored}              # a brief and a datasheet, as named


def test_fp03_links_stored_in_the_old_order_are_sorted_when_they_are_tried(engine, project, pdf_dir):
    old = [link(f"{SITE}/up/unrelated-{i}.pdf", text=f"Guide {i}") for i in range(4)]
    rid = add_report(engine, title=SURVEY, links=[link(CRYPTO, text="The Crypto Threat Environment"), *old[:3],
                                                  link(SURVEY_PAGE, "page", text="Download the 2026 CISO Survey")])
    web = Web({SURVEY_PAGE: page(article('<form><input type="email" name="email"></form>'))})
    run(engine, web, project)
    assert web.fetched() == [SURVEY_PAGE, CRYPTO, old[0]["url"]]
    assert get(engine, rid).report_access == "form_required"


def test_fp04_links_that_match_equally_keep_the_old_order(project):
    html = ('<a href="/p1">Download one</a><a href="/a.pdf">A</a><a href="/p2">Download two</a><a href="/b.pdf">B</a>')
    for title in (None, "", "White paper", SURVEY):
        assert links_of(html, project, title=title) == [f"{SITE}/{x}" for x in ("a.pdf", "b.pdf", "p1", "p2")]


def write(tmp_path: Path, text: str, name: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_the_new_fullreport_settings_have_defaults_and_are_checked(tmp_path, project):
    old = load_fullreport_settings(write(tmp_path, FULLREPORT_TOML, "f.toml"))
    assert old.min_title_match_share == project.min_title_match_share == 0.6
    assert old.tracker_markers == project.tracker_markers == ("munchkin", "pardot", "eloqua")
    assert old.ignored_link_hosts == project.ignored_link_hosts and "facebook.com" in old.ignored_link_hosts
    assert {"sample", "flyer", "press kit", "presskit", "case study", "table of contents", "樣本", "試閱", "目錄"} <= set(
        project.other_document_words) == set(old.other_document_words)
    for bad in ("min_title_match_share = 0", "min_title_match_share = 1.5", 'min_title_match_share = "x"',
                'ignored_link_hosts = ["https://x.com/a"]', "tracker_markers = [1]"):
        with pytest.raises(SettingsError, match=bad.split(" ")[0]):
            load_fullreport_settings(write(tmp_path, bad + "\n" + FULLREPORT_TOML, "f.toml"))


def test_the_new_summary_settings_have_defaults_and_are_checked(tmp_path):
    from tests.test_full_report_b import summarize_toml_without_table

    s = load_summarize_settings()
    assert (s.max_full_text_upgrades_per_run, s.max_full_text_tries) == (5, 2)
    assert "max_full_text_upgrades_per_run" in SUMMARIZE_SETTINGS_PATH.read_text(encoding="utf-8")
    old = load_summarize_settings(write(tmp_path, summarize_toml_without_table(), "s.toml"))
    assert (old.max_full_text_upgrades_per_run, old.max_full_text_tries) == (5, 2)
    table = summarize_toml_without_table().rstrip("\n") + "\n\n[full_report]\n"
    assert load_summarize_settings(write(tmp_path, table + "max_full_text_upgrades_per_run = 0\n",
                                         "s.toml")).max_full_text_upgrades_per_run == 0
    for bad in ("max_full_text_upgrades_per_run = -1", "max_full_text_tries = 0", 'max_full_text_tries = "x"'):
        with pytest.raises(SettingsError, match=bad.split(" ")[0]):
            load_summarize_settings(write(tmp_path, table + bad + "\n", "s.toml"))


# ======================================================================
# 3. an outage stays worth another try
# ======================================================================

class BrokenRobots(Web):
    """A site whose robots.txt answers with `robots_answer` until it is set to None."""
    robots_answer = None

    def handler(self, request):
        if request.url.path == "/robots.txt" and self.robots_answer is not None:
            self.requests.append(request)
            if isinstance(self.robots_answer, Exception):
                raise self.robots_answer
            return httpx.Response(self.robots_answer)
        return super().handler(request)


@pytest.mark.parametrize("answer, reason", [(503, "HTTP 503（robots.txt）"), (500, "HTTP 500（robots.txt）"),
                                            (httpx.ReadTimeout("slow"), "逾時"), (httpx.ConnectError("down"), "連線失敗")])
def test_fp08_a_robots_file_that_cannot_be_read_is_an_outage_not_a_refusal(engine, project, pdf_dir, answer, reason):
    rid = add_report(engine, links=[link()])
    web = BrokenRobots({PDF_URL: pdf(pdf_bytes("later"))})
    web.robots_answer = answer
    run(engine, web, project)
    r = get(engine, rid)
    assert r.report_access == "failed" and r.report_error.startswith(reason) and "不允許" not in r.report_error
    assert PDF_URL in r.report_error and web.fetched() == []
    web.robots_answer = None
    assert run(engine, web, project).report_ids == [rid] and get(engine, rid).report_access == "free"


def test_fp28_one_transient_reason_is_enough_for_another_try(engine, project, pdf_dir):
    gone = f"{SITE}/files/gone.pdf"
    mixed = add_report(engine, f"{SITE}/news/1", links=[link(), link(gone)])
    asked = add_report(engine, f"{SITE}/news/2", links=[link()], form_fields=form())
    paid = add_report(engine, f"{SITE}/news/3", links=(), report_access="paid", report_error="HTTP 503：u")
    web = Web({PDF_URL: status(503)})
    run(engine, web, project)
    assert get(engine, mixed).report_access == "failed" and get(engine, asked).report_access == "form_required"
    web.routes[PDF_URL] = pdf(pdf_bytes("back"))
    assert run(engine, web, project).report_ids == [mixed, asked]
    assert get(engine, mixed).report_access == get(engine, asked).report_access == "free"
    assert get(engine, paid).report_access == "paid" and get(engine, asked).report_retries == 1


def test_fp28_a_form_page_that_keeps_timing_out_stops_after_the_retries(engine, project, pdf_dir):
    rid = add_report(engine, links=[link()], form_fields=form())
    web = Web({PDF_URL: status(503)})
    assert [run(engine, web, project).report_ids for _ in range(4)] == [[rid], [rid], [rid], []]
