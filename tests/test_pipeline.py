"""Tests for mir.pipeline (whole run with fakes) and mir.review (review file and spot check)."""

import json
from datetime import date
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir import db, llm
from mir.__main__ import main as mir_main
from mir.extract import PoliteFetcher
from mir.keywords import KeywordConfig, ProductLine, QueryRule, Topic
from mir.pipeline import run_pipeline
from mir.review import locate, write_review
from mir.settings import ExtractSettings, SearchSettings

TODAY = date(2026, 11, 11)
BODY = "Industrial Ethernet adoption keeps growing across factories and utilities. " * 5
ARTICLE = f"""<html><head><title>TSN Report</title>
<meta property="article:published_time" content="2026-03-04"></head>
<body><article><h1>TSN Report</h1><p>{BODY}</p><p>{BODY}</p></article></body></html>"""


def topic(id_, category):
    return Topic(id=id_, category=category, subcategory="", topic_en=id_, topic_zh=id_,
                 keywords_en=("alpha",), keywords_zh=("甲",), priority="P1", product_lines=(),
                 readers=(), note="")


CONFIG = KeywordConfig(
    topics=[topic("MT-01", "Market Trend")],
    product_lines=[ProductLine("SW", "工業乙太網路交換器", "Industrial Ethernet Switch",
                               ("industrial Ethernet switch",), ())],
    exclusions=[],
    query_rules=[QueryRule("市場趨勢", "[趨勢] + (market report | forecast | 市場規模)"),
                 QueryRule("日期", "預設只收錄過去 12 個月內發布")])
SEARCH_SETTINGS = SearchSettings(exclude_domains=("linkedin.com",), industrial_modifiers=("industrial",),
                                 min_results_before_fallback=3)
EXTRACT_SETTINGS = ExtractSettings(user_agent="MIR-Digest/0.1 (test)", robots_agent="MIR-Digest",
                                   restricted_domains=("dataintelo.com",), min_interval_seconds=1.0,
                                   timeout_seconds=5, max_download_mb=1, min_text_chars=50)


class FakeTavily:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0) if self.responses else {"results": []}


def fake_fetcher(routes):
    def handler(request):
        if str(request.url).endswith("/robots.txt"):
            return httpx.Response(404)
        return routes.get(str(request.url), httpx.Response(404))
    clock = SimpleNamespace(now=0.0)

    def sleep(seconds):
        clock.now += seconds
    return PoliteFetcher(EXTRACT_SETTINGS, httpx.Client(transport=httpx.MockTransport(handler)),
                         clock=lambda: clock.now, sleep=sleep,
                         resolver=lambda host, port, **_: [(None, None, None, "", ("93.184.216.34", port))])


class FakeMessages:
    def __init__(self, model, texts):
        self.model, self.texts, self.calls = model, list(texts), []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.texts.pop(0))], model=self.model,
            stop_reason="end_turn", stop_details=None,
            usage=SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0,
                                  cache_creation_input_tokens=0))


class FakeLLM:
    """Haiku goes through client.messages, Sonnet through client.beta.messages."""
    def __init__(self, haiku_texts, sonnet_texts):
        self.messages = FakeMessages(llm.HAIKU, haiku_texts)
        self.beta = SimpleNamespace(messages=FakeMessages(llm.SONNET, sonnet_texts))


def verdict(relevance):
    return json.dumps({"relevance": relevance, "reason": "測試", "topic_ids": ["MT-01"],
                       "product_lines": ["SW"], "report_type": "研究報告", "content_type": "news"},
                      ensure_ascii=False)


SUMMARY = json.dumps({
    "summary": "報告指出工業乙太網路在工廠與公用事業的採用持續成長，對交換器需求有幫助。",
    "key_points": ["工業乙太網路採用成長", "工廠是主要場域", "公用事業也在採用"],
    "cited_numbers": [],
    # summarize_v3 format (the pipeline reads the real config/summarize.toml)
    "readers": [{"reader": "業務", "score": 2, "reason": "工廠與公用事業在採用"},
                {"reader": "研發", "score": 3, "reason": "工業乙太網路技術趨勢"},
                {"reader": "PM", "score": 1, "reason": "沒有競品資訊"},
                {"reader": "主管", "score": 1, "reason": "沒有市場規模"}],
    "primary_reader": "研發"}, ensure_ascii=False)


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'p.db').as_posix()}"))


def run(engine, tavily, llm_client, fetcher):
    return run_pipeline(["MT-01"], engine=engine, config=CONFIG, search_settings=SEARCH_SETTINGS,
                        search_client=tavily, llm_client=llm_client, fetcher=fetcher, today=TODAY)


def test_new_report_goes_from_search_to_summary(engine):
    tavily = FakeTavily([{"results": [
        {"url": "https://news.example/a", "title": "TSN Report", "content": "snippet a",
         "published_date": "2026-03-04"},
        {"url": "https://dataintelo.com/b", "title": "Paid", "content": "paid snippet",
         "published_date": "2026-06-01"}]}])
    fetcher = fake_fetcher({"https://news.example/a": httpx.Response(
        200, text=ARTICLE, headers={"content-type": "text/html"})})
    client = FakeLLM([verdict("高"), verdict("低")], [SUMMARY])

    s = run(engine, tavily, client, fetcher)

    assert [x.name for x in s.steps] == ["讀關鍵字", "搜尋", "擷取", "日期檢查", "篩選", "完整報告", "摘要",
                                         "品質檢查"]
    assert all(x.error is None for x in s.steps) and s.failed == 0
    steps = {x.name: x for x in s.steps}
    assert steps["擷取"].count == 2 and "全文 1、付費 1" in steps["擷取"].detail
    assert steps["篩選"].count == 2 and "高 1" in steps["篩選"].detail
    assert steps["摘要"].count == 1 and "通過 1" in steps["摘要"].detail
    assert s.cost_usd == pytest.approx(steps["篩選"].cost_usd + steps["摘要"].cost_usd) and s.cost_usd > 0

    with Session(engine) as session:
        reports = {r.url: r for r in session.scalars(select(db.Report))}
    a = reports["https://news.example/a"]
    assert a.status == db.STATUS_SUMMARIZED and a.summary_basis == db.BASIS_FULL_TEXT
    assert reports["https://dataintelo.com/b"].extracted_text is None     # paid page never downloaded

    logged = [row.step for row in db.recent_activity(run_id=s.run_id, engine=engine, limit=200)]
    assert logged.count("pipeline_step") == 8 and "pipeline_run" in logged
    for step in ("search_run", "extract_run", "date_check_run", "filter_run", "summarize_run", "quality_run"):
        assert step in logged


def test_no_new_reports_skips_paid_steps(engine):
    client = FakeLLM([], [])
    s = run(engine, FakeTavily([{"results": []}]), client, fake_fetcher({}))
    steps = {x.name: x for x in s.steps}
    assert steps["篩選"].skipped and steps["完整報告"].skipped and steps["摘要"].skipped and s.cost_usd == 0
    assert client.messages.calls == [] and client.beta.messages.calls == []


def test_failing_step_is_logged_and_later_steps_skipped(engine):
    class Broken:
        def search(self, **_):
            raise type("InvalidAPIKeyError", (Exception,), {})("bad key")
    s = run(engine, Broken(), FakeLLM([], []), fake_fetcher({}))
    steps = {x.name: x for x in s.steps}
    assert steps["搜尋"].error and "SearchError" in steps["搜尋"].error
    assert all(steps[n].skipped for n in ("擷取", "日期檢查", "篩選", "完整報告", "摘要", "品質檢查"))
    assert s.failed >= 1
    run_row = [r for r in db.recent_activity(run_id=s.run_id, engine=engine) if r.step == "pipeline_run"][0]
    assert run_row.status == "error"


def test_cli_without_command_prints_help(capsys):
    assert mir_main([]) == 2
    assert "run" in capsys.readouterr().out


# ---------- review file ----------

def add_summarized(engine, *, text, basis="full_text", numbers=(), relevance="高"):
    with Session(engine) as session, session.begin():
        session.add(db.Report(
            url=f"https://r.example/{len(text)}/{basis}", title="Report", source_domain="r.example",
            status=db.STATUS_SUMMARIZED, relevance_level=relevance, relevance_reason="理由",
            extract_status="ok" if basis == "full_text" else "restricted",
            extracted_text=text if basis == "full_text" else None, snippet="snip",
            summary="摘要內容", key_points=json.dumps(["重點一"], ensure_ascii=False),
            cited_numbers=json.dumps([{"number": n, "quote": q} for n, q in numbers], ensure_ascii=False),
            readers=json.dumps([{"reader": "主管", "reason": "市場規模"}], ensure_ascii=False),
            library="Public source", category="Market Trend", summary_basis=basis, summary_check="ok"))


def test_locate_finds_quote_and_number_with_thousands_separator():
    text = "Intro.\nShipments   passed 1,250,000 units in 2025. Growth was 7.2%."
    loc = locate("1250000", "Shipments passed 1,250,000 units in 2025.", text, 30000)
    assert loc.quote_at == text.index("Shipments") and loc.number_at == text.index("1,250,000")
    assert loc.note == "找到"
    assert locate("7.2", "Growth was 7.2%.", text, 30000).number_at == text.index("7.2")


def test_locate_reports_missing_quote_and_number():
    text = "Growth was 7.2% in 2025."
    assert locate("9", "Growth was 9%.", text, 30000).note == "引用句在全文中找不到"
    assert "不在引用句裡" in locate("9", "Growth was 7.2%", text, 30000).note
    assert "超過" in locate("2025", "in 2025", text, 5).note


def test_review_file_lists_reports_and_spot_check(engine, tmp_path):
    full = "The market reached USD 5.8 billion in 2025, a CAGR of 7.2%."
    add_summarized(engine, text=full, numbers=(("5.8", "The market reached USD 5.8 billion in 2025"),))
    add_summarized(engine, text="x", basis="snippet_only", relevance="中")
    out = tmp_path / "review.md"
    _, n, seed = write_review(out, sample=3, seed=7, engine=engine, config=CONFIG)
    text = out.read_text(encoding="utf-8")
    assert n == 2 and seed == 7
    assert "來源連結：https://r.example/" in text and "只有摘要" in text and "Market Trend" in text
    assert "主管：市場規模" in text and "5.8：「The market reached USD 5.8 billion in 2025」" in text
    assert "# 抽查" in text and "1 個引用數字中，1 個在原文找到位置" in text
    assert f"| 5.8 | 0 | {full.index('5.8')} | 找到 |" in text
    assert "## 各主題篇數" in text and "沒有已摘要報告的主題：1 個" in text and "MT-01 MT-01" in text
    assert "**關鍵數據**（電子報只用這一欄）" in text and "電子報可用" in text


def test_locate_number_after_full_width_comma():
    text = "分階段實施：2026 年起通報，2027 年起全面合規。"
    loc = locate("2027", "2026 年起通報，2027 年起全面合規。", text, 30000)
    assert loc.number_at == text.index("2027")
    assert locate("250", "passed 1,250 units", "passed 1,250 units", 30000).number_at is None


def test_review_file_counts_primary_readers(engine, tmp_path):
    add_summarized(engine, text="The market reached USD 5.8 billion in 2025.")
    with Session(engine) as session, session.begin():
        r = session.scalars(select(db.Report)).one()
        r.primary_reader = "主管"
        r.readers = json.dumps([{"reader": "業務", "score": 1, "reason": "a"},
                                {"reader": "研發", "score": 1, "reason": "b"},
                                {"reader": "PM", "score": 2, "reason": "c"},
                                {"reader": "主管", "score": 3, "reason": "d"}], ensure_ascii=False)
        r.reader_reason_flag = "重寫後仍有禁用句：PM：值得關注"
    out = tmp_path / "review.md"
    write_review(out, sample=1, seed=1, engine=engine, config=CONFIG)
    text = out.read_text(encoding="utf-8")
    assert "## 主要讀者分布" in text
    assert "| 主管 | 1 | 1 | 0 | 0 |" in text and "| 業務 | 0 | 0 | 0 | 1 |" in text
    assert "讀者理由仍有禁用句 1 篇" in text and "- 主要讀者：主管" in text


def article(title, published, body):
    return (f'<html><head><title>{title}</title><meta property="article:published_time" content="{published}">'
            f"</head><body><article><h1>{title}</h1><p>{body}</p><p>{body}</p></article></body></html>")


def test_sampled_summary_picks_newest_full_text_and_flags_rest(engine):
    from mir.settings import load_summarize_settings
    body_b = "Private 5G networks are being deployed in mines, ports and chemical plants this year. " * 5
    tavily = FakeTavily([{"results": [
        {"url": "https://news.example/a", "title": "TSN Report", "content": "snippet a",
         "published_date": "2026-03-04"},
        {"url": "https://news.example/b", "title": "Private 5G", "content": "snippet b",
         "published_date": "2026-06-01"},
        {"url": "https://dataintelo.com/c", "title": "Paid", "content": "short",
         "published_date": "2026-07-01"}]}])
    fetcher = fake_fetcher({
        "https://news.example/a": httpx.Response(200, text=ARTICLE, headers={"content-type": "text/html"}),
        "https://news.example/b": httpx.Response(200, text=article("Private 5G", "2026-06-01", body_b),
                                                 headers={"content-type": "text/html"})})
    client = FakeLLM([verdict("高"), verdict("高"), verdict("高")], [SUMMARY])

    s = run_pipeline(["MT-01"], engine=engine, config=CONFIG, search_settings=SEARCH_SETTINGS,
                     search_client=tavily, llm_client=client, fetcher=fetcher, today=TODAY,
                     summarize_min_relevance="高", summarize_max_per_topic=1, summarize_budget=0.5,
                     max_cost=1.0, max_searches=5)

    assert [x.name for x in s.steps] == ["讀關鍵字", "搜尋", "擷取", "日期檢查", "篩選", "完整報告",
                                         "品質檢查（摘要前）", "摘要（抽樣）", "品質檢查"]
    assert all(x.error is None for x in s.steps), [x.error for x in s.steps]
    assert len(client.beta.messages.calls) == 1 and s.searches == 2
    with Session(engine) as session:
        r = {x.url: x for x in session.scalars(select(db.Report))}
    b, a, c = r["https://news.example/b"], r["https://news.example/a"], r["https://dataintelo.com/c"]
    assert b.status == db.STATUS_SUMMARIZED and b.summary_pending is False    # newest full text first
    assert a.status == "new" and a.summary_pending is True                    # 待摘要
    assert c.content_insufficient and not c.summary_pending                   # snippet only and short
    assert s.pending == 1
    assert load_summarize_settings().max_cost_usd_per_run == 2.0              # config untouched


def test_sampled_summary_respects_total_cost_limit(engine):
    tavily = FakeTavily([{"results": [{"url": "https://news.example/a", "title": "TSN Report",
                                       "content": "snippet a", "published_date": "2026-03-04"}]}])
    fetcher = fake_fetcher({"https://news.example/a": httpx.Response(
        200, text=ARTICLE, headers={"content-type": "text/html"})})
    client = FakeLLM([verdict("高")], [SUMMARY])
    s = run_pipeline(["MT-01"], engine=engine, config=CONFIG, search_settings=SEARCH_SETTINGS,
                     search_client=tavily, llm_client=client, fetcher=fetcher, today=TODAY,
                     summarize_min_relevance="高", summarize_max_per_topic=3, max_cost=0.000001)
    steps = {x.name: x for x in s.steps}
    assert steps["篩選"].error and "總花費上限" in steps["篩選"].error
    assert steps["摘要（抽樣）"].skipped and client.beta.messages.calls == []


def test_review_file_lists_p1_topics_with_pending_and_no_high(engine, tmp_path):
    with Session(engine) as session, session.begin():
        session.add_all([db.Report(url="https://x/1", keyword_id="MT-01", relevance_level="高", status="new",
                                   summary_pending=True),
                         db.Report(url="https://x/2", keyword_id="MT-01", relevance_level="中", status="new",
                                   summary_pending=True)])
    path, _, _ = write_review(tmp_path / "r.md", engine=engine, config=CONFIG)
    text = path.read_text(encoding="utf-8")
    assert "| MT-01 | MT-01 | 2 | 1 | 1 | 0 | 2 |" in text
    assert "待摘要：高 1 篇、中 1 篇。" in text and "「高」是 0 篇的 P1 主題：0 個" in text


def test_ev_inventory_lists_event_reports_with_level_and_reason(engine, tmp_path):
    from mir.review import write_ev_inventory
    with Session(engine) as session, session.begin():
        session.add_all([
            db.Report(url="https://ev/1", title="Hannover Messe 2026 report", keyword_id="EV-02",
                      relevance_level="低", relevance_reason="展會活動頁，不是研究報告", status="new"),
            db.Report(url="https://ev/2", title="SPS trends", keyword_id="MT-01", topic_ids="EV-05,MT-01",
                      relevance_level="中", relevance_reason="展會趨勢整理", status="summarized",
                      category="Exhibition"),
            db.Report(url="https://ev/3", title="Old fair", keyword_id="EV-01", status="excluded",
                      status_reason="發布日期太舊"),
            db.Report(url="https://mt/1", title="Market", keyword_id="MT-01", relevance_level="高")])
    path, levels = write_ev_inventory(tmp_path / "ev.md", engine=engine)
    out = path.read_text(encoding="utf-8")
    assert levels == {"低": 1, "中": 1, None: 1}
    assert "共 3 篇：中 1、低 1、未篩選 1。" in out and "https://mt/1" not in out
    assert "- 判成這個等級的理由：展會活動頁，不是研究報告" in out
    assert "- 判成這個等級的理由：發布日期太舊" in out and "- 子資料夾：Exhibition" in out
    assert "| EV-02 | 0 | 0 | 1 | 0 | 0 |" in out


def test_manual_spotcheck_lists_uncited_data_numbers_and_whole_piece_ids(engine, tmp_path):
    from mir.review import write_manual_spotcheck
    text = ("It rates protection in security levels SL 1 to SL 4. "
            "The product parts (4-1, 4-2) are the ones the CRA standards build on. "
            "China has a target of 50,000 industrial 5G private networks by 2030.")
    add_summarized(engine, text=text, numbers=[("1", "It rates protection in security levels SL 1 to SL 4."),
                                               ("4-1", "The product parts (4-1, 4-2) are the ones the CRA "
                                                       "standards build on.")])
    with Session(engine) as session, session.begin():
        r = session.scalars(select(db.Report)).one()
        r.summary = "標準以 SL 1 至 SL 4 分級。產品對應 4-1 與 4-2。"
        r.key_points = json.dumps(["供應商符合 4-1", "符合 SR 3.1"], ensure_ascii=False)
        r.readers = json.dumps([{"reader": "業務", "score": 2, "reason": "中國目標 50,000 個工業 5G 專網。"},
                                {"reader": "主管", "score": 3, "reason": "有 77 家廠商。"}], ensure_ascii=False)
    m = write_manual_spotcheck(tmp_path / "m.md", sample=10, seed=7, engine=engine)
    out = m.path.read_text(encoding="utf-8")
    # "1" is only in the 摘要 sentence with SL 1, not in 4-1 / SR 3.1 fields
    assert "- 1：出現在 摘要\n  - 摘要怎麼說（摘要）：標準以 SL 1 至 SL 4 分級。" in out
    # "4-1" points at the sentence that says 4-1
    assert "- 4-1：出現在 摘要、重點 1\n  - 摘要怎麼說（摘要）：產品對應 4-1 與 4-2。" in out
    # uncited data numbers: listed, tagged, source sentence found by code (or flagged when absent)
    assert m.uncited == [(m.ids[0], "50,000"), (m.ids[0], "77")]
    assert ("50,000 → 原文（AI 沒列出引用，程式從全文找到的句子）：China has a target of 50,000 "
            "industrial 5G private networks by 2030.") in out
    assert "- 50,000：出現在 業務理由（AI 沒列出引用）" in out
    assert m.uncited_not_found == [(m.ids[0], "77")]
    assert "77 → 原文（AI 沒列出引用，程式從全文找到的句子）：（全文找不到含這個數字的句子，需人工確認）" in out


def test_manual_spotcheck_numbers_found_in_named_field_and_sentence_pasted_once(engine, tmp_path):
    import re
    from mir.review import write_manual_spotcheck
    text = "Intro.  The market   will reach USD 5.8 billion by 2030.  Asia had 41.5% share. Other text."
    quote = "The market will reach USD 5.8 billion by 2030."
    add_summarized(engine, text=text, numbers=[("5.8", quote), ("2030", quote),
                                               ("41.5", "Asia had 41.5% share."),
                                               ("99", "This sentence is not in the source.")])
    add_summarized(engine, text="snippet only", basis="snippet_only")          # never picked: no full text
    with Session(engine) as session, session.begin():
        r = session.scalars(select(db.Report).where(db.Report.summary_basis == "full_text")).one()
        r.summary = "報告預估市場到 2030 年達 5.8 billion 美元。其他內容。"
        r.key_points = json.dumps(["亞洲占 41.5%", "沒有數字"], ensure_ascii=False)
        r.readers = json.dumps([{"reader": "主管", "score": 3, "reason": "亞洲市占 41.5%，可設定區域優先順序。"},
                                {"reader": "業務", "score": 1, "reason": "沒有客戶資訊。"}], ensure_ascii=False)
    m = write_manual_spotcheck(tmp_path / "m.md", sample=10, seed=7, engine=engine)
    out = m.path.read_text(encoding="utf-8")
    assert len(m.ids) == 1 and "隨機種子（seed）：7" in out and "單位對嗎" in out
    # every checked field shown in full
    assert "報告預估市場到 2030 年達 5.8 billion 美元。其他內容。" in out and "2. 沒有數字" in out
    assert "- 主管（3 分）：亞洲市占 41.5%，可設定區域優先順序。" in out
    # each source sentence pasted once, numbers listed above it
    assert out.count("原文：The market will reach USD 5.8 billion by 2030.") == 1
    assert "5.8、2030 → 原文：The market will reach USD 5.8 billion by 2030." in out
    # every listed number is in the text of the field it names
    fields = {"摘要": "報告預估市場到 2030 年達 5.8 billion 美元。", "重點 1": "亞洲占 41.5%",
              "主管理由": "亞洲市占 41.5%，可設定區域優先順序。"}
    number = None
    for line in out.splitlines():
        if m_num := re.match(r"- (\S+)：出現在 ", line):
            number = m_num.group(1)
        elif m_said := re.match(r"  - 摘要怎麼說（(\S+)）：(.+)", line):
            label, said = m_said.groups()
            assert said in fields[label] and number in said
    assert out.count("摘要怎麼說（") == 4            # 5.8 and 2030 in 摘要; 41.5 in 重點 1 and 主管理由
    assert m.missing == [(m.ids[0], "99")] and "99：在任何被檢查的欄位都找不到" in out
    assert m.field_counts == {"摘要": 2, "重點": 1, "讀者理由": 1}
    assert "[ ] 正確  [ ] 有問題" in out and "[x]" not in out.lower()
