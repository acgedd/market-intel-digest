"""The English interface translates the reasons the server stores in Chinese (web/src/lib/reasonText.ts).

That file holds the Chinese phrases as the server writes them. When a phrase changes here and not there, the English
page shows Chinese again without any other test failing: this test reads the front-end file and checks that every
phrase constant of the server is in it.
"""

from pathlib import Path

from mir import budget, fullreport, process_report_pdf, summarize, upload

MAP = Path(__file__).resolve().parents[1] / "web" / "src" / "lib" / "reasonText.ts"


def _constants(module, prefixes: tuple[str, ...]) -> dict[str, str]:
    return {name: value for name, value in vars(module).items()
            if name.startswith(prefixes) and isinstance(value, str) and value}


def test_every_why_and_evidence_phrase_is_in_the_front_end_map():
    source = MAP.read_text(encoding="utf-8")
    phrases = _constants(fullreport, ("WHY_", "EVIDENCE_"))
    assert len(phrases) >= 24
    missing = {name: value for name, value in phrases.items()
               if value.rstrip("：") not in source}
    assert missing == {}, f"add these to web/src/lib/reasonText.ts: {missing}"


def test_other_stored_reasons_are_in_the_front_end_map():
    source = MAP.read_text(encoding="utf-8")
    phrases = {
        "upload.STALE_MESSAGE": upload.STALE_MESSAGE,
        "summarize.PDF_NOT_READ": summarize.PDF_NOT_READ,
        "summarize.MONTHLY_NO_REWRITE_NOTE": summarize.MONTHLY_NO_REWRITE_NOTE,
    }
    missing = {name: value for name, value in phrases.items() if value not in source}
    assert missing == {}, f"add these to web/src/lib/reasonText.ts: {missing}"


# Phrases written inside f-strings (no constant to import): each must still be in the server code AND in the map, so a
# change on either side fails here.
LITERALS = [
    "網頁要求登入或付費（",
    "已達每篇報告的連線上限（",
    "個連結沒有試",
    "無法啟動背景處理",
    "PDF 超過記憶體上限（",
    "AI 回答被截斷（max_output_tokens 太小）",
    "AI 回傳格式不符",
    "這篇報告沒有已保存的 PDF 全文",
    "找不到這篇報告",
    "沒有全文也沒有搜尋摘要，無法摘要",
    "拒絕回答",
    "無法確認本月 AI 花費上限",
    "連結要求登入或付費",
    "只有 {len(text)} 字，可能是掃描檔或封面",
]


def test_literal_phrases_are_in_the_server_code_and_in_the_front_end_map():
    source = MAP.read_text(encoding="utf-8")
    server = "\n".join(p.read_text(encoding="utf-8") for p in (MAP.parents[3] / "src" / "mir").rglob("*.py"))
    not_on_server = [x for x in LITERALS if x not in server]
    assert not_on_server == [], f"the server no longer writes these; update LITERALS and reasonText.ts: {not_on_server}"
    in_map = [x.replace("{len(text)}", "([0-9]+)") for x in LITERALS]
    missing = [x for x in in_map if x.rstrip("（") not in source]
    assert missing == [], f"add these to web/src/lib/reasonText.ts: {missing}"


def test_built_sentences_match_the_front_end_templates():
    """The sentences built with values: their fixed parts are in the map in the same order."""
    source = MAP.read_text(encoding="utf-8")
    note = summarize.pdf_not_read_note(0.62, 0.5)
    assert note.startswith("預估費用 US$") and "超過單份上限 US$" in note and note.endswith(summarize.PDF_NOT_READ)
    assert "預估費用 US\\\\$${AMOUNT} 超過單份上限 US\\\\$${AMOUNT}，沒有讀全文" in source
    spent = budget.exceeded_message({"month_spent_usd": 10.02, "monthly_limit_usd": 10})
    assert spent == "本月 AI 花費 US$10.02 已達上限 US$10，停止呼叫 AI"
    assert "本月 AI 花費 US\\\\$${AMOUNT} 已達上限 US\\\\$${AMOUNT}，停止呼叫 AI" in source
    assert process_report_pdf._reason(RuntimeError("x")).startswith("處理時出錯（RuntimeError）：")
    assert '"處理時出錯"' in source and '"摘要失敗"' in source
    form = fullreport._form_evidence({"signals": ["hubspot"], "cta": ["Download"]}, "https://a.example/r")
    assert form.startswith("需要填表單才能取得（表單：hubspot；按鈕「Download」）：")
    assert '"需要填表單才能取得"' in source and '"頁面上有表單"' in source and '"按鈕"' in source
