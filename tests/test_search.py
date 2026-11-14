"""Tests for mir.search with a fake Tavily client and in-code keyword config."""

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir import db, search
from mir.keywords import KeywordConfig, QueryRule, Topic
from mir.search import (SearchError, build_queries, months_ago, normalize_url,
                        parse_published, pick_topics, run_search)
from mir.settings import SearchSettings

TODAY = date(2026, 11, 11)


def topic(id_, category, en=("alpha keyword",), zh=("甲",), priority="P1"):
    return Topic(id=id_, category=category, subcategory="", topic_en=id_, topic_zh=id_,
                 keywords_en=tuple(en), keywords_zh=tuple(zh), priority=priority,
                 product_lines=(), readers=(), note="")


RULES = [
    QueryRule("競品動態", "[競品] + (new product | launch | 新品)"),
    QueryRule("產業展會", "[展會] + (exhibitor | recap | 展後報導) + 年份"),
    QueryRule("市場趨勢", "[趨勢] + (market report | forecast | 市場規模)"),
    QueryRule("技術", "[技術] + (industrial | OT | 工業) 以過濾"),
    QueryRule("報告型態", "優先保留：white paper、survey、標竿報告；其餘新聞稿視為 P3 補充"),
    QueryRule("日期", "預設只收錄過去 12 個月內發布"),
]


def make_config(topics):
    return KeywordConfig(topics=topics, product_lines=[], exclusions=[], query_rules=RULES)


SETTINGS = SearchSettings(
    exclude_domains=("linkedin.com", "youtube.com"),
    industrial_modifiers=("industrial", "OT", "factory"),
    min_results_before_fallback=3,
)


def texts(queries):
    return [q.text for q in queries]


class FakeTavily:
    def __init__(self, responses=None, exc=None):
        self.responses = list(responses or [])
        self.exc = exc
        self.calls = []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc:
            raise self.exc
        return self.responses.pop(0) if self.responses else {"results": []}


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 's.db').as_posix()}"))


# ---------- normalize_url ----------

@pytest.mark.parametrize("raw, expected", [
    ("https://www.Example.com/a/", "https://example.com/a"),
    ("http://example.com/a", "https://example.com/a"),
    ("https://example.com/a#section", "https://example.com/a"),
    ("https://example.com/a?utm_source=x&utm_medium=y", "https://example.com/a"),
    ("https://example.com/a?b=2&a=1&gclid=z", "https://example.com/a?a=1&b=2"),
    ("https://example.com:443/a", "https://example.com/a"),
    ("https://example.com:8080/a", "https://example.com:8080/a"),
    ("https://example.com//a//b", "https://example.com/a/b"),
    ("https://example.com", "https://example.com/"),
])
def test_normalize_url(raw, expected):
    assert normalize_url(raw) == expected


def test_normalize_url_keeps_meaningful_params():
    assert normalize_url("https://x.com/doc?id=42") == "https://x.com/doc?id=42"


@pytest.mark.parametrize("bad", ["", "ftp://x.com/a", "not a url", "mailto:a@b.com"])
def test_normalize_url_rejects_invalid(bad):
    with pytest.raises(ValueError):
        normalize_url(bad)


# ---------- query building ----------

def test_market_trend_queries_use_modifiers():
    t = topic("MT-01", "Market Trend", en=("IT/OT convergence", "OT integration", "third"), zh=("融合",))
    qs = build_queries(t, make_config([t]), TODAY, SETTINGS)
    assert texts(qs) == [
        '"IT/OT convergence" ("market report" OR forecast)',  # multi-word terms quoted
        '"OT integration" ("market report" OR forecast)',
        '"融合" (市場規模)',
    ]  # only first 2 English keywords
    assert all(q.fallback is None for q in qs)


def test_event_queries_add_current_and_next_year():
    t = topic("EV-01", "Industry Event", en=("ARC Forum",), zh=())
    [q] = build_queries(t, make_config([t]), TODAY, SETTINGS)
    assert q.text == '"ARC Forum" (exhibitor OR recap) (2026 OR 2027)'


def test_technology_always_industrial_plus_report_terms():
    t = topic("TE-01", "Technology", en=("industrial Ethernet switch", "TSN switch"), zh=("工業交換機",))
    qs = build_queries(t, make_config([t]), TODAY, SETTINGS)
    assert qs[0].text == '"industrial Ethernet switch" (industrial OR OT OR factory) ("white paper" OR survey)'
    assert qs[0].fallback == '"industrial Ethernet switch" (industrial OR OT OR factory)'
    assert qs[1].text == '"TSN switch" (industrial OR OT OR factory) ("white paper" OR survey)'
    # Chinese: workbook modifiers + Chinese report terms, with a fallback
    assert qs[2].text == '"工業交換機" (工業) (標竿報告)'
    assert qs[2].fallback == '"工業交換機" (工業)'


def test_report_terms_come_from_workbook_not_settings():
    t = topic("TE-01", "Technology", en=("TSN",), zh=())
    cfg = make_config([t])
    cfg.query_rules = [r for r in RULES if r.scope != "報告型態"] + [
        QueryRule("報告型態", "優先保留：analyst report、forecast；其餘略")]
    [q] = build_queries(t, cfg, TODAY, SETTINGS)
    assert q.text == '"TSN" (industrial OR OT OR factory) ("analyst report" OR forecast)'


def test_technology_without_report_terms_has_no_fallback():
    s = SearchSettings((), ("industrial",), 3)
    t = topic("TE-01", "Technology", en=("TSN",), zh=("時間敏感網路",))
    cfg = make_config([t])
    cfg.query_rules = [r for r in RULES if r.scope != "報告型態"]
    qs = build_queries(t, cfg, TODAY, s)
    assert qs[0].text == '"TSN" (industrial)' and qs[0].fallback is None
    assert qs[1].text == '"時間敏感網路" (工業)' and qs[1].fallback is None


def test_report_terms_only_for_technology():
    t = topic("MT-01", "Market Trend", en=("TSN",), zh=("甲",))
    qs = build_queries(t, make_config([t]), TODAY, SETTINGS)
    assert all("survey" not in q.text and "標竿報告" not in q.text for q in qs)


def test_query_trimmed_to_max_length(monkeypatch):
    monkeypatch.setattr(search, "MAX_QUERY_CHARS", 40)
    t = topic("CP-01", "Key Competitor", en=("Cisco",), zh=())
    [q] = build_queries(t, make_config([t]), TODAY, SETTINGS)
    assert len(q.text) <= 40
    assert q.text.startswith('"Cisco"')


def test_trimming_drops_report_terms_before_modifiers(monkeypatch):
    t = topic("TE-01", "Technology", en=("TSN",), zh=())
    full = build_queries(t, make_config([t]), TODAY, SETTINGS)[0].text
    monkeypatch.setattr(search, "MAX_QUERY_CHARS", len(full) - 1)
    [q] = build_queries(t, make_config([t]), TODAY, SETTINGS)
    assert "factory" in q.text and "survey" not in q.text


# ---------- dates ----------

def test_months_ago():
    assert months_ago(date(2026, 11, 11), 12) == date(2025, 11, 11)
    assert months_ago(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert months_ago(date(2026, 1, 15), 24) == date(2024, 1, 15)


@pytest.mark.parametrize("raw, expected", [
    ("Mon, 10 Nov 2025 12:00:00 GMT", date(2025, 11, 10)),
    ("2026-03-01", date(2026, 3, 1)),
    ("2026-03-01T08:00:00Z", date(2026, 3, 1)),
    (None, None),
    ("", None),
    ("yesterday", None),
])
def test_parse_published(raw, expected):
    assert parse_published(raw) == expected


# ---------- topic selection ----------

def test_pick_topics_one_per_category():
    ts = [topic("MT-01", "Market Trend"), topic("MT-02", "Market Trend"),
          topic("TE-01", "Technology"), topic("CP-01", "Key Competitor"),
          topic("EV-01", "Industry Event"), topic("MT-09", "Market Trend", priority="P2")]
    assert [t.id for t in pick_topics(make_config(ts))] == ["MT-01", "TE-01", "CP-01"]


def test_pick_topics_by_ids():
    ts = [topic("MT-01", "Market Trend"), topic("TE-01", "Technology")]
    assert [t.id for t in pick_topics(make_config(ts), ids=["TE-01"])] == ["TE-01"]
    with pytest.raises(ValueError, match="XX-99"):
        pick_topics(make_config(ts), ids=["XX-99"])


# ---------- run_search ----------

def result(url, title="T", published=None, content="snippet"):
    return {"url": url, "title": title, "content": content, "published_date": published}


def test_run_search_saves_dedups_and_logs(engine):
    t = topic("MT-01", "Market Trend", en=("a",), zh=("甲",))
    tavily = FakeTavily([
        {"results": [
            result("https://www.x.com/r1?utm_source=a", published="2026-05-01"),
            result("https://x.com/r1/"),                                   # same as above
            result("https://x.com/old", published="2024-01-01"),          # older than 12 months
            result("not-a-url"),
        ], "usage": {"credits": 1}},
        {"results": [result("http://x.com/r1"), result("https://y.com/r2")]},  # r1 dup across queries
    ])
    s = run_search([t], make_config([t]), client=tavily, engine=engine, settings=SETTINGS, today=TODAY)

    assert (s.queries, s.returned, s.saved) == (2, 6, 2)
    assert (s.too_old, s.duplicate_in_run, s.invalid_url) == (1, 2, 1)
    assert tavily.calls[0]["start_date"] == "2025-11-11"

    with Session(engine) as session:
        reports = session.scalars(select(db.Report).order_by(db.Report.id)).all()
    assert [r.url for r in reports] == ["https://x.com/r1", "https://y.com/r2"]
    assert reports[0].published_at == date(2026, 5, 1)
    assert reports[0].source_domain == "x.com"
    assert reports[0].keyword_id == "MT-01" and reports[0].status == "new"
    assert reports[0].run_id == s.run_id

    log = db.recent_activity(run_id=s.run_id, engine=engine)
    assert [r.step for r in log] == ["search_run", "search_query", "search_query"]
    first_query = log[-1]
    assert (first_query.result_count, first_query.kept_count) == (4, 1)
    assert "too_old=1" in first_query.reason and "tavily credits: 1" in first_query.reason
    assert log[0].status == "ok"


def test_second_run_skips_urls_already_in_db(engine):
    t = topic("MT-01", "Market Trend", en=("a",), zh=())
    cfg = make_config([t])
    run_search([t], cfg, client=FakeTavily([{"results": [result("https://x.com/r1")]}]),
               engine=engine, settings=SETTINGS, today=TODAY)
    s = run_search([t], cfg, client=FakeTavily([{"results": [result("https://www.x.com/r1/")]}]),
                   engine=engine, settings=SETTINGS, today=TODAY)
    assert (s.saved, s.already_in_db) == (0, 1)


def test_event_uses_double_window(engine):
    t = topic("EV-01", "Industry Event", en=("Expo",), zh=())
    tavily = FakeTavily()
    run_search([t], make_config([t]), client=tavily, engine=engine, settings=SETTINGS, today=TODAY)
    assert tavily.calls[0]["start_date"] == "2024-11-11"


def test_failed_query_logged_and_run_continues(engine):
    class Flaky(FakeTavily):
        def search(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                raise TimeoutError("slow")
            return {"results": [result("https://z.com/ok")]}

    t = topic("MT-01", "Market Trend", en=("a", "b"), zh=())
    s = run_search([t], make_config([t]), client=Flaky(), engine=engine, settings=SETTINGS, today=TODAY)
    assert (s.failed_queries, s.saved) == (1, 1)
    log = db.recent_activity(run_id=s.run_id, engine=engine)
    errors = [r for r in log if r.status == "error"]
    assert any("TimeoutError" in (r.error or "") for r in errors)
    assert log[0].step == "search_run" and log[0].status == "error"  # run summary flags failures


def test_fatal_error_stops_run(engine):
    class InvalidAPIKeyError(Exception):
        pass

    t = topic("MT-01", "Market Trend", en=("a", "b"), zh=())
    tavily = FakeTavily(exc=InvalidAPIKeyError("bad key tvly-SECRET123"))
    with pytest.raises(SearchError):
        run_search([t], make_config([t]), client=tavily, engine=engine, settings=SETTINGS, today=TODAY)
    assert len(tavily.calls) == 1  # did not try the second query
    log = db.recent_activity(engine=engine)
    assert all("tvly-SECRET123" not in (r.error or "") for r in log)  # key masked
    assert log[0].step == "search_run" and "stopped" in log[0].error


def test_excluded_domains_sent_and_filtered(engine):
    t = topic("MT-01", "Market Trend", en=("a",), zh=())
    tavily = FakeTavily([{"results": [
        result("https://tw.linkedin.com/posts/1"),     # subdomain of excluded domain
        result("https://www.youtube.com/watch?v=1"),
        result("https://notlinkedin.com/a"),           # different domain, kept
    ]}])
    s = run_search([t], make_config([t]), client=tavily, engine=engine, settings=SETTINGS, today=TODAY)
    assert tavily.calls[0]["exclude_domains"] == ["linkedin.com", "youtube.com"]
    assert (s.excluded_domain, s.saved) == (2, 1)
    q = [r for r in db.recent_activity(run_id=s.run_id, engine=engine) if r.step == "search_query"][0]
    assert "excluded=2" in q.reason


def test_technology_fallback_when_too_few_results(engine):
    t = topic("TE-01", "Technology", en=("TSN",), zh=())
    tavily = FakeTavily([
        {"results": [result("https://a.com/1"), result("https://a.com/2")]},  # 2 < 3
        {"results": [result("https://a.com/3"), result("https://a.com/1")]},  # fallback
    ])
    s = run_search([t], make_config([t]), client=tavily, engine=engine, settings=SETTINGS, today=TODAY)
    assert len(tavily.calls) == 2
    assert "white paper" in tavily.calls[0]["query"]
    assert "white paper" not in tavily.calls[1]["query"]
    assert s.fallback_topics == ["TE-01"] and s.saved == 3
    steps = [r.step for r in reversed(db.recent_activity(run_id=s.run_id, engine=engine))]
    assert steps == ["search_query", "search_fallback", "search_query", "search_run"]
    fb = [r for r in db.recent_activity(run_id=s.run_id, engine=engine) if r.step == "search_fallback"][0]
    assert fb.result_count == 2 and "< 3" in fb.reason


def test_technology_no_fallback_when_enough_results(engine):
    t = topic("TE-01", "Technology", en=("TSN",), zh=())
    tavily = FakeTavily([{"results": [result(f"https://a.com/{i}") for i in range(3)]}])
    s = run_search([t], make_config([t]), client=tavily, engine=engine, settings=SETTINGS, today=TODAY)
    assert len(tavily.calls) == 1 and s.fallback_topics == []


def test_fallback_counts_results_already_in_db(engine):
    # A second run must not re-trigger the fallback just because URLs were saved before.
    t = topic("TE-01", "Technology", en=("TSN",), zh=())
    cfg = make_config([t])
    page = {"results": [result(f"https://a.com/{i}") for i in range(3)]}
    run_search([t], cfg, client=FakeTavily([page]), engine=engine, settings=SETTINGS, today=TODAY)
    tavily = FakeTavily([page])
    s = run_search([t], cfg, client=tavily, engine=engine, settings=SETTINGS, today=TODAY)
    assert len(tavily.calls) == 1 and s.fallback_topics == []


def test_non_technology_never_falls_back(engine):
    t = topic("MT-01", "Market Trend", en=("a",), zh=())
    tavily = FakeTavily([{"results": []}])
    s = run_search([t], make_config([t]), client=tavily, engine=engine, settings=SETTINGS, today=TODAY)
    assert len(tavily.calls) == 1 and s.fallback_topics == []


def test_missing_key_logged(engine, monkeypatch):
    monkeypatch.setattr(search, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    t = topic("MT-01", "Market Trend")
    with pytest.raises(SearchError, match="TAVILY_API_KEY"):
        run_search([t], make_config([t]), engine=engine, settings=SETTINGS, today=TODAY)
    [row] = db.recent_activity(engine=engine)
    assert row.status == "error"


def test_chinese_technology_query_falls_back_too(engine):
    t = topic("TE-01", "Technology", en=(), zh=("工業交換機",))
    tavily = FakeTavily([{"results": [result("https://a.com/1")]}, {"results": []}])
    s = run_search([t], make_config([t]), client=tavily, engine=engine, settings=SETTINGS, today=TODAY)
    assert [c["query"] for c in tavily.calls] == ['"工業交換機" (工業) (標竿報告)', '"工業交換機" (工業)']
    assert s.fallback_topics == ["TE-01"]


# ---------- exclude_existing_reports ----------

def _add_report(engine, url, domain, status="new"):
    with Session(engine) as session, session.begin():
        session.add(db.Report(url=url, source_domain=domain, status=status))


def test_exclude_existing_marks_but_keeps_rows(engine):
    _add_report(engine, "https://facebook.com/p/1", "facebook.com")
    _add_report(engine, "https://tw.linkedin.com/p/2", "tw.linkedin.com")
    _add_report(engine, "https://example.com/r", "example.com")
    settings = SearchSettings(("facebook.com", "linkedin.com"), ("industrial",), 3)

    ids = search.exclude_existing_reports(settings, engine=engine, run_id="r1")
    assert len(ids) == 2
    with Session(engine) as session:
        rows = {r.source_domain: r for r in session.scalars(select(db.Report))}
    assert len(rows) == 3  # nothing deleted
    assert rows["facebook.com"].status == "excluded"
    assert rows["facebook.com"].status_reason == "社群網站，依設定排除"
    assert rows["example.com"].status == "new"
    [log] = db.recent_activity(run_id="r1", engine=engine)
    assert log.step == "exclude_existing" and log.result_count == 2

    # default listing hides excluded rows; the full listing still has them
    assert [r.source_domain for r in db.list_reports(engine=engine)] == ["example.com"]
    assert len(db.list_reports(include_excluded=True, engine=engine)) == 3

    # running again changes nothing
    assert search.exclude_existing_reports(settings, engine=engine) == []


def test_query_limit_stops_search_and_is_logged(engine):
    topics = [topic("MT-01", "Market Trend", en=("a", "b"), zh=("甲",)),
              topic("MT-02", "Market Trend", en=("c",), zh=())]
    tavily = FakeTavily()
    s = run_search(topics, make_config(topics), client=tavily, engine=engine, settings=SETTINGS,
                   today=TODAY, max_queries=2)
    assert s.queries == 2 and len(tavily.calls) == 2
    assert s.stopped_at_query_limit and s.skipped_topics == ["MT-02"]
    run_row = [r for r in db.recent_activity(run_id=s.run_id, engine=engine) if r.step == "search_run"][0]
    assert run_row.status == "error" and "query limit 2 reached" in run_row.error
    assert "MT-02" in run_row.reason
