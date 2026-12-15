"""Full report, part C: the whole way in one test (upload, child process, what the pages then read), the PDF route
for an uploaded file, and the export (contract sections 4 to 7; the contract is at the top of
tests/test_full_report_c.py).

The runner on app.state processes the upload at once with a fake Sonnet client, so one request shows the state the
client sees when the page refreshes.
"""

from __future__ import annotations

import csv
import io

import pytest

from tests import test_summarize as ts
from tests.full_report_b_support import pdf_dir, stored_files  # noqa: F401  (fixture)
from tests.full_report_c_support import (LIST_URL, LISTS, PDF_MARK, WEB_MARK, classify, client,  # noqa: F401
                                         decide, detail, good_pdf, items_by_id, listed, no_real_child, pending_ids,
                                         report_count, rows_about, saved_pdf_fields, seed, sha_of, upload_pdf)
from tests.test_curate_api import (account, add_report, adopt, csv_rows, export_zip, make_client,  # noqa: F401
                                   md_of, mir_db, zip_texts)
from tests.upload_support import FailingClient, ai_ready  # noqa: F401

NOTE = "註冊取得"
TOPIC = dict(keyword_id="MT-01", topic_ids="MT-01")               # a topic the test keyword list knows


def run_at_once(client, ai) -> None:
    """Replace the child process: the uploaded PDF is processed inside the request, with a fake AI."""
    def run(report_id: int) -> None:
        from mir.process_report_pdf import process_report_pdf

        process_report_pdf(report_id, engine=client.app.state.write_engine, client=ai, config=ts.CONFIG,
                           settings=ts.SETTINGS)
    client.app.state.report_pdf_runner = run


@pytest.fixture
def ai(client, pdf_dir):
    fake = ts.FakeClient(*[ts.output()] * 4)
    run_at_once(client, fake)
    return fake


# ======================================================================
# FG-10: upload to the same report, the summary of the whole PDF takes the place of the introduction
# ======================================================================

def test_fg10_after_the_upload_the_report_has_a_full_text_summary(client, ai):
    seed(client, 1, **TOPIC)
    add_report(client, 2, content_type="news")
    assert pending_ids(client) == [1]
    data = good_pdf("whole-way")
    r = upload_pdf(client, 1, data)
    assert r.status_code == 202 and r.json() == {"id": 1, "report_upload_status": "processing"}
    body = detail(client, 1)
    assert body["report_upload_status"] == "done" and body["report_upload_error"] is None
    assert body["summary_source"] == "report_pdf" and body["summary_basis"] == "report_pdf"       # 全文
    assert "5.8 billion" in body["summary"] and body["summary"] != "Summary 1"
    assert body["needs_review"] is False and body["summary_check"] == "ok"
    assert body["has_pdf"] is True and body["pdf_pages"] == 1 and body["pdf_bytes"] == len(data)
    assert body["download_pending"] is False
    sent = ai.calls[0]["messages"][0]["content"]
    assert PDF_MARK in sent and "variant whole-way" in sent and WEB_MARK not in sent
    assert len(ai.calls) == 1


def test_fg10_it_is_still_one_report_and_no_longer_waiting(client, ai):
    seed(client, 1, **TOPIC)
    add_report(client, 2, content_type="news")
    before = report_count(client)
    assert upload_pdf(client, 1).status_code == 202
    assert report_count(client) == before == 2
    for url in LISTS:
        assert listed(client, url)["total"] == 2 and pending_ids(client, url) == []
        item = items_by_id(client, url)[1]
        assert (item["download_pending"], item["report_upload_status"], item["has_pdf"]) == (False, "done", True)
        assert item["summary_source"] == "report_pdf"
    assert listed(client, LIST_URL, download="pending", page_size=1)["total"] == 0
    assert client.get("/api/uploads").json() == {"items": []}      # it is not an internal upload


def test_fg10_the_number_evidence_is_looked_up_in_the_uploaded_pdf(client, ai):
    seed(client, 1, **TOPIC)
    assert upload_pdf(client, 1).status_code == 202
    evidence = {e["number"]: e for e in detail(client, 1)["number_evidence"]}
    assert evidence["5.8"]["found"] is True and "5.8 billion" in evidence["5.8"]["source_sentence"]
    assert evidence["5.8"]["cited_by_ai"] is True and evidence["5.8"]["omitted"] is False
    assert "report_text" not in detail(client, 1)                  # the text itself is never returned


def test_fg13_a_report_whose_download_failed_is_summarized_from_the_uploaded_pdf(client, ai):
    seed(client, 1, report_access="failed", report_error="HTTP 404；連結不是 PDF",
         access_evidence="取得失敗：HTTP 404", **TOPIC)
    assert detail(client, 1)["download_pending"] is False          # it was never a form report
    assert upload_pdf(client, 1).status_code == 202
    body = detail(client, 1)
    assert body["summary_source"] == "report_pdf" and body["report_upload_status"] == "done"
    assert body["report_access"] == "failed" and body["report_error"] is None
    assert body["registration_obtained"] is True and body["has_pdf"] is True


def test_fg14_a_second_pdf_gives_a_new_summary_and_a_new_file(client, ai, pdf_dir):
    seed(client, 1, **TOPIC)
    first, second = good_pdf("first"), good_pdf("second", pages=2)
    assert upload_pdf(client, 1, first).status_code == 202
    assert upload_pdf(client, 1, second).status_code == 202
    body = detail(client, 1)
    assert (body["report_upload_status"], body["summary_source"], body["pdf_pages"]) == ("done", "report_pdf", 2)
    assert body["pdf_bytes"] == len(second)
    assert client.get("/api/reports/1/pdf").content == second
    assert len(ai.calls) == 2 and "variant second" in ai.calls[1]["messages"][0]["content"]
    assert "variant first" not in ai.calls[1]["messages"][0]["content"]
    assert report_count(client) == 1


# ======================================================================
# FG-12: the uploaded PDF can be opened and downloaded
# ======================================================================

def test_fg12_the_uploaded_pdf_is_served_by_the_pdf_route(client, ai):
    seed(client, 1, title="OT Security Outlook 2027", **TOPIC)
    data = good_pdf("served")
    assert upload_pdf(client, 1, data, "whatever the browser called it.pdf").status_code == 202
    opened = client.get("/api/reports/1/pdf")
    assert opened.status_code == 200 and opened.content == data
    assert opened.headers["content-type"] == "application/pdf"
    assert opened.headers["content-disposition"] == (
        "inline; filename=\"report-1.pdf\"; filename*=UTF-8''OT%20Security%20Outlook%202027.pdf")
    saved = client.get("/api/reports/1/pdf?download=1")
    assert saved.status_code == 200 and saved.content == data
    assert saved.headers["content-disposition"].startswith("attachment; ")
    body = detail(client, 1)
    assert body["has_pdf"] is True and body["pdf_source"] == "upload" and body["pdf_url"] is None
    assert body["pdf_pages"] == 1 and body["pdf_bytes"] == len(data)


def test_fg12_the_pdf_can_be_opened_while_it_is_still_being_processed(client, pdf_dir):
    seed(client, 1)
    data = good_pdf("early")
    assert upload_pdf(client, 1, data).status_code == 202         # the recorder: nothing is processed
    assert detail(client, 1)["report_upload_status"] == "processing"
    assert client.get("/api/reports/1/pdf").content == data


def test_fg12_the_uploaded_pdf_needs_a_login_like_any_saved_pdf(client, make_client, ai):
    seed(client, 1, **TOPIC)
    assert upload_pdf(client, 1).status_code == 202
    assert make_client(log_in=False).get("/api/reports/1/pdf").status_code == 401


# ======================================================================
# FG-23: the upload was accepted, the summary failed
# ======================================================================

def test_fg23_a_failed_summary_shows_its_reason_and_keeps_the_pdf_and_the_old_summary(client, pdf_dir):
    run_at_once(client, FailingClient())
    seed(client, 1, **TOPIC)
    data = good_pdf("fails-later")
    assert upload_pdf(client, 1, data).status_code == 202         # the file was fine: the answer is still 202
    body = detail(client, 1)
    assert body["report_upload_status"] == "failed"
    assert body["report_upload_error"] and body["report_upload_error"] == body["report_error"]
    assert body["summary"] == "Summary 1" and body["summary_source"] == "web_intro"     # not 全文
    assert body["has_pdf"] is True and body["registration_obtained"] is True
    assert body["download_pending"] is False                       # the file is there: nothing to download again
    assert client.get("/api/reports/1/pdf").content == data
    assert [a.status for a in rows_about(client, 1)].count("error") >= 1


def test_fg23_the_same_file_can_be_sent_again_after_a_failure(client, pdf_dir):
    run_at_once(client, FailingClient())
    seed(client, 1, **TOPIC)
    data = good_pdf("retry")
    assert upload_pdf(client, 1, data).status_code == 202
    assert detail(client, 1)["report_upload_status"] == "failed"
    good = ts.FakeClient(ts.output())
    run_at_once(client, good)
    assert upload_pdf(client, 1, data).status_code == 202
    body = detail(client, 1)
    assert (body["report_upload_status"], body["report_upload_error"], body["summary_source"]) == (
        "done", None, "report_pdf")
    assert stored_files(pdf_dir) == [f"{sha_of(data)}.pdf"]


# ======================================================================
# FG-11: export
# ======================================================================

def uploaded(client, folder, rid: int, **fields) -> None:
    """A report whose PDF the client uploaded and whose summary was written from it."""
    base = dict(saved_pdf_fields(folder, good_pdf(f"export-{rid}"), source="upload"), report_upload_status="done",
                summary_basis="report_pdf")
    base.update(fields)
    seed(client, rid, **base)


def test_fg11_the_export_notes_that_the_pdf_was_obtained_by_registration(client, pdf_dir):
    uploaded(client, pdf_dir, 1)
    adopt(client, 1)
    texts = zip_texts(export_zip(client))
    row = csv_rows(texts)[1]
    assert NOTE in row["注意事項"]
    assert row["來源類型"] == "" and row["僅限內部使用"] == "否"                    # not an internal purchase
    assert (row["文件庫"], row["子資料夾"]) == ("Public source", "Market Trend")
    assert (row["類型"], row["取得方式"], row["摘要依據"]) == ("Full Report", "需提供個人資料", "全文")
    assert row["原文連結"] == "https://example.com/r1" and row["檔案路徑"].startswith("Public source/Market Trend/")
    assert "[內部購買]" not in row["檔案路徑"] and "內部購買" not in row["注意事項"]
    assert md_of(texts, 1).startswith("> **注意事項**\n") and NOTE in md_of(texts, 1).split("\n\n")[0]


def test_fg11_only_an_uploaded_pdf_gets_the_note(client, pdf_dir):
    uploaded(client, pdf_dir, 1)
    seed(client, 2, **saved_pdf_fields(pdf_dir, good_pdf("downloaded")), report_access="free",
         summary_basis="report_pdf")
    seed(client, 3)                                                              # still waiting for download
    add_report(client, 4, content_type="news")
    add_report(client, 5, url="upload://" + "5" * 64, source_type="upload", internal_only=True,
               library="Internal Insight", upload_status="done")
    uploaded(client, pdf_dir, 6, report_upload_status="failed", summary_basis="full_text", report_error="摘要失敗")
    adopt(client, 1, 2, 3, 4, 5, 6)
    texts = zip_texts(export_zip(client))
    rows = csv_rows(texts)
    assert {rid: NOTE in rows[rid]["注意事項"] for rid in rows} == {1: True, 2: False, 3: False, 4: False, 5: False,
                                                                 6: True}
    assert {rid: NOTE in md_of(texts, rid) for rid in (1, 2, 3, 4, 6)} == {1: True, 2: False, 3: False, 4: False,
                                                                         6: True}
    assert not [name for name, text in texts.items() if "[內部購買]" in name and NOTE in text]
    assert rows[5]["來源類型"] == "內部購買" and all(rows[rid]["來源類型"] == "" for rid in (1, 2, 3, 4, 6))
    assert rows[6]["摘要依據"] == "僅網頁介紹"                                    # the summary is still the page's
    assert rows[2]["注意事項"] == "" and rows[4]["注意事項"] == ""


def test_fg11_the_note_stands_next_to_the_other_notes(client, pdf_dir):
    uploaded(client, pdf_dir, 1, summary_check="needs_review", summary_check_note="數字「99」不在原文中")
    adopt(client, 1)
    row = csv_rows(zip_texts(export_zip(client)))[1]
    assert NOTE in row["注意事項"] and "需人工確認" in row["注意事項"]


def test_fg11_the_columns_of_the_export_do_not_change(client, pdf_dir):
    uploaded(client, pdf_dir, 1)
    adopt(client, 1)
    texts = zip_texts(export_zip(client))
    header = next(csv.reader(io.StringIO(texts["metadata.csv"], newline="")))
    assert header == ["編號", "檔案路徑", "標題", "原文連結", "來源網域", "發布者", "發布日期", "系統找到時間(UTC)", "文件庫",
                      "子資料夾", "分類方式", "系統子題", "主題ID", "相關度", "主要讀者", "讀者分數", "摘要依據", "數字檢查",
                      "僅限內部使用", "注意事項", "採用者", "採用時間(UTC)", "來源類型", "授權範圍", "類型", "取得方式"]


def test_fg11_the_zip_still_has_no_pdf_and_no_pdf_text(client, pdf_dir):
    uploaded(client, pdf_dir, 1)
    adopt(client, 1)
    archive = export_zip(client)
    names = archive.namelist()
    assert len(names) == 2 and not [n for n in names if n.lower().endswith(".pdf")]
    [sha] = [p.stem for p in pdf_dir.iterdir()]
    for name in names:
        raw = archive.read(name)
        assert not raw.startswith(b"%PDF") and PDF_MARK.encode() not in raw, name
        assert sha not in raw.decode("utf-8-sig") and "/api/reports/" not in raw.decode("utf-8-sig"), name


def test_fg11_after_a_real_upload_the_export_carries_the_note(client, ai):
    seed(client, 1, **TOPIC)
    assert classify(client, {"category": "Technology"}).status_code == 200       # the client's own folder
    assert upload_pdf(client, 1).status_code == 202
    assert decide(client, "adopted").status_code == 200
    row = csv_rows(zip_texts(export_zip(client)))[1]
    assert NOTE in row["注意事項"] and row["來源類型"] == "" and row["摘要依據"] == "全文"
    assert (row["文件庫"], row["子資料夾"], row["分類方式"]) == ("Public source", "Technology", "人工")
    state = client.get("/api/reports/1/curation").json()["curation"]
    assert state["category"] == {"value": "Technology", "auto": "Market Trend", "user": "Technology"}
    assert state["library"]["value"] == "Public source" and state["internal_only"] is False
