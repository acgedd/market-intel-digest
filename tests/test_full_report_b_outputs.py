"""Full report, part B: what leaves the system. The export zip and the newsletter carry the 全文 / 僅網頁介紹 word
but never the PDF or its text (contract section 7; the contract itself is at the top of tests/test_full_report_b.py).
"""

from __future__ import annotations

import csv
import io
import json

import pytest

from tests.full_report_b_support import pdf_dir  # noqa: F401  (fixture)
from tests.test_curate_api import (account, add_report, adopt, classify, client, csv_rows, export_zip,  # noqa: F401
                                   make_client, md_of, mir_db, zip_texts)
from tests.test_full_report_b_api import TEXT_MARK, add_pdf_report, fake_pdf, sha_of
from tests.test_newsletter import answer
from tests.test_newsletter_api import add_eligible, free_lock, put_generate, reader, with_ai  # noqa: F401

WEB_INTRO = "僅網頁介紹"
CSV_HEADER = ["編號", "檔案路徑", "標題", "原文連結", "來源網域", "發布者", "發布日期", "系統找到時間(UTC)", "文件庫",
              "子資料夾", "分類方式", "系統子題", "主題ID", "相關度", "主要讀者", "讀者分數", "摘要依據", "數字檢查",
              "僅限內部使用", "注意事項", "採用者", "採用時間(UTC)", "來源類型", "授權範圍", "類型", "取得方式"]


# ======================================================================
# FP-25: export zip
# ======================================================================

def seed_export(client, folder) -> dict[int, str]:
    """Adopted reports of every kind; returns id -> what the 摘要依據 column must say."""
    add_pdf_report(client, 1, folder)                                              # Full Report read in full
    add_report(client, 2, content_type="full_report")
    add_report(client, 3, content_type="full_report", summary_basis="snippet_only")
    add_report(client, 4, content_type="news")
    add_report(client, 5, content_type="news", summary_basis="snippet_only")
    add_report(client, 6, content_type="news")                                     # the client says Full Report
    add_report(client, 7, content_type="full_report")                              # the client says News
    add_report(client, 8)                                                          # not judged
    add_pdf_report(client, 9, folder, summary_basis="full_text",                   # PDF kept, page summarized
                   report_error="預估費用 US$0.62 超過單份上限 US$0.5，沒有讀全文")
    add_report(client, 10, content_type="short_article", summary_basis="snippet_only")
    assert classify(client, {"content_type": "full_report"}, 6).status_code == 200
    assert classify(client, {"content_type": "news"}, 7).status_code == 200
    adopt(client, *range(1, 11))
    return {1: "全文", 2: WEB_INTRO, 3: WEB_INTRO, 4: "全文", 5: "僅搜尋摘要", 6: WEB_INTRO, 7: "全文", 8: "全文",
            9: WEB_INTRO, 10: "僅搜尋摘要"}


def test_fp25_the_basis_column_says_full_text_or_web_intro_for_a_full_report(client, pdf_dir):
    expected = seed_export(client, pdf_dir)
    texts = zip_texts(export_zip(client))
    rows = csv_rows(texts)
    assert {rid: rows[rid]["摘要依據"] for rid in expected} == expected
    header = next(csv.reader(io.StringIO(texts["metadata.csv"], newline="")))
    assert header == CSV_HEADER                                    # no column added, none moved


def test_fp25_the_zip_holds_no_pdf_and_no_pdf_text(client, pdf_dir):
    seed_export(client, pdf_dir)
    archive = export_zip(client)
    names = archive.namelist()
    assert len(names) == 11 and not [n for n in names if n.lower().endswith(".pdf")]
    assert all(n == "metadata.csv" or n.endswith(".md") for n in names)
    stored = {p.stem for p in pdf_dir.iterdir()}
    assert len(stored) == 2
    for name in names:
        raw = archive.read(name)
        text = raw.decode("utf-8-sig")
        assert not raw.startswith(b"%PDF") and b"%PDF-1.4" not in raw, name
        assert TEXT_MARK not in text, name                         # nothing of reports.report_text
        assert not [sha for sha in stored if sha in text], name    # no file name of the PDF folder
        assert str(pdf_dir) not in text and "/api/reports/" not in text, name


def test_fp25_each_markdown_file_says_what_its_summary_was_written_from(client, pdf_dir):
    seed_export(client, pdf_dir)
    texts = zip_texts(export_zip(client))
    for rid in (2, 3, 6, 9):
        assert WEB_INTRO in md_of(texts, rid), rid
    for rid in (1, 4, 5, 7, 8, 10):                                # read in full, or not a Full Report
        assert WEB_INTRO not in md_of(texts, rid), rid
    assert "全文" in md_of(texts, 1)


def test_fp25_a_report_with_a_saved_pdf_says_so_without_naming_a_file(client, pdf_dir):
    seed_export(client, pdf_dir)
    texts = zip_texts(export_zip(client))
    for rid in (1, 9):
        assert [line for line in md_of(texts, rid).splitlines() if "PDF" in line], rid
    for rid in (4, 5, 7, 8, 10):                                   # not a Full Report: the file is as before
        assert not [line for line in md_of(texts, rid).splitlines() if "PDF" in line], rid


def test_fp25_the_other_columns_of_a_pdf_report_are_as_for_any_report(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir)
    adopt(client, 1)
    row = csv_rows(zip_texts(export_zip(client)))[1]
    assert (row["類型"], row["取得方式"], row["原文連結"]) == ("Full Report", "免費下載", "https://example.com/r1")
    assert row["檔案路徑"].endswith(".md") and row["僅限內部使用"] == "否"


def test_fp25_a_tampered_file_name_in_the_database_is_not_exported(client, pdf_dir):
    add_pdf_report(client, 1, pdf_dir)
    from tests.test_full_report_b_api import set_report

    set_report(client, 1, pdf_sha256="../../secret-name")
    adopt(client, 1)
    texts = zip_texts(export_zip(client))
    assert all("secret-name" not in text for text in texts.values())


# ======================================================================
# FP-25: newsletter
# ======================================================================

def blocks_of(markdown: str) -> dict[int, str]:
    """The newsletter text of each recommended report, by report number (titles are "Report N")."""
    found = {}
    for block in markdown.split("\n### ")[1:]:
        title = block.splitlines()[0].strip()
        found[int(title.removeprefix("Report "))] = block
    return found


def label_line(block: str) -> str:
    lines = [line for line in block.splitlines() if line.startswith("標示：")]
    assert len(lines) <= 1, block
    return lines[0] if lines else ""


def generate(client) -> str:
    planned = [item["id"] for item in reader(client, "rd")["planned"]]
    with_ai(client, answer(tuple(planned)))
    r = put_generate(client)
    assert r.status_code == 200, r.text
    return r.json()["reader"]["draft"]["markdown"]


def seed_newsletter(client, folder) -> None:
    add_eligible(client, 1, content_type="full_report")                            # written from the page
    add_eligible(client, 3, content_type="news")
    add_eligible(client, 4, content_type="full_report", summary_basis="snippet_only", summary="【僅依搜尋摘要】短摘要")
    add_eligible(client, 5, content_type="news")                                   # the client says Full Report
    add_eligible(client, 6, content_type="full_report")                            # the client says News
    add_pdf_report(client, 2, folder, summary_check="ok", primary_reader=None,     # read in full
                   readers=json.dumps([{"reader": n, "score": 3 if n == "研發" else 1, "reason": f"{n} 的理由"}
                                       for n in ("業務", "研發", "PM", "主管")], ensure_ascii=False))
    assert classify(client, {"content_type": "full_report"}, 5).status_code == 200
    assert classify(client, {"content_type": "news"}, 6).status_code == 200
    adopt(client, 1, 2, 3, 4, 5, 6)


def test_fp25_a_full_report_written_from_the_page_is_labelled_in_the_newsletter(client, pdf_dir):
    seed_newsletter(client, pdf_dir)
    blocks = blocks_of(generate(client))
    assert sorted(blocks) == [1, 2, 3, 4, 5, 6]
    assert WEB_INTRO in label_line(blocks[1])
    assert WEB_INTRO in label_line(blocks[5])                      # the type the client chose counts
    assert WEB_INTRO in label_line(blocks[4]) and "僅依搜尋摘要" in label_line(blocks[4])   # next to the old label
    for rid in (2, 3, 6):                                          # read in full; News; made News by the client
        assert WEB_INTRO not in blocks[rid], rid
    assert label_line(blocks[3]) == "" and label_line(blocks[6]) == ""             # News is shown as before


def test_fp25_the_newsletter_neither_attaches_nor_links_the_pdf(client, pdf_dir):
    seed_newsletter(client, pdf_dir)
    markdown = generate(client)
    assert TEXT_MARK not in markdown and "/api/reports/" not in markdown
    assert ".pdf" not in markdown.lower()                          # not the stored file, not where it came from
    assert not [p.stem for p in pdf_dir.iterdir() if p.stem in markdown]
    assert "[原文連結](https://example.com/r2)" in blocks_of(markdown)[2]            # the link is the original page
    state = client.get("/api/newsletter")
    assert TEXT_MARK not in state.text and "report_text" not in state.text


def test_fp25_the_prompt_for_the_newsletter_does_not_carry_the_pdf_text(client, pdf_dir):
    seed_newsletter(client, pdf_dir)
    planned = [item["id"] for item in reader(client, "rd")["planned"]]
    ai = with_ai(client, answer(tuple(planned)))
    assert put_generate(client).status_code == 200
    sent = json.dumps(ai.calls, ensure_ascii=False, default=str)
    assert TEXT_MARK not in sent


@pytest.mark.parametrize("basis", ["full_text", "snippet_only"])
def test_fp18_news_in_the_newsletter_is_labelled_as_before(client, basis):
    add_eligible(client, 1, content_type="news", summary_basis=basis)
    add_eligible(client, 2, content_type="short_article", summary_basis=basis)
    add_eligible(client, 3, summary_basis=basis)                   # not judged
    adopt(client, 1, 2, 3)
    blocks = blocks_of(generate(client))
    for rid in (1, 2, 3):
        assert WEB_INTRO not in blocks[rid]
        assert label_line(blocks[rid]) == ("標示：僅依搜尋摘要" if basis == "snippet_only" else "")


def test_the_helpers_of_this_file_build_different_files():
    assert sha_of(fake_pdf("1")) != sha_of(fake_pdf("2")) and len(sha_of(fake_pdf("1"))) == 64
