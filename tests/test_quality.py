"""Tests for the plain-code quality rules: English dates in the number check, key numbers,
competitor category, near duplicates, 內容不足, newsletter eligibility."""

import dataclasses
import json
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from mir import db
from mir.keywords import KeywordConfig, Topic
from mir.quality import find_duplicates, newsletter_eligible, run_quality
from mir.settings import ExtraCompetitor, QualitySettings, SummarizeSettings
from mir.summarize import (SummaryOutput, check_numbers, competitor_aliases, competitor_for, months_to_numbers,
                           select_key_numbers, sharepoint_category, summary_subject_texts)


def topic(id_, category, en, zh):
    return Topic(id=id_, category=category, subcategory="", topic_en=en, topic_zh=zh, keywords_en=(),
                 keywords_zh=(), priority="P1", product_lines=(), readers=(), note="")


CONFIG = KeywordConfig(
    topics=[topic("MT-08", "Market Trend", "EU Cyber Resilience Act (CRA)", "歐盟網路韌性法案 (CRA)"),
            topic("CP-01", "Key Competitor", "Cisco", "思科 Cisco"),
            topic("CP-02", "Key Competitor", "Belden (Hirschmann)", "Belden / Hirschmann"),
            topic("CP-04", "Key Competitor", "Rockwell Automation", "羅克韋爾自動化 (Rockwell)"),
            topic("CP-06", "Key Competitor", "Advantech (研華)", "研華 Advantech")],
    product_lines=[], exclusions=[])
SUMMARIZE = SummarizeSettings(
    max_input_chars=30000, max_output_tokens=16000, effort="medium", max_cost_usd_per_run=2.0,
    prompt_version="summarize_v1", relevance_levels=("高", "中"), library="Public source",
    subfolder_by_category={"Market Trend": "Market Trend", "Key Competitor": "Competitors",
                           "Technology": "Technology", "Industry Event": "Market Trend"},
    subfolder_notes={})
QUALITY = QualitySettings(title_similarity=0.9, title_content_min=0.5, content_containment=0.8,
                          reseller_domains=("giiresearch.com",),
                          reprint_domains=("today.line.me", "tw.news.yahoo.com"),
                          insufficient_snippet_chars=300)


# ---------- 1. English dates in the number check ----------

@pytest.mark.parametrize("text, expected", [
    ("after 11 December 2027 as long", "after 11 12 2027 as long"),
    ("from September 11, 2026 on", "from 9 11, 2026 on"),
    ("until 31 March 2026.", "until 31 3 2026."),
    ("in Dec. 2025", "in 12 2025"),
    ("we may grow", "we may grow"),                       # no date, nothing changes
])
def test_months_to_numbers(text, expected):
    assert " ".join(months_to_numbers(text).split()) == " ".join(expected.split())


def test_number_check_accepts_english_date_written_in_chinese():
    source = "Products can be sold after 11 December 2027. The consultation is open until 31 March 2026."
    out = SummaryOutput.model_validate({
        "summary": "產品在 2027 年 12 月 11 日後仍可販售，諮詢到 2026 年 3 月 31 日截止，請注意時程。",
        "key_points": ["2027 年 12 月 11 日", "諮詢至 2026 年 3 月 31 日", "時程"],
        "cited_numbers": [{"number": "12", "quote": "Products can be sold after 11 December 2027."},
                          {"number": "3", "quote": "The consultation is open until 31 March 2026."}],
        "readers": [{"reader": "主管", "reason": "法規期限"}]})
    assert check_numbers(out, source) == []


def test_number_check_ignores_markdown_marks():
    source = "The market was valued at **$3.8 billion** in 2025."
    out = SummaryOutput.model_validate({
        "summary": "市場在 2025 年規模為 3.8 billion 美元，持續成長中，值得關注後續發展。",
        "key_points": ["3.8 billion", "2025", "成長"],
        "cited_numbers": [{"number": "3.8", "quote": "The market was valued at $3.8 billion in 2025."}],
        "readers": [{"reader": "主管", "reason": "市場規模"}]})
    assert check_numbers(out, source) == []


# ---------- 2. key numbers ----------

def key(number, quote):
    return [(k["type"], k["value"]) for k in select_key_numbers([{"number": number, "quote": quote}])]


@pytest.mark.parametrize("number, quote, expected", [
    ("3.8", "The market was valued at **$3.8 billion** in 2025.", [("市場規模", "$3.8 billion")]),
    ("USD 6.57 billion", "Valued at USD 6.57 billion (2025).", [("市場規模", "USD 6.57 billion")]),
    ("15", "Fines of up to €15 million apply.", [("罰款", "€15 million")]),
    ("1500萬歐元", "違規最高可罰 1500萬歐元。", [("罰款", "1500萬歐元")]),
    ("7.2", "growing at a CAGR of 7.2% to 2034", [("CAGR", "7.2%")]),
    ("46%", "46% of plants had an OT incident", [("百分比", "46%")]),
    ("1,250,000", "Shipments passed 1,250,000 units in 2025.", [("數量", "1,250,000 units")]),
    ("15", "超過 15 家廠商參展", [("數量", "15 家")]),
    ("24", "必須在 24 小時內通報", [("期限", "24 小時")]),
    ("72 hours", "a full report within 72 hours", [("期限", "72 hours")]),
    ("12", "sold after 11 December 2027 as long", [("期限", "11 December 2027")]),
    ("September 11, 2026", "reporting starts September 11, 2026.", [("期限", "September 11, 2026")]),
    ("2026", "自 2026 年 9 月 11 日起必須通報", [("期限", "2026 年 9 月 11 日")]),
    ("15 000 000", "fine of EUR 15 000 000, or 2,5 % of turnover", [("罰款", "EUR 15 000 000")]),
    ("2,400", "there were over 2,400 ransomware attacks in Q1", [("數量", "2,400 ransomware attacks")]),
    ("20.9", "holding a 20.9% market share in 2025, with a projected CAGR of 9.8% through 2034",
     [("百分比", "20.9%")]),
    ("15,000,000", "Non-compliance: Up to €15,000,000 or 2.5% of turnover", [("罰款", "€15,000,000")]),
    ("12.5%", "expanding at a compound annual growth rate (CAGR) of **12.5%** over the period",
     [("CAGR", "12.5%")]),
    ("31.8%", "Convergence Fuel 31.8% CAGR to USD", [("CAGR", "31.8%")]),
])
def test_key_numbers_kept(number, quote, expected):
    assert key(number, quote) == expected


@pytest.mark.parametrize("number, quote", [
    ("2026", "The OT Cybersecurity Insights Report 2026 was published."),   # bare year
    ("62443", "研華獲頒 IEC 62443-4-1 認證。"),                              # standard number
    ("802.3", "based on IEEE 802.3 Ethernet"),
    ("2024/2847", "Regulation (EU) 2024/2847 (the CRA)"),
    ("770", "the MIC-770 industrial computer"),                             # model
    ("30", "rated IP30 for dust"),
    ("4.0", "drives Industry 4.0 adoption"),
    ("1000", "單線最遠 1000m，10 Mbps 全雙工"),                              # spec, not statistic
    ("64", "最小訊框大小為 64 位元組"),
    ("9", "- 9K Jumbo Frame support"),
    ("3.5", "located at Level 3.5 of the Purdue Model"),
    ("2026", "by 2026 industrial devices must comply"),                      # year before a count word
])
def test_non_key_numbers_dropped(number, quote):
    assert key(number, quote) == []


def test_key_numbers_no_duplicates():
    q = "valued at $3.8 billion in 2025"
    keys = select_key_numbers([{"number": "3.8", "quote": q}, {"number": "$3.8 billion", "quote": q}])
    assert len(keys) == 1 and keys[0]["quote"] == q


# ---------- 6. competitor subject ----------

def test_competitor_aliases_from_workbook():
    aliases = competitor_aliases(CONFIG)
    assert set(aliases["CP-02"]) >= {"Belden", "Hirschmann"}
    assert set(aliases["CP-06"]) >= {"Advantech", "研華"}
    assert "Rockwell" in aliases["CP-04"] and "MT-08" not in aliases


@pytest.mark.parametrize("title, summary, expected", [
    ("UL Solutions 向研華科技頒發 IEC 62443 認證", "這是 UL 的新聞稿。", "CP-06"),
    ("CRA guide", "Rockwell Automation 推出符合 CRA 的新產品。其他內容。", "CP-04"),
    ("Industrial automation trends", "市場持續成長。", None),     # "Automation" alone is not Rockwell
    ("CRA 合規指南", "內容提到法規。第二句才有 Cisco 推出新品。", None),
])
def test_competitor_subject(title, summary, expected):
    assert competitor_for(summary_subject_texts(title, summary), competitor_aliases(CONFIG)) == expected


def test_competitor_goes_to_competitors_whatever_the_topic():
    cat = sharepoint_category("MT-08", CONFIG, SUMMARIZE, competitor_id="CP-06")
    assert cat.subfolder == "Competitors" and cat.subcategory == "研華 Advantech"
    assert sharepoint_category("MT-08", CONFIG, SUMMARIZE).subfolder == "Market Trend"


EXTRA = (ExtraCompetitor("CX-01", "鳳凰通訊 Phoenix Contact", ("Phoenix Contact", "鳳凰通訊")),
         ExtraCompetitor("CX-14", "華為 / 新華三 Huawei / H3C", ("Huawei", "華為", "H3C", "新華三")),
         ExtraCompetitor("CX-99", "Cisco dup", ("Cisco",)))
WITH_EXTRA = dataclasses.replace(SUMMARIZE, extra_competitors=EXTRA,
                                 subfolder_by_category={**SUMMARIZE.subfolder_by_category,
                                                        "Industry Event": "Exhibition"})


@pytest.mark.parametrize("title, summary, expected", [
    ("Phoenix Contact launches new managed switches", "內容。", "CX-01"),
    ("5G 專網報告", "華為發布工業 5G 方案。其他。", "CX-14"),
    ("Cisco and Huawei compete", "內容。", "CP-01"),               # workbook competitor wins
    ("Phoenix, Arizona plant opens", "內容。", None),               # "Phoenix" alone is not an alias
])
def test_extra_competitors_from_config(title, summary, expected):
    aliases = competitor_aliases(CONFIG, EXTRA)
    assert competitor_for(summary_subject_texts(title, summary), aliases) == expected


def test_extra_competitor_category_label_and_exhibition_folder():
    cat = sharepoint_category("MT-08", CONFIG, WITH_EXTRA, competitor_id="CX-01")
    assert (cat.subfolder, cat.subcategory) == ("Competitors", "鳳凰通訊 Phoenix Contact")
    ev = sharepoint_category("EV-03", CONFIG, WITH_EXTRA)            # event topic, by ID prefix
    assert ev.subfolder == "Exhibition" and ev.note is None


# ---------- 3. near duplicates ----------

ARTICLE = "歐盟網路韌性法有5億罰款和產品召回處分，台商要打造垂直整合的資安能力。" * 20
RESALE = ("An industrial ethernet switch is a networking device specifically crafted for use in industrial "
          "environments, facilitating reliable and efficient communication among devices and systems.")


def rep(id_, title, domain, *, text=None, snippet=None):
    return SimpleNamespace(id=id_, title=title, source_domain=domain,
                           extract_status="ok" if text else "restricted",
                           extracted_text=text, snippet=snippet, summary="s", pdf_sha256=None)


def test_reprints_with_same_title_are_grouped():
    a = rep(117, "歐盟《網路韌性法》有5億罰款", "today.line.me", text=ARTICLE)
    b = rep(119, "歐盟《網路韌性法》有5億罰款", "tw.news.yahoo.com", text=ARTICLE + "延伸閱讀")
    dup = find_duplicates([a, b], QUALITY)
    assert list(dup) == [119] and dup[119][0] == 117 and "標題相似" in dup[119][1]


def test_resale_page_points_to_original_full_text():
    original = rep(83, "Industrial Ethernet Switch Market Trends Report 2026-2030", "thebusinessresearchcompany.com",
                   text="Industrial Ethernet Switch Market Report 2026. " + RESALE
                        + " Market size $3.09 billion." * 5)
    resale = rep(82, "Industrial Ethernet Switch Global Market Report 2026", "giiresearch.com", snippet=RESALE)
    dup = find_duplicates([resale, original], QUALITY)
    assert list(dup) == [82] and dup[82][0] == 83 and "轉售網站" in dup[82][1]


def test_same_generic_title_with_different_text_is_not_duplicate():
    a = rep(22, "GII : 全球市場調查報告書", "cn.gii.tw", snippet="Edge AI computing market forecast " * 10)
    b = rep(23, "GII : 全球市場調查報告書", "cn.gii.tw", snippet="Private 5G network adoption survey " * 10)
    assert find_duplicates([a, b], QUALITY) == {}


def test_full_text_kept_over_snippet_only():
    a = rep(5, "Same report", "news.example", snippet=ARTICLE[:400])
    b = rep(9, "Same report", "other.example", text=ARTICLE)
    assert find_duplicates([a, b], QUALITY)[5][0] == 9


# ---------- run_quality: 內容不足, recheck, eligibility ----------

@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'q.db').as_posix()}"))


def add(engine, *, id_, basis="full_text", snippet="snip", cited=(), relevance="高", title="T",
        text="Products can be sold after 11 December 2027. Fines of up to €15 million apply.",
        check="needs_review", summary="摘要內容。"):
    with Session(engine) as session, session.begin():
        session.add(db.Report(
            id=id_, url=f"https://x.example/{id_}", title=title, source_domain=f"s{id_}.example",
            keyword_id="MT-08", status=db.STATUS_SUMMARIZED, relevance_level=relevance,
            extract_status="ok" if basis == "full_text" else "restricted",
            extracted_text=text if basis == "full_text" else None, snippet=snippet,
            summary=summary, key_points=json.dumps(["a", "b", "c"]),
            cited_numbers=json.dumps([{"number": n, "quote": q} for n, q in cited], ensure_ascii=False),
            readers=json.dumps([{"reader": "主管", "reason": "法規"}], ensure_ascii=False),
            summary_basis=basis, summary_check=check))


def test_run_quality_rechecks_flags_and_recategorizes(engine):
    add(engine, id_=110, cited=[("12", "Products can be sold after 11 December 2027.")])   # old false alarm
    add(engine, id_=7, basis="snippet_only", snippet="Event page.", check="ok")           # 內容不足
    add(engine, id_=8, basis="snippet_only", snippet="Short.", cited=[("7.2", "Short.")],
        check="ok")
    add(engine, id_=9, basis="snippet_only", snippet="Growth at a CAGR of 7.2% to 2030.",
        cited=[("7.2", "Growth at a CAGR of 7.2% to 2030.")], check="ok")                 # has key data
    add(engine, id_=124, title="UL Solutions 向研華科技頒發認證", check="ok")
    s = run_quality(CONFIG, QUALITY, SUMMARIZE, engine=engine)

    assert (110, "needs_review", "ok") in s.rechecked
    assert s.insufficient == [7, 8]
    assert (124, "Market Trend", "Competitors") in s.recategorized or \
        any(i == 124 and new == "Competitors" for i, _, new in s.recategorized)
    with Session(engine) as session:
        r = {x.id: x for x in session.query(db.Report)}
    assert json.loads(r[110].key_numbers) == [{"type": "期限", "value": "11 December 2027",
                                               "quote": "Products can be sold after 11 December 2027."}]
    assert r[7].content_insufficient and not r[9].content_insufficient
    assert not newsletter_eligible(r[7]) and newsletter_eligible(r[9]) and newsletter_eligible(r[110])
    assert any(row.step == "quality_run" for row in db.recent_activity(run_id=s.run_id, engine=engine))


def test_duplicate_and_low_relevance_not_eligible(engine):
    add(engine, id_=117, title="同一篇專欄", text=ARTICLE, check="ok")
    add(engine, id_=119, title="同一篇專欄", text=ARTICLE, check="ok")
    add(engine, id_=63, relevance="低", check="ok")
    run_quality(CONFIG, QUALITY, SUMMARIZE, engine=engine)
    with Session(engine) as session:
        r = {x.id: x for x in session.query(db.Report)}
    assert r[119].duplicate_of == 117 and r[117].duplicate_of is None
    assert newsletter_eligible(r[117]) and not newsletter_eligible(r[119]) and not newsletter_eligible(r[63])


def test_only_ids_changes_only_those_reports_but_compares_against_all(engine):
    """s20: the check after an upload writes the uploaded report only; others wait for the weekly run."""
    add(engine, id_=7, basis="snippet_only", snippet="Event page.", check="ok")    # would become 內容不足
    add(engine, id_=110, cited=[("12", "Products can be sold after 11 December 2027.")])  # would become ok
    add(engine, id_=117, title="同一篇專欄", text=ARTICLE, check="ok")
    add(engine, id_=119, title="同一篇專欄", text=ARTICLE, check="ok")              # the "upload"
    s = run_quality(CONFIG, QUALITY, SUMMARIZE, engine=engine, only_ids=[119])
    with Session(engine) as session:
        r = {x.id: x for x in session.query(db.Report)}
    assert r[119].duplicate_of == 117 and r[119].key_numbers is not None
    assert r[7].content_insufficient is None and r[110].summary_check == "needs_review"
    assert r[110].key_numbers is None and r[117].key_numbers is None
    assert s.insufficient == [] and s.rechecked == [] and set(s.duplicates) == {119}

    run_quality(CONFIG, QUALITY, SUMMARIZE, engine=engine)                  # the weekly run still does all
    with Session(engine) as session:
        assert session.get(db.Report, 7).content_insufficient
        assert session.get(db.Report, 110).summary_check == "ok"


def test_recheck_keeps_v3_format_problems(engine):
    """A v3 summary still too long after its rewrite stays 需人工確認; quality must not clear it."""
    readers = [{"reader": "業務", "score": 1, "reason": "a"}, {"reader": "研發", "score": 2, "reason": "b"},
               {"reader": "PM", "score": 3, "reason": "c"}, {"reader": "主管", "score": 2, "reason": "d"}]
    add(engine, id_=50, summary="字" * 260)
    add(engine, id_=51, summary="字" * 200, check="needs_review")
    with Session(engine) as session, session.begin():
        for r in (session.get(db.Report, 50), session.get(db.Report, 51)):
            r.readers = json.dumps(readers, ensure_ascii=False)
            r.summary_prompt_version, r.primary_reader = "summarize_v3", "PM"
    run_quality(CONFIG, QUALITY, SUMMARIZE, engine=engine)
    with Session(engine) as session:
        long_, fine = session.get(db.Report, 50), session.get(db.Report, 51)
        assert long_.summary_check == db.CHECK_NEEDS_REVIEW and "超過 250 字" in long_.summary_check_note
        assert fine.summary_check == db.CHECK_OK
