"""Tests for mir.summarize with a fake Sonnet client (no network, no cost)."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from mir import db, llm
from mir.keywords import KeywordConfig, Topic
from mir.settings import SummarizeSettings
from mir.summarize import (SNIPPET_LABEL, SummaryOutput, check_numbers, data_numbers_in, main_topic_id,
                           numbers_in,
                           reset_summary, sharepoint_category, summarize_reports, with_snippet_label)


def topic(id_, category, sub=""):
    return Topic(id=id_, category=category, subcategory=sub, topic_en=id_, topic_zh=id_, keywords_en=(),
                 keywords_zh=(), priority="P1", product_lines=(), readers=(), note="")


CONFIG = KeywordConfig(
    topics=[topic("MT-01", "Market Trend", "IT/OT Convergence"), topic("CP-04", "Key Competitor"),
            topic("TE-01", "Technology", "Switch"), topic("EV-01", "Industry Event", "Industry Event")],
    product_lines=[], exclusions=[])
SETTINGS = SummarizeSettings(
    max_input_chars=2000, max_output_tokens=16000, effort="medium", max_cost_usd_per_run=1.0,
    prompt_version="summarize_v1", relevance_levels=("高", "中"), library="Public source",
    subfolder_by_category={"Market Trend": "Market Trend", "Key Competitor": "Competitors",
                           "Technology": "Technology", "Industry Event": "Market Trend"},
    subfolder_notes={"Industry Event": "待確認 Q3"})

SOURCE = ("The industrial Ethernet switch market is expected to reach USD 5.8 billion by 2030, "
          "growing at a CAGR of 7.2%. Shipments passed 1,250,000 units in 2025.")


def output(summary="報告預估市場到 2030 年達 5.8 billion 美元，年複合成長率 7.2%。" * 3,
           points=("市場 2030 年達 5.8 billion 美元", "CAGR 7.2%", "2025 年出貨 1,250,000 台"),
           numbers=(("5.8", "The industrial Ethernet switch market is expected to reach USD 5.8 billion "
                            "by 2030, growing at a CAGR of 7.2%."),),
           readers=(("主管", "市場規模預測"), ("PM", "產品規劃參考"))):
    return json.dumps({"summary": summary, "key_points": list(points),
                       "cited_numbers": [{"number": n, "quote": q} for n, q in numbers],
                       "readers": [{"reader": r, "reason": why} for r, why in readers]}, ensure_ascii=False)


# ---------- number check ----------

def test_numbers_in_normalizes_commas_and_full_width():
    assert numbers_in("出貨 1,250,000 台，成長 7.2%，２０３０ 年") == ["1250000", "7.2", "2030"]


@pytest.mark.parametrize("text, expected", [
    ("目標 50,000 個工業 5G 專網", ["50000", "5"]),                 # thousands separator kept whole
    # part IDs read as pieces: whole, tail parts, standard number; never a lone small part
    ("產品對應 IEC 62443-4-1 與 4-2，系統 3-3", ["62443-4-1", "4-1", "62443", "4-2", "3-3"]),
    ("Parts IEC 62443–4–1 and IEC 62443–4–2", ["62443-4-1", "4-1", "62443", "62443-4-2", "4-2"]),  # en dash
    ("IEEE/IEC 60802-2026 與 ISA-TR62443-2-2-2025", ["60802-2026", "60802", "2026",
                                                    "62443-2-2-2025", "2-2-2025", "2-2025", "62443", "2025"]),
    ("FR 3 條款（SR 3.1、3.4）", ["3", "3.1", "3.4"]),              # decimals / clause numbers stay whole
    ("SL 1 至 SL 4", ["1", "4"]),
    ("預測期 2026-2034，成長 8-10%", ["2026", "2034", "8", "10"]),  # ranges: each end on its own
    ("發布於 2025-11-15", ["2025", "11", "15"]),                    # dates: not an ID
])
def test_numbers_in_matches_whole_pieces(text, expected):
    assert numbers_in(text) == expected


@pytest.mark.parametrize("number, text, matches", [
    ("1", "產品供應商主要對應 4-1 與 4-2。", False),
    ("1", "符合 IEC 62443-4-1。", False),
    ("1", "條款 SR 3.1。", False),
    ("4", "產品供應商主要對應 4-1 與 4-2。", False),
    ("1", "以 SL 1 至 SL 4 分級。", True),
    ("4-1", "產品供應商主要對應 4-1 與 4-2。", True),
    ("4-1", "以 SL 1 至 SL 4 分級。", False),
    ("4-1", "符合 IEC 62443-4-1。", True),           # 4-1 is the tail of 62443-4-1
    ("4-1", "Parts IEC 62443–4–1 and 62443–4–2.", True),   # en dash in the source
    ("4-1", "符合 IEC 62443-3-3 與 2-4-1-5。", False),
    ("62443", "符合 IEC 62443-4-1。", True),         # standard number (3+ digits)
    ("2025", "ISA-TR62443-2-2-2025 已發布。", True),  # trailing year of a standard name
    ("2", "ISA-TR62443-2-2-2025 已發布。", False),
    ("50,000", "a target of 50,000 industrial 5G private networks", True),
    ("50000", "目標 50,000 個專網", True),
])
def test_whole_piece_matching(number, text, matches):
    assert (set(numbers_in(number)) <= set(numbers_in(text))) is matches


def test_part_ids_are_not_data_and_do_not_vouch_for_numbers():
    assert data_numbers_in("對應 4-1、4-2 與 62443-4-1 的 3 項要求") == ["3"]
    # "1 家" is data; the source only has the 1 inside 62443-4-1, so it is not in the source
    out = output(points=("A", "B", "有 1 家廠商通過"))
    problems = check_numbers(SummaryOutput.model_validate_json(out), SOURCE + " See IEC 62443-4-1.")
    assert any("「1」" in p for p in problems)


def test_cited_part_id_must_be_in_its_quote():
    quote = "The product parts (4-1, 4-2) are the ones the CRA standards build on."
    ok = output(numbers=(("4-1", quote),))
    assert check_numbers(SummaryOutput.model_validate_json(ok), SOURCE + " " + quote) == []
    wrong_quote = "It rates protection in security levels SL 1 to SL 4."
    bad = output(numbers=(("4-1", wrong_quote),))
    problems = check_numbers(SummaryOutput.model_validate_json(bad), SOURCE + " " + wrong_quote)
    assert any("不在它的引用句裡" in p for p in problems)


def test_number_check_passes_when_all_numbers_in_source():
    assert check_numbers(SummaryOutput.model_validate_json(output()), SOURCE) == []


@pytest.mark.parametrize("summary, problem", [
    ("市場規模約 58 億美元，成長迅速。" * 3, "「58」"),          # converted unit
    ("每年成長約 7%，市場持續擴大。" * 3, "「7」"),              # rounded
    ("報告預估 2031 年市場持續成長。" * 3, "「2031」"),          # wrong year
])
def test_number_check_finds_numbers_not_in_source(summary, problem):
    problems = check_numbers(SummaryOutput.model_validate_json(output(summary=summary)), SOURCE)
    assert any(problem in p for p in problems)


def test_number_check_covers_key_points_and_reader_reasons():
    out = output(points=("A", "B", "成長 9.9%"), readers=(("業務", "有 300 個新案"),))
    problems = check_numbers(SummaryOutput.model_validate_json(out), SOURCE)
    assert any("9.9" in p for p in problems) and any("300" in p for p in problems)


def test_quote_must_be_verbatim_and_contain_its_number():
    translated = output(numbers=(("5.8", "工業乙太網路交換器市場到 2030 年達 58 億美元"),))
    assert any("引用句不在原文中" in p
               for p in check_numbers(SummaryOutput.model_validate_json(translated), SOURCE))
    wrong = output(numbers=(("7.2", "Shipments passed 1,250,000 units in 2025."),))
    assert any("不在它的引用句裡" in p
               for p in check_numbers(SummaryOutput.model_validate_json(wrong), SOURCE))


@pytest.mark.parametrize("text", [
    "本報告屬於主題 MT-01 與 CP-04。",                  # topic IDs
    "發布日期 2026-11-12，更新於 2026/03/05。",          # dates
    "報告於 2025年11月20日 發布，11月 有更新。",          # Chinese dates
    "Published Nov 20, 2025; revised 3 March 2026.",     # English dates
    "詳見第 3 章與 Section 4、Figure 12、第5節。",        # section numbers
    "符合 IEC 62443、Wi-Fi 7 與 Industry 4.0，Q3 上市。",  # standards and names
    "清單編號 01、02、03。",                               # zero-padded numbering
])
def test_non_data_numbers_are_not_checked(text):
    assert data_numbers_in(text) == []
    out = output(summary=text * 3, points=(text, "B", "C"))
    assert check_numbers(SummaryOutput.model_validate_json(out), SOURCE) == []


@pytest.mark.parametrize("text, expected", [
    ("市場達 US$4.5 billion", ["4.5"]),
    ("市場達 $12M，另有 NT$300 億", ["12", "300"]),
    ("CAGR 8.2%，毛利 35 %", ["8.2", "35"]),
    ("成長 8-10%", ["8", "10"]),
    ("預估到 2030 年，期間 2024-2030", ["2030", "2024"]),
    ("超過 1,200 座工廠、15 家廠商、3 倍", ["1200", "15", "3"]),
    ("出貨 450 units，延遲 5 ms", ["450", "5"]),
])
def test_data_numbers_are_checked(text, expected):
    assert data_numbers_in(text) == expected


def test_data_number_not_in_source_still_fails_next_to_ignored_ones():
    out = output(summary="主題 MT-01，2026-11-12 發布，市場達 US$9.9 billion。" * 3)
    problems = check_numbers(SummaryOutput.model_validate_json(out), SOURCE)
    assert problems == ["數字「9.9」不在原文中"]


def test_quote_matches_despite_whitespace_and_curly_quotes():
    src = "He said “growth”   reached 12% in 2026."
    out = output(summary="成長達 12%，時間是 2026 年。" * 3, points=("12%", "2026", "成長"),
                 numbers=(("12", 'He said "growth" reached 12% in 2026.'),))
    assert check_numbers(SummaryOutput.model_validate_json(out), src) == []


# ---------- SharePoint category ----------

@pytest.mark.parametrize("topic_id, subfolder, note", [
    ("MT-01", "Market Trend", None),
    ("CP-04", "Competitors", None),
    ("TE-01", "Technology", None),
    ("EV-01", "Market Trend", "待確認 Q3"),
    ("EV-99", "Market Trend", "待確認 Q3"),       # disabled event topic: by ID prefix
])
def test_category_mapping(topic_id, subfolder, note):
    c = sharepoint_category(topic_id, CONFIG, SETTINGS)
    assert c.library == "Public source" and c.subfolder == subfolder and c.note == note


def test_unknown_topic_needs_manual_category():
    c = sharepoint_category("XX-01", CONFIG, SETTINGS)
    assert c.subfolder is None and "需人工分類" in c.note


def test_main_topic_prefers_confirmed_search_topic():
    assert main_topic_id(SimpleNamespace(keyword_id="TE-01", topic_ids="MT-01,TE-01")) == "TE-01"
    assert main_topic_id(SimpleNamespace(keyword_id="EV-01", topic_ids="MT-03,MT-01")) == "MT-03"
    assert main_topic_id(SimpleNamespace(keyword_id="MT-01", topic_ids=None)) == "MT-01"


# ---------- snippet-only label ----------

def test_snippet_label_added_once():
    assert with_snippet_label("市場成長。", "snippet_only") == SNIPPET_LABEL + "市場成長。"
    assert with_snippet_label("【僅依搜尋摘要】市場成長。", "snippet_only") == SNIPPET_LABEL + "市場成長。"
    assert with_snippet_label("僅依搜尋摘要：市場成長。", "snippet_only") == SNIPPET_LABEL + "市場成長。"
    assert with_snippet_label("市場成長。", "full_text") == "市場成長。"


# ---------- full run with fake client ----------

class FakeMessages:
    def __init__(self, texts):
        self.texts, self.calls = list(texts), []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.texts.pop(0))],
            model=llm.SONNET, stop_reason="end_turn", stop_details=None,
            usage=SimpleNamespace(input_tokens=3000, output_tokens=800,
                                  cache_read_input_tokens=2500, cache_creation_input_tokens=0))


class FakeClient:
    def __init__(self, *texts):
        self.beta = SimpleNamespace(messages=FakeMessages(texts))

    @property
    def calls(self):
        return self.beta.messages.calls


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 's.db').as_posix()}"))


def add(engine, *, relevance="高", extract_status="ok", text=SOURCE, snippet="Snippet: CAGR 7.2% to 2030.",
        keyword_id="MT-01", topic_ids="MT-01", title="Switch market"):
    with Session(engine) as session, session.begin():
        r = db.Report(url=f"https://a.com/{title}/{relevance}/{extract_status}", title=title,
                      source_domain="a.com", keyword_id=keyword_id, topic_ids=topic_ids,
                      published_at=date(2026, 6, 1), extract_status=extract_status, extracted_text=text,
                      snippet=snippet, relevance_level=relevance, status="new")
        session.add(r)
        session.flush()
        return r.id


def get(engine, rid):
    with Session(engine) as session:
        return session.get(db.Report, rid)


def run(engine, client, **kw):
    return summarize_reports(CONFIG, SETTINGS, engine=engine, client=client, run_id="s1", **kw)


def test_summary_saved_with_category_and_readers(engine):
    rid = add(engine, keyword_id="EV-01", topic_ids="EV-01")
    client = FakeClient(output())
    s = run(engine, client)
    r = get(engine, rid)
    assert r.status == "summarized" and r.summary_check == "ok" and r.summary_basis == "full_text"
    assert (r.library, r.category, r.category_note) == ("Public source", "Market Trend", "待確認 Q3")
    assert [x["reader"] for x in json.loads(r.readers)] == ["主管", "PM"]
    assert len(json.loads(r.key_points)) == 3 and json.loads(r.cited_numbers)[0]["number"] == "5.8"
    call = client.calls[0]
    assert call["model"] == llm.SONNET and call["output_config"]["effort"] == "medium"
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert s.counts["ok"] == 1


def test_snippet_only_report_uses_snippet_and_label(engine):
    rid = add(engine, extract_status="restricted", text="SECRET FULL TEXT 999",
              snippet="Snippet: CAGR 7.2% to 2030.")
    out = output(summary="市場到 2030 年，年複合成長率 7.2%。" * 3, points=("7.2%", "2030", "成長"),
                 numbers=(("7.2", "Snippet: CAGR 7.2% to 2030."),))
    client = FakeClient(out)
    run(engine, client)
    user = client.calls[0]["messages"][0]["content"]
    assert "SECRET FULL TEXT" not in user and "只有摘要" in user
    r = get(engine, rid)
    assert r.summary.startswith(SNIPPET_LABEL) and r.summary_basis == "snippet_only"
    assert r.summary_check == "ok"


def test_snippet_only_numbers_checked_against_snippet(engine):
    # 5.8 is in neither the snippet nor the title: the full text is not used for checking
    rid = add(engine, extract_status="blocked", text=SOURCE, snippet="Snippet: CAGR 7.2% to 2030.")
    run(engine, FakeClient(output(), output()))
    r = get(engine, rid)
    assert r.summary_check == "needs_review" and "5.8" in r.summary_check_note


def test_failed_number_check_rewrites_once_then_passes(engine):
    rid = add(engine)
    bad = output(summary="市場規模約 58 億美元。" * 5)
    client = FakeClient(bad, output())
    s = run(engine, client)
    assert len(client.calls) == 2
    assert "數字「58」不在原文中" in client.calls[1]["messages"][0]["content"]
    r = get(engine, rid)
    assert r.summary_check == "ok" and r.summary_check_note is None
    assert s.rows[0].attempts == 2 and s.rows[0].cost_usd > 0


def test_failing_twice_marks_needs_review(engine):
    rid = add(engine)
    bad = output(summary="市場規模約 58 億美元。" * 5)
    run(engine, FakeClient(bad, bad))
    r = get(engine, rid)
    assert r.status == "summarized" and r.summary_check == "needs_review"
    assert "58" in r.summary_check_note
    log = db.recent_activity(run_id="s1", engine=engine)
    assert any(a.step == "summarize_result" and "需人工確認" in a.reason for a in log)


def test_invalid_output_is_error_and_report_stays_new(engine):
    rid = add(engine)
    run(engine, FakeClient(output(points=("only one",))))
    r = get(engine, rid)
    assert r.status == "new" and r.summary is None and "key_points" in r.summary_error


def test_only_high_and_medium_are_summarized(engine):
    add(engine, relevance="低", title="low")
    add(engine, relevance="無關", title="none")
    target = add(engine, relevance="中", title="mid")
    s = run(engine, FakeClient(output()))
    assert [r.report_id for r in s.rows] == [target]


def test_calls_log_tokens_cache_and_cost(engine):
    add(engine)
    s = run(engine, FakeClient(output()))
    log = db.recent_activity(run_id="s1", engine=engine)
    call = next(a for a in log if a.step == "summarize")
    assert call.cache_read_tokens == 2500 and call.cost_usd > 0
    total = log[0]
    assert total.step == "summarize_run" and total.cost_usd == pytest.approx(s.cost_usd)
    assert "cache saved" in total.reason


def test_reset_summary_allows_redo(engine):
    rid = add(engine)
    run(engine, FakeClient(output()))
    assert reset_summary([rid], engine=engine) == 1
    r = get(engine, rid)
    assert r.status == "new" and r.summary is None and r.category is None


# ---------- summarize_v2 ----------

import dataclasses  # noqa: E402

from mir.summarize import (SummaryOutputV2, check_format, listed_readers,  # noqa: E402
                           to_fullwidth_punct)

SETTINGS_V2 = dataclasses.replace(SETTINGS, prompt_version="summarize_v2")
GOOD_READERS = (("業務", 1, "內容是市場規模預測，沒有提到具體客戶或標案。"),
                ("研發", 2, "提到工業乙太網路交換器市場，與交換器產品研發相關。"),
                ("PM", 3, "市場到 2030 年達 5.8 billion 美元，可用於規劃交換器產品線。"),
                ("主管", 3, "年複合成長率 7.2%，影響交換器投資決策。"))


def output_v2(summary="報告預估市場到 2030 年達 5.8 billion 美元，年複合成長率 7.2%。" * 2,
              readers=GOOD_READERS):
    return json.dumps({"summary": summary,
                       "key_points": ["市場 2030 年達 5.8 billion 美元", "CAGR 7.2%", "交換器"],
                       "cited_numbers": [{"number": "5.8", "quote": "The industrial Ethernet switch market is "
                                          "expected to reach USD 5.8 billion by 2030, growing at a CAGR of 7.2%."}],
                       "readers": [{"reader": r, "score": sc, "reason": why} for r, sc, why in readers]},
                      ensure_ascii=False)


@pytest.mark.parametrize("text, expected", [
    ("市場成長,需求增加:主要是工廠(OT)端。", "市場成長，需求增加：主要是工廠（OT）端。"),
    ("規模 3.8 billion,年增 1,250 台", "規模 3.8 billion，年增 1,250 台"),
    ("符合 IEC 62443-4-2 (2019) 標準", "符合 IEC 62443-4-2 (2019) 標準"),   # English context unchanged
    ("Is it ready? 是的!", "Is it ready? 是的！"),
])
def test_fullwidth_punctuation(text, expected):
    assert to_fullwidth_punct(text) == expected


def v2(**kw):
    return SummaryOutputV2.model_validate_json(output_v2(**kw))


def test_v2_format_ok():
    assert check_format(v2()) == []


@pytest.mark.parametrize("kw, problem", [
    ({"summary": "很長的摘要內容。" * 40}, "超過 250 字"),
    ({"readers": (("業務", 3, "工廠採購 5.8 billion"), ("研發", 3, "交換器技術"), ("PM", 3, "競品"),
                  ("主管", 2, "市場"))}, "給 3 分的讀者有 3 類"),
    ({"readers": GOOD_READERS[:3]}, "讀者沒有評分：主管"),
    ({"readers": GOOD_READERS[:3] + (("主管", 2, "可作為參考。"),)}, "主管 的理由太空泛"),
])
def test_v2_format_problems(kw, problem):
    assert any(problem in p for p in check_format(v2(**kw)))


def test_listed_readers_only_score_two_or_more():
    readers = json.loads(output_v2())["readers"]
    assert [x["reader"] for x in listed_readers(readers)] == ["研發", "PM", "主管"]
    assert listed_readers([{"reader": "業務", "reason": "v1 has no score"}])  # v1 readers all listed


def test_v2_run_rewrites_format_problems_and_stores_scores(engine):
    rid = add(engine)
    too_many = (("業務", 3, "工廠採購"), ("研發", 3, "交換器技術"), ("PM", 3, "競品"), ("主管", 3, "市場"))
    client = FakeClient(output_v2(readers=too_many), output_v2())
    summarize_reports(CONFIG, SETTINGS_V2, engine=engine, client=client, run_id="v2")
    assert len(client.calls) == 2
    assert "給 3 分的讀者有 4 類" in client.calls[1]["messages"][0]["content"]
    assert client.calls[0]["output_config"]["format"]["schema"]["properties"]["readers"]["items"][
        "properties"]["score"]["enum"] == [1, 2, 3]
    r = get(engine, rid)
    assert r.summary_check == "ok" and r.summary_prompt_version == "summarize_v2"
    stored = json.loads(r.readers)
    assert [(x["reader"], x["score"]) for x in stored] == [("業務", 1), ("研發", 2), ("PM", 3), ("主管", 3)]
    assert json.loads(r.key_numbers)[0]["type"] == "市場規模"


# ---------- summarize_v3 ----------

from sqlalchemy import select  # noqa: E402

from mir.summarize import SummaryOutputV3, banned_hits  # noqa: E402

BANNED = ("可作為", "有助於", "供參考", "值得關注")
SETTINGS_V3 = dataclasses.replace(SETTINGS, prompt_version="summarize_v3", banned_reason_phrases=BANNED)
V3_READERS = (("業務", 1, "內容是市場規模預測，沒有提到具體客戶或標案。"),
              ("研發", 1, "只有市場數字，沒有協定或規格內容。"),
              ("PM", 3, "市場到 2030 年達 5.8 billion 美元，可對照交換器產品組合。"),
              ("主管", 3, "年複合成長率 7.2%，影響交換器投資決策。"))


def output_v3(primary="PM", readers=V3_READERS, **kw):
    data = json.loads(output_v2(readers=readers, **kw))
    data["primary_reader"] = primary
    return json.dumps(data, ensure_ascii=False)


def v3(**kw):
    return SummaryOutputV3.model_validate_json(output_v3(**kw))


def test_v3_format_ok():
    assert check_format(v3(), ()) == []


@pytest.mark.parametrize("kw, problem", [
    ({"primary": "研發"}, "主要讀者 研發 必須是 3 分"),
    ({"readers": (("業務", 2, "客戶"), ("研發", 2, "技術"), ("PM", 3, "競品"), ("主管", 2, "市場"))},
     "2 分以上的讀者有 4 類"),
])
def test_v3_format_problems(kw, problem):
    assert any(problem in p for p in check_format(v3(**kw), ()))


def test_v3_three_listed_readers_allowed():
    readers = (("業務", 1, "沒有客戶"), ("研發", 2, "技術"), ("PM", 3, "競品"), ("主管", 3, "市場"))
    assert check_format(v3(readers=readers), ()) == []


def test_banned_hits():
    readers = V3_READERS[:3] + (("主管", 3, "可作為投資決策依據，值得關注。"),)
    assert banned_hits(v3(readers=readers), BANNED) == {"主管": ["可作為", "值得關注"]}


def reasons_json(*pairs):
    return json.dumps({"readers": [{"reader": r, "reason": why} for r, why in pairs]}, ensure_ascii=False)


def test_v3_banned_phrase_rewrites_reasons_only(engine):
    rid = add(engine)
    vague = V3_READERS[:3] + (("主管", 3, "有助於投資決策。"),)
    client = FakeClient(output_v3(readers=vague), reasons_json(("主管", "CAGR 7.2%，需決定交換器投資優先順序。")))
    summarize_reports(CONFIG, SETTINGS_V3, engine=engine, client=client, run_id="v3")
    assert len(client.calls) == 2
    second = client.calls[1]
    assert "有助於" in second["messages"][0]["content"]
    assert set(second["output_config"]["format"]["schema"]["properties"]) == {"readers"}
    assert "「可作為」" in client.calls[0]["system"][0]["text"]       # banned list filled into the prompt
    r = get(engine, rid)
    stored = {x["reader"]: x for x in json.loads(r.readers)}
    assert stored["主管"]["reason"] == "CAGR 7.2%，需決定交換器投資優先順序。" and stored["主管"]["score"] == 3
    assert stored["PM"]["reason"] == V3_READERS[2][2]                 # other readers untouched
    assert r.primary_reader == "PM" and r.reader_reason_flag is None and r.summary_check == "ok"


def test_v3_banned_phrase_left_after_rewrite_is_flagged(engine):
    rid = add(engine)
    vague = V3_READERS[:3] + (("主管", 3, "有助於投資決策。"),)
    client = FakeClient(output_v3(readers=vague), reasons_json(("主管", "仍然值得關注。")))
    summarize_reports(CONFIG, SETTINGS_V3, engine=engine, client=client, run_id="v3")
    assert len(client.calls) == 2                                     # only one reasons rewrite
    r = get(engine, rid)
    assert r.reader_reason_flag == "重寫後仍有禁用句：主管：值得關注"
    with Session(engine) as session:
        logged = session.scalars(select(db.ActivityLog.reason).where(
            db.ActivityLog.step == "summarize_result")).one()
    assert "reason_flag" in logged and "primary=PM" in logged


def test_v3_structure_problem_gets_full_rewrite(engine):
    rid = add(engine)
    client = FakeClient(output_v3(primary="研發"), output_v3())
    summarize_reports(CONFIG, SETTINGS_V3, engine=engine, client=client, run_id="v3")
    assert len(client.calls) == 2
    assert "主要讀者 研發 必須是 3 分" in client.calls[1]["messages"][0]["content"]
    assert get(engine, rid).primary_reader == "PM"


# ---------- summarize_v4: v3 with a 230-character target ----------

def test_v4_loads_and_uses_v3_output_spec():
    from mir.prompts import load_prompt
    from mir.summarize import MAX_SUMMARY_CHARS, OUTPUT_SPECS
    system = load_prompt("summarize_v4", banned="「可作為」")
    assert "絕對不可以超過 230 字" in system and "250" not in system.replace("1,250", "")
    assert OUTPUT_SPECS["summarize_v4"] == OUTPUT_SPECS["summarize_v3"]
    assert MAX_SUMMARY_CHARS == 250          # the code check stays at 250


def test_v4_differs_from_v3_only_in_character_limit():
    import difflib
    from pathlib import Path
    folder = Path(__file__).resolve().parents[1] / "src" / "mir" / "prompts"
    changed = {}
    for part in ("", "_input", "_retry", "_reasons"):
        old = (folder / f"summarize_v3{part}.md").read_text(encoding="utf-8").splitlines()
        new = (folder / f"summarize_v4{part}.md").read_text(encoding="utf-8").splitlines()
        diff = [line for line in difflib.ndiff(old, new) if line[:2] in ("- ", "+ ")]
        if diff:
            changed[part] = diff
    assert set(changed) == {"", "_retry"}
    for diff in changed.values():
        assert len(diff) == 2                                         # one line out, one line in
        removed, added = diff[0][2:], diff[1][2:]
        assert removed.replace("250", "230") == added and "250" in removed
