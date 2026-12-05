"""s20 upload, module level: text extraction, background processing, export, newsletter, fake-AI guard.

Written before the code (AI x BDD). test_uNN_... maps to U-NN in docs/features/s20_upload.feature.
`mir.upload` is imported inside the tests so the rest of the suite still collects before it exists.

Names this file relies on (the developer must provide them):
  mir.upload.extract_text(data: bytes, ext: str) -> str            ext like ".pptx" (lower case, with dot)
  mir.upload.process_upload(report_id, *, engine, client, config=None) -> None   never raises
  app.state.upload_runner(report_id: int) -> None                  replaceable; real one starts the subprocess
  llm.get_client() raises llm.LLMError when MIR_FAKE_AI=1 but the safety conditions are not met
"""

from __future__ import annotations

import csv
import io
import os
import tempfile
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from mir import db, llm, newsletter, quality, summarize
from tests.test_curate_api import CSRF, add_report, export_zip, zip_texts
from tests.test_pipeline import CONFIG, SUMMARY, FakeLLM, verdict
from tests.upload_support import (  # noqa: F401  (fixtures are used by name)
    FULLTEXT_MARK, LONG_TEXT, FailingClient, Recorder, account, activity_text, ai_ready, all_reports, client,
    make_client, make_docx, make_pdf, make_pptx, make_xlsx, mir_db, ok_pdf, post)

NOTE_NUMBERS = "CAGR 7.2% through 2031"
TABLE_NUMBERS = "Market size 4.2 billion USD in 2026"


def extract(data: bytes, ext: str) -> str:
    from mir import upload
    return upload.extract_text(data, ext)


def summary_citing(*pairs: tuple[str, str]) -> summarize.SummaryOutput:
    return summarize.SummaryOutput(
        summary="報告指出市場持續成長，相關數字都來自上傳檔案的表格與備忘稿。",
        key_points=["市場成長", "表格數字", "備忘稿數字"],
        cited_numbers=[summarize.CitedNumber(number=n, quote=q) for n, q in pairs],
        readers=[summarize.ReaderPick(reader="研發", reason="需要這些數字做規劃")])


# ---------- U-02 text extraction ----------

def test_u02_pptx_table_and_notes_numbers_are_read():
    data = make_pptx("Overview slide with plain words only.", table=[["Item", "Value"], ["Size", TABLE_NUMBERS]],
                     notes=NOTE_NUMBERS)
    text = extract(data, ".pptx")
    assert TABLE_NUMBERS in text and NOTE_NUMBERS in text and "Slide title" in text
    out = summary_citing(("4.2 billion", TABLE_NUMBERS), ("7.2%", NOTE_NUMBERS))
    assert summarize.check_numbers(out, text) == []                         # both numbers are found in the source
    wrong = summary_citing(("99.9%", "Uptime 99.9% guaranteed"))
    assert summarize.check_numbers(wrong, text) != []                       # the check still catches made-up numbers


def test_u02_docx_body_table_header_footer_are_read():
    data = make_docx("Body paragraph FIRSTBODY.", table=[["Segment", "Share"], ["Switches", "38.5%"]],
                     header="HEADERTEXT 2026 edition", footer="FOOTERTEXT page note")
    text = extract(data, ".docx")
    for part in ("FIRSTBODY", "Switches", "38.5%", "HEADERTEXT 2026", "FOOTERTEXT"):
        assert part in text, part


def test_u02_xlsx_visible_sheets_values_only():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Visible"
    ws.append(["Region", "Revenue"])
    ws.append(["Asia", 1250])
    ws.append(["Total", "=SUM(B2:B2)"])
    hidden = wb.create_sheet("Secret")
    hidden.append(["HIDDENSHEETVALUE", 777777])
    hidden.sheet_state = "hidden"
    buf = io.BytesIO()
    wb.save(buf)
    text = extract(buf.getvalue(), ".xlsx")
    assert "Asia" in text and "1250" in text
    assert "HIDDENSHEETVALUE" not in text and "777777" not in text          # hidden sheet is not read
    assert "SUM(" not in text                                                # formula text is not read


def test_u02_pdf_text_is_read():
    assert FULLTEXT_MARK in extract(make_pdf(), ".pdf")


# ---------- background processing ----------

def new_upload(client, data: bytes | None = None, name: str = "report.pdf") -> int:
    r = post(client, data if data is not None else make_pdf(), name)
    assert r.status_code == 202, r.text
    return r.json()["id"]


def process(client, rid: int, ai) -> None:
    from mir import upload
    upload.process_upload(rid, engine=client.app.state.write_engine, client=ai, config=CONFIG)


def row(client, rid: int) -> db.Report:
    with Session(client.app.state.engine, expire_on_commit=False) as session:
        return session.get(db.Report, rid)


def test_u01_processing_summarizes_and_classifies(client):
    rid = new_upload(client)
    ai = FakeLLM([verdict("高")], [SUMMARY])
    process(client, rid, ai)
    r = row(client, rid)
    assert r.upload_status == "done" and r.upload_error is None and r.status == db.STATUS_SUMMARIZED
    assert r.summary and r.category and r.readers and r.primary_reader
    assert r.relevance_level == "高" and r.library == "Internal Insight" and r.internal_only is True
    assert r.source_type == "upload" and r.extracted_text and FULLTEXT_MARK in r.extracted_text
    assert len(ai.messages.calls) == 1 and len(ai.beta.messages.calls) == 1
    steps = {a.step for a in db.recent_activity(100, engine=client.app.state.engine)}
    assert len(steps) >= 3                                                   # relevance, summary, quality are logged


def test_u08_low_relevance_is_still_summarized_and_eligible(client):
    rid = new_upload(client)
    process(client, rid, FakeLLM([verdict("低")], [SUMMARY]))
    r = row(client, rid)
    assert r.relevance_level == "低" and r.status == db.STATUS_SUMMARIZED and r.summary
    assert r.upload_status == "done" and not r.summary_pending
    assert quality.newsletter_eligible(r) is True


@pytest.mark.parametrize("ai_factory", [
    lambda: FailingClient("boom-ai-error"),
    lambda: FakeLLM([verdict("高")], [])], ids=["relevance-step-fails", "summary-step-fails"])
def test_u32_ai_failure_keeps_report_and_marks_it_failed(client, ai_factory):
    rid = new_upload(client)
    process(client, rid, ai_factory())                                       # must not raise
    r = row(client, rid)
    assert r is not None and r.upload_status == "failed" and r.upload_error
    assert r.status != db.STATUS_SUMMARIZED and r.summary_pending is True    # the weekly run picks it up
    assert r.extracted_text and r.internal_only is True
    errors = [a for a in db.recent_activity(100, engine=client.app.state.engine) if a.status == "error"]
    assert errors, "the failure must show as a red activity row"
    assert client.get("/api/uploads").json()["items"][0]["upload_status"] == "failed"


def test_u32_failed_upload_does_not_block_the_next_one(client):
    rid = new_upload(client, ok_pdf(1))
    process(client, rid, FailingClient())
    assert post(client, ok_pdf(2), "next.pdf").status_code == 202


def test_u34_done_upload_listed_as_done(client):
    rid = new_upload(client)
    process(client, rid, FakeLLM([verdict("高")], [SUMMARY]))
    (item,) = client.get("/api/uploads").json()["items"]
    assert item["id"] == rid and item["upload_status"] == "done" and item["upload_error"] is None


# ---------- U-06 export ----------

def test_u06_export_marks_internal_purchase(client):
    secret_text = "FULLTEXT-ZQX-ONLY-IN-DB"
    add_report(client, 1, source_type="upload", url="upload://" + "a" * 64, internal_only=True,
               library="Internal Insight", license_scope="僅限本公司員工內部使用", sharepoint_url=None,
               upload_status="done", extracted_text=secret_text, extract_status="ok", title="Switch Market Study")
    add_report(client, 2, title="Public Study", library="Public source")
    for rid in (1, 2):
        r = client.put(f"/api/reports/{rid}/decision", json={"decision": "adopted"}, headers=CSRF)
        assert r.status_code == 200, r.text
    archive = export_zip(client)
    names = archive.namelist()
    mds = [n.split("/")[-1] for n in names if n.endswith(".md")]
    assert sum(n.startswith("[內部購買]") for n in mds) == 1 and len(mds) == 2
    assert all(n.endswith((".md", ".csv", "/")) for n in names)                      # no original file in the zip
    texts = zip_texts(archive)
    assert all(secret_text not in t for t in texts.values())
    meta = next(t for n, t in texts.items() if n.endswith("metadata.csv"))
    rows = {r["編號"]: r for r in csv.DictReader(io.StringIO(meta.lstrip("﻿")))}
    assert rows["1"]["來源類型"] == "內部購買" and rows["1"]["授權範圍"] == "僅限本公司員工內部使用"
    assert rows["1"]["僅限內部使用"] == "是" and rows["2"]["來源類型"] != "內部購買" and rows["2"]["授權範圍"] == ""


# ---------- U-07 newsletter ----------

def upload_report(**fields) -> db.Report:
    base = dict(id=7, url="upload://" + "b" * 64, title="Switch Market Study", source_type="upload",
                internal_only=True, library="Internal Insight", status="summarized", relevance_level="低",
                summary="摘要", summary_basis="full_text", published_at=date(2026, 6, 1),
                license_scope="僅限內部", upload_status="done")
    base.update(fields)
    return db.Report(**base)


def render(report: db.Report) -> str:
    reader = next(iter(newsletter.READER_TITLES))
    return newsletter.render_markdown(reader, date(2026, 12, 7), ["重點一"], [(report, "對研發有用。", "這篇的摘要。")])


def test_u07_newsletter_label_constant():
    assert newsletter.INTERNAL_LABEL == "內部購買，僅限內部使用"


def test_u07_newsletter_with_sharepoint_link():
    md = render(upload_report(sharepoint_url="https://contoso.sharepoint.com/sites/a/report.pdf"))
    assert "內部購買，僅限內部使用" in md and "https://contoso.sharepoint.com/sites/a/report.pdf" in md
    assert "upload://" not in md and "內部購買（無公開連結）" not in md


def test_u07_newsletter_without_link():
    md = render(upload_report(sharepoint_url=None))
    assert "內部購買，僅限內部使用" in md and "內部購買（無公開連結）" in md and "upload://" not in md


# ---------- D3: upload reports ignore relevance in newsletter_eligible ----------

def test_d3_upload_with_low_relevance_is_eligible():
    assert quality.newsletter_eligible(upload_report(relevance_level="低")) is True


def test_d3_other_rules_still_apply_to_uploads():
    assert quality.newsletter_eligible(upload_report(status="new")) is False
    assert quality.newsletter_eligible(upload_report(duplicate_of=3)) is False
    assert quality.newsletter_eligible(upload_report(content_insufficient=True)) is False


def test_d3_low_relevance_non_upload_is_still_not_eligible():
    assert quality.newsletter_eligible(upload_report(source_type="tavily", url="https://a.com/x")) is False


# ---------- MIR_FAKE_AI guard ----------

@pytest.fixture
def fake_ai_env(monkeypatch):
    """Every safety condition met: key empty, database under the temp folder, not production web mode."""
    monkeypatch.setenv("MIR_FAKE_AI", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("MIR_DB_PATH", str(Path(tempfile.gettempdir()) / "mir-fake-ai-test" / "e2e.db"))
    monkeypatch.delenv("MIR_WEB_DIST", raising=False)
    monkeypatch.setattr(llm, "_client", None)
    return monkeypatch


def test_fake_ai_allowed_when_all_conditions_hold(fake_ai_env):
    assert llm.get_client() is not None


def test_fake_ai_refused_when_a_real_key_is_set(fake_ai_env):
    fake_ai_env.setenv("ANTHROPIC_API_KEY", "dummy-not-a-real-key")
    with pytest.raises(llm.LLMError, match="ANTHROPIC_API_KEY"):
        llm.get_client()


def test_fake_ai_refused_when_database_is_not_under_temp(fake_ai_env):
    fake_ai_env.setenv("MIR_DB_PATH", str(Path.home() / "mir-real-data" / "mir.db"))
    with pytest.raises(llm.LLMError, match="MIR_DB_PATH"):
        llm.get_client()


def test_fake_ai_refused_when_database_path_is_not_set(fake_ai_env):
    fake_ai_env.delenv("MIR_DB_PATH", raising=False)
    with pytest.raises(llm.LLMError, match="MIR_DB_PATH"):
        llm.get_client()


def test_fake_ai_refused_in_production_web_mode(fake_ai_env):
    fake_ai_env.setenv("MIR_WEB_DIST", str(Path(tempfile.gettempdir()) / "dist"))
    with pytest.raises(llm.LLMError, match="MIR_WEB_DIST"):
        llm.get_client()


def test_fake_ai_off_does_not_change_normal_client(monkeypatch):
    monkeypatch.delenv("MIR_FAKE_AI", raising=False)
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-not-a-real-key")
    assert llm.get_client() is not None and os.environ["ANTHROPIC_API_KEY"] == "dummy-not-a-real-key"
