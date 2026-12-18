"""Full report, part C: the child process, mir.process_report_pdf.process_report_pdf (contract section 5; the
contract is at the top of tests/test_full_report_c.py).

The function is called directly with a fake Sonnet client on a temporary SQLite file. The report is written the way
the upload route leaves it: the PDF saved, its text in reports.report_text, report_upload_status "processing", and
the summary that was written from the web page still in place.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from mir import db, llm
from tests import test_summarize as ts
from tests.full_report_c_support import no_real_child, utcnow  # noqa: F401  (fixture)
from tests.upload_support import FailingClient

RUN = "c1"
WEB_MARK, PDF_MARK, TAIL_MARK = "ZQXWEBONLYMARK", "ZQXPDFONLYMARK", "ZQXPDFTAILMARK"
CRASH_MARK = "ZQXCRASHMARK"
KEY_LIKE = "sk-" + "ant-" + "api03-" + "A" * 30            # built at run time: no key-like literal in the file
# the page that announces the report: one figure of its own (33%), none of the report's
WEB_TEXT = ("This page introduces our new white paper on industrial Ethernet switches. Fill in the form to read it. "
            f"Readers of the first edition rated it 33% more useful. {WEB_MARK} ") * 3
FILLER = "Managed switches, routers and gateways are discussed chapter by chapter without further figures. "
# the report: the figures the fake AI answer cites (ts.SOURCE), a long body, then the last sentence
PDF_TEXT = f"{ts.SOURCE} {PDF_MARK} " + FILLER * 50 + f"The appendix lists 48 vendors. {TAIL_MARK}"
SHA = "cd" * 32
LABEL_FULL = "完整報告 PDF 全文"
OLD_SUMMARY = "這是依網頁介紹寫的舊摘要：廠商推出新的白皮書，內容需填表索取。"
OLD = dict(status="summarized", summary=OLD_SUMMARY, key_points=json.dumps(["舊重點一", "舊重點二"], ensure_ascii=False),
           cited_numbers="[]", readers=json.dumps([{"reader": "PM", "score": 2, "reason": "舊理由"}], ensure_ascii=False),
           primary_reader="PM", summary_basis="full_text", summary_check="ok", summary_check_note=None,
           report_text_used_chars=None, summary_prompt_version="summarize_v1")
KEPT = tuple(OLD)                                          # the columns that make up "the previous summary"


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'frc-process.db').as_posix()}"))


def add(engine, *, title: str = "Switch market", old_summary: bool = True, **fields) -> int:
    """A Full Report right after the upload route accepted a PDF for it."""
    base = dict(url=f"https://a.com/{title.replace(' ', '-')}", title=title, source_domain="a.com",
                source_type="tavily", keyword_id="MT-01", topic_ids="MT-01", published_at=date(2026, 6, 1),
                extract_status="ok", extracted_text=WEB_TEXT, snippet="Snippet: CAGR 7.2% to 2030.",
                relevance_level="高", content_type="full_report", report_access="form_required",
                access_evidence="表單（Marketo）", form_page_url="https://a.com/get-your-copy",
                library="Public source", category="Market Trend", subcategory="IT/OT Convergence",
                pdf_sha256=SHA, pdf_bytes=4321, pdf_pages=12, pdf_source="upload", pdf_url=None,
                pdf_fetched_at=datetime(2026, 12, 15, 3, 0), report_text=PDF_TEXT, report_error=None,
                report_upload_status="processing", report_processing_started_at=utcnow())
    base.update(OLD if old_summary else dict(status="new"))
    base.update(fields)
    with Session(engine) as session, session.begin():
        report = db.Report(**base)
        session.add(report)
        session.flush()
        return report.id


def get(engine, rid: int) -> db.Report:
    with Session(engine, expire_on_commit=False) as session:
        return session.get(db.Report, rid)


def raw(engine, rid: int) -> dict:
    con = sqlite3.connect(engine.url.database)
    con.row_factory = sqlite3.Row
    try:
        return dict(con.execute("SELECT * FROM reports WHERE id = ?", (rid,)).fetchone())
    finally:
        con.close()


def process(engine, rid: int, client, settings=ts.SETTINGS, **kw) -> None:
    from mir.process_report_pdf import process_report_pdf

    result = process_report_pdf(rid, engine=engine, client=client, config=ts.CONFIG, settings=settings,
                                run_id=kw.pop("run_id", RUN), **kw)
    assert result is None


def prompt(client, call: int = 0) -> str:
    return client.calls[call]["messages"][0]["content"]


def all_rows(engine) -> list:
    return list(reversed(db.recent_activity(500, engine=engine)))


def error_rows(engine, rid: int) -> list:
    return [a for a in all_rows(engine) if a.status == "error" and f"report_id={rid}" in (a.reason or "")]


def log_text(engine) -> str:
    return "\n".join(" | ".join(str(getattr(r, c.name)) for c in r.__table__.columns) for r in all_rows(engine))


def stop_all_ai(engine) -> None:
    """Monthly cap 0 = no AI call at all (s23)."""
    with Session(engine) as session, session.begin():
        session.add(db.AppSetting(key=db.RUN_SETTINGS_KEY, value={"monthly_ai_budget_usd": 0},
                                  updated_at=datetime(2026, 12, 1)))


class CutOffClient:
    """A Sonnet client whose answer stops at the output limit (stop_reason max_tokens)."""

    def __init__(self, text: str):
        self.calls: list[dict] = []

        def create(**kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=text[:60])], model=llm.SONNET,
                                   stop_reason="max_tokens", stop_details=None,
                                   usage=SimpleNamespace(input_tokens=3000, output_tokens=16000,
                                                         cache_read_input_tokens=0, cache_creation_input_tokens=0))
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))


def patch_run_quality(monkeypatch, replacement) -> None:
    """Replace run_quality wherever the module can reach it (imported at the top, inside the function, or through
    mir.quality)."""
    import mir.process_report_pdf as module
    import mir.quality

    monkeypatch.setattr(mir.quality, "run_quality", replacement)
    if hasattr(module, "run_quality"):
        monkeypatch.setattr(module, "run_quality", replacement)


def assert_failed(engine, rid: int, before: dict) -> db.Report:
    """The upload is failed and says why; the PDF and the previous summary are exactly as they were."""
    r, after = get(engine, rid), raw(engine, rid)
    assert r.report_upload_status == "failed" and r.report_error and r.report_error.strip()
    assert len(error_rows(engine, rid)) >= 1                       # shown on the dashboard, never silent
    for name in ("pdf_sha256", "pdf_bytes", "pdf_pages", "pdf_source", "pdf_url", "pdf_fetched_at", "report_text"):
        assert after[name] == before[name], name
    assert {name: after[name] for name in KEPT} == {name: before[name] for name in KEPT}
    for name in ("library", "category", "subcategory", "relevance_level", "content_type", "report_access", "url"):
        assert after[name] == before[name], name
    return r


# ======================================================================
# FG-10: the summary is rewritten from the whole PDF
# ======================================================================

def test_fg10_the_summary_is_rewritten_from_the_pdf_text(engine):
    rid = add(engine)
    client = ts.FakeClient(ts.output())
    process(engine, rid, client)
    r = get(engine, rid)
    sent = prompt(client)
    assert PDF_MARK in sent and TAIL_MARK in sent and WEB_MARK not in sent     # the whole PDF, none of the web page
    assert LABEL_FULL in sent and "全文前" not in sent
    assert r.report_upload_status == "done" and r.report_error is None
    assert r.status == "summarized" and r.summary_basis == db.BASIS_REPORT_PDF == "report_pdf"
    assert r.summary != OLD_SUMMARY and "5.8 billion" in r.summary
    assert json.loads(r.key_points) == ["市場 2030 年達 5.8 billion 美元", "CAGR 7.2%", "2025 年出貨 1,250,000 台"]
    assert [x["reader"] for x in json.loads(r.readers)] == ["主管", "PM"]
    assert r.summary_check == "ok" and r.summary_check_note is None            # 5.8, 7.2, 2030 are only in the PDF
    assert r.report_text_used_chars == len(PDF_TEXT)
    assert len(client.calls) == 1


def test_fg10_a_report_without_an_earlier_summary_gets_one_too(engine):
    rid = add(engine, old_summary=False)
    process(engine, rid, ts.FakeClient(ts.output()))
    r = get(engine, rid)
    assert (r.report_upload_status, r.status, r.summary_basis) == ("done", "summarized", "report_pdf")
    assert r.summary and r.readers and r.key_points


def test_fg10_the_stored_texts_and_the_pdf_are_not_changed(engine):
    rid = add(engine)
    before = raw(engine, rid)
    process(engine, rid, ts.FakeClient(ts.output()))
    after = raw(engine, rid)
    for name in ("report_text", "extracted_text", "pdf_sha256", "pdf_bytes", "pdf_pages", "pdf_source", "pdf_url",
                 "pdf_fetched_at", "url", "title", "snippet", "report_processing_started_at"):
        assert after[name] == before[name], name


def test_fg11_processing_keeps_the_report_a_public_source_report(engine):
    rid = add(engine)
    with Session(engine) as session, session.begin():
        session.add(db.ReportCuration(report_id=rid, decision="adopted", user_category="Technology",
                                      skip_download=True))
    before = raw(engine, rid)
    process(engine, rid, ts.FakeClient(ts.output()))
    after = raw(engine, rid)
    for name in ("source_type", "internal_only", "library", "category", "report_access", "content_type",
                 "access_evidence", "form_page_url", "license_scope", "sharepoint_url", "upload_status",
                 "relevance_level"):
        assert after[name] == before[name], name
    assert (after["library"], after["category"]) == ("Public source", "Market Trend")
    with Session(engine) as session:
        row = session.get(db.ReportCuration, rid)
        assert (row.decision, row.user_category, row.skip_download) == ("adopted", "Technology", True)
        assert session.query(db.CurationHistory).count() == 0 and session.query(db.Report).count() == 1


@pytest.mark.parametrize("level, status", [("低", "filtered_out"), ("無關", "filtered_out"), ("中", "new"),
                                           ("低", "summarized")])
def test_fg10_the_relevance_level_does_not_matter(engine, level, status):
    if status == "summarized":
        rid = add(engine, relevance_level=level)
    else:
        rid = add(engine, old_summary=False, relevance_level=level, status=status)
    client = ts.FakeClient(ts.output())
    process(engine, rid, client)
    r = get(engine, rid)
    assert len(client.calls) == 1 and PDF_MARK in prompt(client)
    assert (r.report_upload_status, r.summary_basis, r.status) == ("done", "report_pdf", "summarized")
    assert r.relevance_level == level                              # the level itself is not rewritten


def test_fg10_the_cost_cap_of_one_report_does_not_apply_to_a_pdf_uploaded_by_hand(engine):
    from mir.summarize import estimate_input_cost_usd

    dear = dataclasses.replace(ts.SETTINGS, chars_per_token=0.001)             # part B would refuse to read it
    assert estimate_input_cost_usd(len(PDF_TEXT), dear) > dear.max_cost_usd_per_report
    rid = add(engine)
    client = ts.FakeClient(ts.output())
    process(engine, rid, client, dear)
    r = get(engine, rid)
    assert PDF_MARK in prompt(client) and WEB_MARK not in prompt(client)
    assert (r.report_upload_status, r.summary_basis, r.report_error) == ("done", "report_pdf", None)
    assert r.report_text_used_chars == len(PDF_TEXT)
    assert "沒有讀全文" not in log_text(engine)


def test_fg10_a_long_pdf_is_cut_at_the_limit_of_part_b(engine):
    short = dataclasses.replace(ts.SETTINGS, max_report_chars=1000)
    rid = add(engine)
    client = ts.FakeClient(ts.output())
    process(engine, rid, client, short)
    r = get(engine, rid)
    sent = prompt(client)
    assert f"完整報告 PDF 全文前 1000 字（全文共 {len(PDF_TEXT)} 字）" in sent
    assert PDF_TEXT[:1000] in sent and PDF_TEXT[:1001] not in sent and TAIL_MARK not in sent
    assert (r.report_upload_status, r.summary_basis, r.report_text_used_chars) == ("done", "report_pdf", 1000)
    assert r.report_text == PDF_TEXT                               # the database keeps the whole text


def test_fg10_the_numbers_are_checked_against_the_pdf_not_the_web_page(engine):
    rid = add(engine)
    web_only = ts.output(summary="讀者認為這份報告的實用度提高 33%，市場持續成長。" * 3)
    client = ts.FakeClient(web_only, web_only)                     # the rewrite repeats it
    process(engine, rid, client)
    r = get(engine, rid)
    assert r.report_upload_status == "done" and r.summary_basis == "report_pdf"       # written, and flagged
    assert r.summary_check == "needs_review" and "「33」" in r.summary_check_note
    assert len(client.calls) == 2 and all(WEB_MARK not in prompt(client, i) for i in range(2))


def test_fg10_the_english_version_of_the_old_summary_is_dropped(engine):
    rid = add(engine, summary_en="An old English summary of the web page.", summary_en_check="ok",
              key_points_en="[]", readers_en="[]")
    process(engine, rid, ts.FakeClient(ts.output()))
    r = get(engine, rid)
    assert r.report_upload_status == "done" and r.summary_en is None


def test_fg10_the_quality_checks_run_for_this_report_only(engine, monkeypatch):
    import mir.quality

    real, calls = mir.quality.run_quality, []

    def spy(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)
    patch_run_quality(monkeypatch, spy)
    other = add(engine, title="Another report", library=None, category=None, report_text=None, pdf_sha256=None,
                report_upload_status=None)
    rid = add(engine)
    before = raw(engine, other)
    process(engine, rid, ts.FakeClient(ts.output()))
    assert len(calls) == 1 and list(calls[0]["only_ids"]) == [rid]
    assert raw(engine, other) == before                            # a full quality run would have filed it
    assert get(engine, rid).report_upload_status == "done"


def test_fg10_only_this_report_is_summarized(engine):
    waiting = add(engine, title="Waiting for the weekly run", old_summary=False, report_text=None, pdf_sha256=None,
                  report_upload_status=None)
    rid = add(engine)
    client = ts.FakeClient(ts.output(), ts.output())
    process(engine, rid, client)
    assert len(client.calls) == 1
    assert (get(engine, waiting).status, get(engine, waiting).summary) == ("new", None)


# ======================================================================
# FG-23: a failure is saved on the report and nothing is lost
# ======================================================================

def test_fg23_an_ai_error_fails_the_upload_and_keeps_the_pdf_and_the_old_summary(engine):
    rid = add(engine)
    before = raw(engine, rid)
    process(engine, rid, FailingClient())                          # must not raise
    r = assert_failed(engine, rid, before)
    assert r.summary == OLD_SUMMARY and r.summary_basis == "full_text" and r.status == "summarized"


def test_fg23_an_answer_that_was_cut_off_fails_the_upload(engine):
    rid = add(engine)
    before = raw(engine, rid)
    client = CutOffClient(ts.output())
    process(engine, rid, client)
    assert_failed(engine, rid, before)
    assert len(client.calls) >= 1


def test_fg23_an_answer_that_is_not_what_was_asked_for_fails_the_upload(engine):
    rid = add(engine)
    before = raw(engine, rid)
    process(engine, rid, ts.FakeClient("not json at all", "still not json", "nor this", "nor this"))
    assert_failed(engine, rid, before)


def test_fg23_at_the_monthly_cap_the_ai_is_not_called_and_the_upload_fails(engine):
    rid = add(engine)
    stop_all_ai(engine)
    before = raw(engine, rid)
    client = ts.FakeClient(ts.output())
    process(engine, rid, client)
    r = assert_failed(engine, rid, before)
    assert client.calls == [] and "上限" in r.report_error


def test_fg23_an_unexpected_exception_fails_the_upload_and_is_never_raised(engine, monkeypatch):
    import mir.summarize

    def broken(*_args, **_kwargs):                                 # before the new summary is saved
        raise RuntimeError(f"the summary step fell over {CRASH_MARK}")
    monkeypatch.setattr(mir.summarize, "write_summary_from_pdf", broken)
    rid = add(engine)
    process(engine, rid, ts.FakeClient(ts.output()))               # must not raise
    r = get(engine, rid)
    assert r.report_upload_status == "failed" and CRASH_MARK in r.report_error
    assert len(error_rows(engine, rid)) >= 1
    assert (r.pdf_sha256, r.report_text) == (SHA, PDF_TEXT)


def test_fg23_a_failure_without_an_earlier_summary_leaves_no_half_summary(engine):
    rid = add(engine, old_summary=False)
    process(engine, rid, FailingClient())
    r = get(engine, rid)
    assert r.report_upload_status == "failed" and r.report_error
    assert (r.summary, r.summary_basis, r.report_text_used_chars) == (None, None, None)
    assert r.status != "summarized" and r.pdf_sha256 == SHA


def test_fg23_a_key_in_the_reason_is_masked(engine):
    rid = add(engine)
    process(engine, rid, FailingClient(f"request failed with key {KEY_LIKE}"))
    r = get(engine, rid)
    assert r.report_upload_status == "failed" and r.report_error
    assert KEY_LIKE not in r.report_error and KEY_LIKE not in log_text(engine)


@pytest.mark.parametrize("text", [None, "", "   \n\t"])
def test_fg23_a_report_without_pdf_text_fails_and_the_ai_is_not_asked(engine, text):
    rid = add(engine, report_text=text)
    client = ts.FakeClient(ts.output())
    process(engine, rid, client)
    r = get(engine, rid)
    assert r.report_upload_status == "failed" and r.report_error
    assert client.calls == [] and r.summary == OLD_SUMMARY and r.summary_basis == "full_text"
    assert len(error_rows(engine, rid)) >= 1


def test_fg23_a_report_number_that_does_not_exist_is_recorded_and_never_raised(engine):
    rid = add(engine)
    client = ts.FakeClient(ts.output())
    process(engine, 999, client)
    assert client.calls == [] and len(error_rows(engine, 999)) >= 1
    assert get(engine, rid).report_upload_status == "processing"   # the other report is not touched


def test_fg23_a_failed_upload_can_be_processed_again(engine):
    """The client uploads once more (or the same file again): the route sets "processing" and starts the child."""
    rid = add(engine)
    process(engine, rid, FailingClient())
    assert get(engine, rid).report_upload_status == "failed"
    with Session(engine) as session, session.begin():
        report = session.get(db.Report, rid)
        report.report_upload_status, report.report_error = "processing", None
    process(engine, rid, ts.FakeClient(ts.output()))
    r = get(engine, rid)
    assert (r.report_upload_status, r.report_error, r.summary_basis) == ("done", None, "report_pdf")


def test_fg23_processing_twice_gives_the_same_result(engine):
    rid = add(engine)
    process(engine, rid, ts.FakeClient(ts.output()))
    with Session(engine) as session, session.begin():              # the same file uploaded again
        session.get(db.Report, rid).report_upload_status = "processing"
    process(engine, rid, ts.FakeClient(ts.output()))
    r = get(engine, rid)
    assert (r.report_upload_status, r.summary_basis, r.status) == ("done", "report_pdf", "summarized")
    assert r.report_text_used_chars == len(PDF_TEXT)
