"""Full report, part A: content type labels (docs/features/full_report.feature, FR-01 ... FR-19).

Backend and API tests. Everything runs on temporary SQLite files with a fake AI client and a login account made
up at run time: no network, no cost, no real data. The front-end tests are in web/src (Vitest) and web/e2e.

INTERFACE CONTRACT (what these tests check; the implementation follows it)
==========================================================================

Database (all nullable; init_db / migrate add them to an older database)
    reports.content_type          auto value: 'full_report' | 'news' | 'short_article' | NULL (not judged)
    reports.report_access         auto value: 'free' | 'form_required' | 'paid' | 'failed' | 'unknown' | NULL.
                                  Part A never writes it (NULL); part B and C do.
    report_curation.user_content_type, report_curation.user_report_access   the client's choice; NULL = automatic.

Effective values
    type    = user_content_type, else content_type (NULL stays NULL = "not judged", shown as 未判斷 in filters).
    access  exists only while the effective type is 'full_report'; then = user_report_access, else report_access,
            else 'unknown'. For any other type the effective access is null (the stored user value is kept, FR-16).

Filter step (src/mir/filter.py)
    The Haiku verdict has a required field content_type, an enum of the three values, decided in the SAME call
    (no second AI call). The JSON schema lists it in "properties" (with the enum) and in "required".
    FilterVerdict stays extra="forbid". A missing, empty, differently written ('Full Report', 'FULL_REPORT',
    ' news'), wrongly typed or unknown value ('Webinar') is a VerdictError like any other bad answer: the error is
    logged to activity_log (status error) and reports.filter_error, nothing else is written for the report, it stays
    unfiltered and the next run tries it again. A refilter writes only the auto value; report_curation is untouched.
    The product-page rule is unchanged (a 產品頁 stays 低). The type never changes the relevance.

Curation (src/mir/curation.py, routes_curate.py)
    FIELD_CONTENT_TYPE = "content_type", FIELD_REPORT_ACCESS = "report_access" (history field names and the keys of
    PUT /api/reports/{id}/classification). ALLOWED_VALUES for them are the enums above; access also accepts 'unknown'.
    PUT /api/reports/{id}/classification (same write route: require_session, require_same_origin, require_json,
    extra="forbid") accepts content_type and report_access besides library and category:
        a string sets the field (a value equal to the auto value is still stored: the client confirmed it),
        null goes back to automatic, a field left out stays. A value outside the lists is 422 (参數錯誤).
        report_access is checked against the effective type AFTER the same request is applied: setting it while the
        effective type is not 'full_report' is 422 with a reason ({"detail": <reason>, "code":
        "curate.access_needs_full_report"}) and NOTHING of that request is saved. null (back to automatic) is always
        allowed. Changing the type away from 'full_report' keeps the stored user_report_access (FR-16).
    Every changed field adds one curation_history row (field = "content_type" / "report_access", old and new = the
    stored user values, NULL = automatic) and ONE activity_log row of step "curate_classify" whose reason contains
    "content_type: <old|auto> -> <new|auto> (effective: <value>)" (same style as category), in the same transaction
    style as category. The same value again changes nothing: changed false, no history, no activity.

Curation state (every curation response and the "curation" object of every curation list item)
    "content_type":  {"value": effective, "auto": reports.content_type, "user": stored user value}
    "report_access": {"value": effective (null unless the effective type is full_report), "auto": reports.report_access,
                      "user": stored user value (kept even while the type is not full_report)}

List endpoints GET /api/curation/reports and GET /api/reports
    new query parameters content_type = full_report | news | short_article | none (none = effective type is NULL)
    and access = free | form_required | paid | failed | unknown; both compare the EFFECTIVE values (manual wins);
    access only ever matches reports whose effective type is full_report. Any other value (wrong case, spaces, empty,
    'Webinar') is 422. Default order: effective full_report first, then created_at desc, id desc (FR-08), on both lists.
    Items (list items and the detail GET /api/reports/{id}) also carry top-level "content_type" and "report_access":
    the EFFECTIVE values (strings or null).

Export (metadata.csv): two new columns at the END, after 授權範圍: 「類型」 = 'Full Report' / 'News' / 'Short Article'
    (empty when not judged), 「取得方式」 = 免費下載 / 需提供個人資料 / 需付費 / 取得失敗 / 未確認 (empty unless the
    effective type is Full Report); both are the effective values.

Front end (checked by the Vitest and Playwright tests; the data shapes above are what the pages read)
    Types: Curation gets content_type and report_access as CuratedField ({value, auto, user}); ReportListItem gets
        content_type and report_access (effective strings or null). The sample helper curation() in web/src/test/samples.ts
        needs the two fields (or the type makes them optional); the new tests build their own with test/fullReportSamples.ts.
    Card (CurateCard): chip data-testid="content-type-chip" (CHIP, text Full Report / News / Short Article in both
        languages) when the effective type exists; data-testid="report-access-chip" only for a Full Report: CHIP_WARN
        (bg-warn-base/16 text-warn) for form_required, paid, failed; CHIP (bg-chip) for free and unknown. Read from
        item.curation, so a saved change shows at once. No type: no chip.
    Controls (CurationControls): select 類型 / Type with options auto, full_report, news, short_article (labels: the auto
        option is 自動（News）, and 自動（未判斷） / Auto (Not classified) when there is no auto type); select 取得方式 /
        Access, only while the effective type is full_report, options auto, free, form_required, paid, failed, unknown
        (auto option is 自動（未確認） when the auto access is null). PUT body {content_type} or {report_access}, null for
        auto. Same behaviour as the library and subfolder selects: manual mark (the existing curate.manual text, 人工 /
        Manual), tick, success toast, error + select back to the old value + no toast on a failed save.
    Filters (lib/curateFilters.ts, ReportFilterBar with curate): fields contentType (full_report | news | short_article |
        none | null) and access (the five values | null); address and API parameters content_type and access; values
        outside the lists are ignored; selects 類型 / Type (options 全部/All, the three types, 未判斷 / Not classified)
        and 取得方式 / Access (全部/All and the five labels); onChange({contentType}) and onChange({access}).
    Labels: access zh 免費下載 / 需提供個人資料 / 需付費 / 取得失敗 / 未確認, en Free download / Personal data required /
        Paid / Retrieval failed / Not checked; i18n keys in both zh.ts and en.ts (the key names are free).
    Detail page: data-testid="detail-content-type" (label of the effective type) and data-testid="detail-report-access"
        (only for a Full Report), from the detail response's content_type and report_access.
    The toast of a type or access change is any one success toast (the existing 分類已儲存 kind is fine).
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from mir import db
from mir.filter import VerdictError, check_relevance, parse_verdict, verdict_schema
from mir.quality import newsletter_eligible
from mir.summarize import select_for_summary
from tests.test_curate_api import (CSRF, LIST_URL, account, activity, add_report, adopt, classify,  # noqa: F401
                                   client, csv_rows, curation_list, export_zip, history, ids, make_client,
                                   make_old_db, mir_db, pair, run_migrate, snapshot, sqlite_url, zip_texts)
from tests.test_filter import REL_CONFIG, SETTINGS, FakeClient
from tests.test_filter import add_report as add_filter_report

TYPES = ("full_report", "news", "short_article")
ACCESS = ("free", "form_required", "paid", "failed", "unknown")


# ---------- helpers ----------

def ct_verdict(content_type="news", *, relevance="高", rtype="新聞稿", topics=("MT-01",),
               lines=("SW",), reason="測試理由", omit_type=False) -> str:
    """One Haiku answer as the fake client returns it, with the new content_type field."""
    data = {"relevance": relevance, "reason": reason, "topic_ids": list(topics), "product_lines": list(lines),
            "report_type": rtype}
    if not omit_type:
        data["content_type"] = content_type
    return json.dumps(data, ensure_ascii=False)


def run_filter(engine, client, **kw):
    return check_relevance(REL_CONFIG, SETTINGS, engine=engine, client=client, run_id="r1", **kw)


def stored(engine, rid: int) -> db.Report:
    with Session(engine) as session:
        return session.get(db.Report, rid)


def state(client, rid: int = 1) -> dict:
    r = client.get(f"/api/reports/{rid}/curation")
    assert r.status_code == 200, r.text
    return r.json()["curation"]


def put(client, body: dict, rid: int | str = 1):
    return classify(client, body, rid)


def listed(client, url: str = LIST_URL, **params) -> list[int]:
    r = client.get(url, params=params)
    assert r.status_code == 200, r.text
    return ids(r.json())


def errors_of(engine, run_id: str = "r1") -> list:
    return [a for a in db.recent_activity(run_id=run_id, engine=engine) if a.status == "error"]


def seed_mixed(client) -> None:
    """2 Full Report (1, 2), 3 News (3, 4, 5), 1 Short Article (6), 1 not judged (7); day of created_at = id."""
    for rid, kind in ((1, "full_report"), (2, "full_report"), (3, "news"), (4, "news"), (5, "news"),
                      (6, "short_article"), (7, None)):
        add_report(client, rid, content_type=kind)


# ======================================================================
# FR-01 ... FR-06: the AI judges the type in the relevance step
# ======================================================================

@pytest.fixture
def filter_engine(client):
    """The temporary database of the API client, so the filter step and the API see the same rows."""
    return client.app.state.engine


def test_fr01_white_paper_announcement_is_full_report_in_one_ai_call(client, filter_engine):
    rid = add_filter_report(filter_engine, title="2026 OT 資安白皮書新聞稿",
                            text="Press release: our 2026 OT security white paper. Download the white paper. " * 5)
    fake = FakeClient(ct_verdict("full_report"))
    run_filter(filter_engine, fake)
    r = stored(filter_engine, rid)
    assert r.content_type == "full_report"
    assert r.report_access is None                       # part A never decides how the report is obtained
    assert len(fake.messages.calls) == 1                 # the type came with the relevance answer: no extra call
    got = state(client, rid)
    assert got["content_type"] == pair("full_report", "full_report", None)
    assert got["report_access"] == pair("unknown", None, None)   # "未確認" until part B / C


def test_fr01_the_answer_schema_asks_for_the_three_types(filter_engine):
    add_filter_report(filter_engine)
    fake = FakeClient(ct_verdict("news"))
    run_filter(filter_engine, fake)
    schema = fake.messages.calls[0]["output_config"]["format"]["schema"]
    assert schema["properties"]["content_type"]["enum"] == list(TYPES)
    assert "content_type" in schema["required"] and schema["additionalProperties"] is False
    assert verdict_schema(REL_CONFIG)["properties"]["content_type"]["enum"] == list(TYPES)


@pytest.mark.parametrize("kind, content", [
    ("news", "某廠商推出新款工業交換器的新聞稿 industrial switch launch press release"),
    ("news", "兩家公司宣布合作的公告 two companies announce a partnership"),
    ("short_article", "一篇 800 字的部落格觀點文章 blog opinion " * 20),
    ("short_article", "一篇短篇市場分析，沒有對應完整報告 short market analysis"),
])
def test_fr02_news_and_blog_posts_keep_the_type_the_ai_gave(filter_engine, kind, content):
    rid = add_filter_report(filter_engine, text=content)
    run_filter(filter_engine, FakeClient(ct_verdict(kind)))
    assert stored(filter_engine, rid).content_type == kind


def test_fr02_all_three_types_are_accepted_by_the_parser():
    for kind in TYPES:
        assert parse_verdict(ct_verdict(kind), REL_CONFIG).content_type == kind


def test_fr03_product_page_rule_is_unchanged_and_type_is_news(filter_engine):
    v = parse_verdict(ct_verdict("news", relevance="中", rtype="產品頁"), REL_CONFIG)
    assert v.relevance == "低" and "產品頁一律判低" in v.reason and v.content_type == "news"
    rid = add_filter_report(filter_engine, title="Product page")
    run_filter(filter_engine, FakeClient(ct_verdict("news", relevance="高", rtype="產品頁")))
    r = stored(filter_engine, rid)
    assert (r.relevance_level, r.content_type, r.report_type) == ("低", "news", "產品頁")


def test_fr03_a_product_page_labelled_full_report_is_still_low(filter_engine):
    rid = add_filter_report(filter_engine, title="Product page with a download")
    run_filter(filter_engine, FakeClient(ct_verdict("full_report", relevance="中", rtype="產品頁")))
    assert stored(filter_engine, rid).relevance_level == "低"


def test_fr04_a_low_full_report_stays_low_and_is_neither_summarized_nor_in_the_newsletter(client, filter_engine):
    low = add_filter_report(filter_engine, title="low full report")
    high = add_filter_report(filter_engine, title="high news")
    run_filter(filter_engine, FakeClient(ct_verdict("full_report", relevance="低", topics=()),
                                         ct_verdict("news", relevance="高")))
    r = stored(filter_engine, low)
    assert (r.relevance_level, r.content_type) == ("低", "full_report")
    with Session(filter_engine) as session:
        picked = [x.id for x in select_for_summary(session, ("高", "中"))]
    assert picked == [high]                              # being a Full Report does not get a report summarized
    with Session(filter_engine) as session, session.begin():
        session.get(db.Report, low).status = db.STATUS_SUMMARIZED
        session.get(db.Report, low).summary = "已有摘要"
    assert newsletter_eligible(stored(filter_engine, low)) is False


def test_fr04_a_manual_full_report_does_not_change_relevance_or_eligibility(client):
    add_report(client, 1, relevance_level="低", content_type="news")
    assert put(client, {"content_type": "full_report"}).status_code == 200
    item = curation_list(client, relevance="低")["items"][0]
    assert item["relevance_level"] == "低" and item["newsletter_eligible"] is False
    assert item["curation"]["content_type"]["value"] == "full_report"


@pytest.mark.parametrize("bad", ["Webinar", "Full Report", "FULL_REPORT", "News", "news ", " news", "short article",
                                 "", None, 5, ["news"], {"type": "news"}], ids=repr)
def test_fr05_an_unknown_type_is_a_filter_error_nothing_is_written_and_it_is_retried(client, filter_engine, bad):
    rid = add_filter_report(filter_engine, title=f"bad {bad!r}")
    run_filter(filter_engine, FakeClient(ct_verdict(bad)))
    r = stored(filter_engine, rid)
    assert r.content_type is None and r.relevance_level is None and r.status == "new"
    assert r.topic_ids is None and r.report_type is None and r.filter_prompt_version is None
    assert "content_type" in r.filter_error
    assert len(errors_of(filter_engine)) == 1            # shown on the 即時動態 page like any filter error
    # the next run asks again and keeps the good answer
    run_filter(filter_engine, FakeClient(ct_verdict("short_article")))
    again = stored(filter_engine, rid)
    assert again.content_type == "short_article" and again.relevance_level == "高" and again.filter_error is None


def test_fr05_a_missing_type_is_the_same_error(filter_engine):
    rid = add_filter_report(filter_engine)
    run_filter(filter_engine, FakeClient(ct_verdict(omit_type=True)))
    r = stored(filter_engine, rid)
    assert r.content_type is None and r.relevance_level is None and "content_type" in r.filter_error
    with pytest.raises(VerdictError):
        parse_verdict(ct_verdict(omit_type=True), REL_CONFIG)


def test_fr05_other_reports_in_the_same_run_are_still_saved(filter_engine):
    bad = add_filter_report(filter_engine, title="bad")
    good = add_filter_report(filter_engine, title="good")
    s = run_filter(filter_engine, FakeClient(ct_verdict("Webinar"), ct_verdict("news")))
    assert s.counts["error"] == 1
    assert stored(filter_engine, bad).content_type is None
    assert stored(filter_engine, good).content_type == "news"


def test_fr06_an_old_report_has_no_type_and_is_found_by_the_not_judged_filter(client):
    add_report(client, 1)                                        # filtered before the change: no content_type
    add_report(client, 2, content_type="news")
    got = state(client, 1)
    assert got["content_type"] == pair(None, None, None)
    assert got["report_access"] == pair(None, None, None)        # no type, so no access either
    assert listed(client, content_type="none") == [1]
    item = curation_list(client)["items"]
    assert {i["id"]: i["content_type"] for i in item} == {1: None, 2: "news"}
    assert {i["id"]: i["report_access"] for i in item} == {1: None, 2: None}


def test_fr06_an_older_database_gets_the_new_columns_from_init_db_and_migrate(tmp_path):
    path = tmp_path / "old.db"
    make_old_db(path)                                            # reports and activity_log as before s21
    engine = db.init_db(create_engine(sqlite_url(path)))
    insp = inspect(engine)
    assert {"content_type", "report_access"} <= {c["name"] for c in insp.get_columns("reports")}
    assert {"user_content_type", "user_report_access"} <= {c["name"] for c in insp.get_columns("report_curation")}
    with Session(engine) as session:
        assert session.get(db.Report, 1).content_type is None    # the old report is untouched
    engine.dispose()
    other = tmp_path / "old2.db"
    make_old_db(other)
    code, out = run_migrate(other)
    assert code == 0, out
    con = sqlite3.connect(other)
    try:
        cols = {row[1] for row in con.execute("PRAGMA table_info(reports)")}
        curated = {row[1] for row in con.execute("PRAGMA table_info(report_curation)")}
    finally:
        con.close()
    assert {"content_type", "report_access"} <= cols and {"user_content_type", "user_report_access"} <= curated


# ======================================================================
# FR-07 ... FR-09: filter and order the lists
# ======================================================================

def test_fr07_the_type_filter_shows_only_that_type_on_the_curation_list(client):
    seed_mixed(client)
    assert sorted(listed(client, content_type="full_report")) == [1, 2]
    assert sorted(listed(client, content_type="news")) == [3, 4, 5]
    assert sorted(listed(client, content_type="short_article")) == [6]
    assert listed(client, content_type="none") == [7]
    body = curation_list(client, content_type="full_report")
    assert body["total"] == 2 and len(body["items"]) == 2


def test_fr07_the_same_filter_works_on_the_plain_report_list(client):
    seed_mixed(client)
    assert sorted(listed(client, "/api/reports", content_type="full_report")) == [1, 2]
    assert listed(client, "/api/reports", content_type="none") == [7]
    assert client.get("/api/reports", params={"content_type": "full_report"}).json()["total"] == 2


def test_fr07_the_filter_uses_the_effective_value_so_a_manual_choice_wins(client):
    seed_mixed(client)
    assert put(client, {"content_type": "full_report"}, 3).status_code == 200      # News -> Full Report
    assert put(client, {"content_type": "news"}, 1).status_code == 200            # Full Report -> News
    assert put(client, {"content_type": "short_article"}, 7).status_code == 200   # not judged -> Short Article
    assert sorted(listed(client, content_type="full_report")) == [2, 3]
    assert sorted(listed(client, content_type="news")) == [1, 4, 5]
    assert listed(client, content_type="none") == []
    assert sorted(listed(client, "/api/reports", content_type="full_report")) == [2, 3]


def test_fr07_the_filter_combines_with_the_other_filters_and_counts_in_total(client):
    seed_mixed(client)
    add_report(client, 8, content_type="full_report", relevance_level="低")
    both = curation_list(client, content_type="full_report", relevance="低")
    assert ids(both) == [8] and both["total"] == 1
    assert listed(client, content_type="full_report", relevance="高") == [2, 1]
    assert listed(client, content_type="news", relevance="低") == []


@pytest.mark.parametrize("value", ["Webinar", "Full Report", "FULL_REPORT", "News", "NONE", "None", "full_report ",
                                   " full_report", "", "full_report,news", "'; DROP TABLE reports; --", "0",
                                   "../../etc/passwd", "full_report\n"])
@pytest.mark.parametrize("url", [LIST_URL, "/api/reports"])
def test_fr07_a_type_that_is_not_in_the_list_is_422_and_nothing_is_returned(client, url, value):
    add_report(client, 1, content_type="news")
    r = client.get(url, params={"content_type": value})
    assert r.status_code == 422, r.text
    assert "items" not in r.json()


def test_fr08_full_report_comes_first_then_newest_found_first(client):
    add_report(client, 1, content_type="full_report", created_at=datetime(2026, 12, 1, 9, 0))       # 12/01
    add_report(client, 2, content_type="news", created_at=datetime(2026, 12, 5, 9, 0))              # 12/05
    add_report(client, 3, content_type="full_report", created_at=datetime(2026, 12, 3, 9, 0))
    add_report(client, 4, content_type="short_article", created_at=datetime(2026, 12, 4, 9, 0))
    add_report(client, 5, content_type=None, created_at=datetime(2026, 12, 6, 9, 0))
    assert listed(client) == [3, 1, 5, 2, 4]             # Full Reports (newest first), then everyone else newest first
    assert listed(client, "/api/reports") == [3, 1, 5, 2, 4]


def test_fr08_a_manual_full_report_also_goes_first(client):
    add_report(client, 1, content_type="news", created_at=datetime(2026, 12, 1, 9, 0))
    add_report(client, 2, content_type="news", created_at=datetime(2026, 12, 5, 9, 0))
    assert listed(client) == [2, 1]
    assert put(client, {"content_type": "full_report"}, 1).status_code == 200
    assert listed(client) == [1, 2]
    assert listed(client, "/api/reports") == [1, 2]
    assert put(client, {"content_type": None}, 1).status_code == 200
    assert listed(client) == [2, 1]


def test_fr08_the_same_created_time_falls_back_to_the_newer_id_and_pages_do_not_overlap(client):
    same = datetime(2026, 12, 1, 9, 0)
    for rid, kind in ((1, "news"), (2, "full_report"), (3, "news"), (4, "full_report"), (5, "news"), (6, "full_report")):
        add_report(client, rid, content_type=kind, created_at=same)
    everything = listed(client)
    assert everything == [6, 4, 2, 5, 3, 1]
    paged = [i for page in (1, 2, 3) for i in listed(client, page=page, page_size=2)]
    assert paged == everything                            # no report twice, none missing, across page borders


def test_fr09_the_access_filter_shows_the_reports_with_that_access(client):
    seed_mixed(client)
    assert put(client, {"report_access": "form_required"}, 2).status_code == 200
    assert listed(client, access="form_required") == [2]
    assert listed(client, "/api/reports", access="form_required") == [2]
    assert listed(client, access="unknown") == [1]       # the other Full Report was never checked
    assert listed(client, access="paid") == [] and listed(client, access="free") == []
    assert curation_list(client, access="form_required")["total"] == 1


def test_fr09_only_a_full_report_has_an_access_so_other_types_never_match(client):
    seed_mixed(client)
    assert put(client, {"report_access": "paid"}, 1).status_code == 200
    assert put(client, {"content_type": "news"}, 1).status_code == 200      # the stored "paid" is kept (FR-16)
    assert listed(client, access="paid") == []
    assert listed(client, access="unknown") == [2]        # News, Short Article and not judged never match "unknown"
    assert listed(client, content_type="news", access="unknown") == []


def test_fr09_the_automatic_access_counts_until_the_client_chooses(client):
    add_report(client, 1, content_type="full_report", report_access="free")
    add_report(client, 2, content_type="full_report", report_access="failed")
    assert listed(client, access="free") == [1] and listed(client, access="failed") == [2]
    assert put(client, {"report_access": "paid"}, 1).status_code == 200
    assert listed(client, access="free") == [] and listed(client, access="paid") == [1]
    assert put(client, {"report_access": None}, 1).status_code == 200
    assert listed(client, access="free") == [1]


@pytest.mark.parametrize("value", ["Paid", "PAID", "free ", " free", "", "open", "need_form", "none", "unknown,paid",
                                   "免費下載", "'; --"])
@pytest.mark.parametrize("url", [LIST_URL, "/api/reports"])
def test_fr09_an_access_that_is_not_in_the_list_is_422(client, url, value):
    add_report(client, 1, content_type="full_report")
    assert client.get(url, params={"access": value}).status_code == 422


# ======================================================================
# FR-10: what the card, the detail page and the API show
# ======================================================================

def test_fr10_every_item_carries_the_effective_type_and_access_and_the_three_part_state(client):
    add_report(client, 1, content_type="full_report")
    add_report(client, 2, content_type="news")
    add_report(client, 3, content_type="full_report", report_access="free")
    put(client, {"content_type": "full_report", "report_access": "failed"}, 2)
    items = {i["id"]: i for i in curation_list(client)["items"]}
    assert (items[1]["content_type"], items[1]["report_access"]) == ("full_report", "unknown")
    assert (items[2]["content_type"], items[2]["report_access"]) == ("full_report", "failed")
    assert (items[3]["content_type"], items[3]["report_access"]) == ("full_report", "free")
    assert items[2]["curation"]["content_type"] == pair("full_report", "news", "full_report")
    assert items[2]["curation"]["report_access"] == pair("failed", None, "failed")
    assert items[3]["curation"]["report_access"] == pair("free", "free", None)
    assert items[1]["curation"]["content_type"] == pair("full_report", "full_report", None)


def test_fr10_the_detail_and_the_plain_list_show_type_and_access(client):
    add_report(client, 1, content_type="full_report")
    add_report(client, 2, content_type="short_article")
    put(client, {"report_access": "form_required"}, 1)
    detail = client.get("/api/reports/1").json()
    assert (detail["content_type"], detail["report_access"]) == ("full_report", "form_required")
    plain = {i["id"]: i for i in client.get("/api/reports").json()["items"]}
    assert (plain[1]["content_type"], plain[1]["report_access"]) == ("full_report", "form_required")
    assert (plain[2]["content_type"], plain[2]["report_access"]) == ("short_article", None)
    assert client.get("/api/reports/2").json()["report_access"] is None


# ======================================================================
# FR-11 ... FR-14, FR-16: change type and access by hand
# ======================================================================

def test_fr11_changing_the_type_saves_a_history_row_and_an_activity_row(client, mir_db):
    add_report(client, 1, content_type="news")
    reports_before = snapshot(mir_db)["reports"]
    r = put(client, {"content_type": "full_report"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"] is True and body["warnings"] == []
    assert body["curation"]["content_type"] == pair("full_report", "news", "full_report")
    assert body["curation"]["report_access"] == pair("unknown", None, None)
    assert [(h["field"], h["old_value"], h["new_value"]) for h in history(client)] == [
        ("content_type", None, "full_report")]
    rows = activity(client, "curate_classify")
    assert len(rows) == 1 and "report_id=1" in rows[0].reason
    assert "content_type: auto -> full_report (effective: full_report)" in rows[0].reason
    assert snapshot(mir_db)["reports"] == reports_before   # the automatic value is never overwritten


@pytest.mark.parametrize("kind", TYPES)
def test_fr11_every_type_can_be_chosen_and_a_value_equal_to_the_auto_one_is_stored(client, kind):
    add_report(client, 1, content_type="news")
    r = put(client, {"content_type": kind})
    assert r.status_code == 200 and r.json()["changed"] is True
    assert r.json()["curation"]["content_type"] == pair(kind, "news", kind)


def test_fr11_choosing_the_same_value_again_changes_nothing(client):
    add_report(client, 1, content_type="news")
    put(client, {"content_type": "full_report"})
    again = put(client, {"content_type": "full_report"})
    assert again.status_code == 200 and again.json()["changed"] is False
    assert len(history(client)) == 1 and len(activity(client, "curate_classify")) == 1


def test_fr11_a_report_that_was_never_judged_can_be_given_a_type(client):
    add_report(client, 1)
    r = put(client, {"content_type": "short_article"})
    assert r.json()["curation"]["content_type"] == pair("short_article", None, "short_article")


def test_fr11_type_and_library_can_change_in_one_request_with_one_history_row_each(client):
    add_report(client, 1, content_type="news")
    r = put(client, {"content_type": "full_report", "category": "Technology"})
    assert r.status_code == 200
    assert sorted(h["field"] for h in history(client)) == ["category", "content_type"]
    assert len(activity(client, "curate_classify")) == 1


def test_fr12_choosing_auto_again_removes_the_manual_value(client):
    add_report(client, 1, content_type="news")
    put(client, {"content_type": "full_report"})
    r = put(client, {"content_type": None})
    assert r.status_code == 200 and r.json()["changed"] is True
    assert r.json()["curation"]["content_type"] == pair("news", "news", None)
    assert [(h["field"], h["old_value"], h["new_value"]) for h in history(client)][0] == (
        "content_type", "full_report", None)
    assert "content_type: full_report -> auto (effective: news)" in activity(client, "curate_classify")[-1].reason
    assert put(client, {"content_type": None}).json()["changed"] is False       # already automatic


def test_fr13_a_new_filter_run_updates_the_auto_value_but_not_the_manual_one(client, filter_engine):
    rid = add_filter_report(filter_engine, title="to be refiltered")
    run_filter(filter_engine, FakeClient(ct_verdict("short_article")))
    put(client, {"content_type": "full_report"}, rid)
    refiltered = check_relevance(REL_CONFIG, SETTINGS, engine=filter_engine, refilter=True, run_id="r2",
                                 client=FakeClient(ct_verdict("news")))
    assert refiltered.counts["error"] == 0
    assert stored(filter_engine, rid).content_type == "news"                    # the automatic value moved
    assert state(client, rid)["content_type"] == pair("full_report", "news", "full_report")
    assert put(client, {"content_type": None}, rid).json()["curation"]["content_type"]["value"] == "news"


def test_fr13_a_refilter_with_a_bad_type_keeps_the_old_auto_value(client, filter_engine):
    rid = add_filter_report(filter_engine, title="refilter fails")
    run_filter(filter_engine, FakeClient(ct_verdict("news")))
    check_relevance(REL_CONFIG, SETTINGS, engine=filter_engine, refilter=True, run_id="r2",
                    client=FakeClient(ct_verdict("Webinar")))
    assert stored(filter_engine, rid).content_type == "news"
    assert errors_of(filter_engine, "r2")


def test_fr14_changing_the_access_of_a_full_report_saves_history(client):
    add_report(client, 1, content_type="full_report")
    r = put(client, {"report_access": "form_required"})
    assert r.status_code == 200, r.text
    assert r.json()["curation"]["report_access"] == pair("form_required", None, "form_required")
    assert [(h["field"], h["old_value"], h["new_value"]) for h in history(client)] == [
        ("report_access", None, "form_required")]
    assert "report_access: auto -> form_required (effective: form_required)" in (
        activity(client, "curate_classify")[-1].reason)


@pytest.mark.parametrize("value", ACCESS)
def test_fr14_every_one_of_the_five_values_can_be_chosen(client, value):
    add_report(client, 1, content_type="full_report")
    got = put(client, {"report_access": value}).json()["curation"]["report_access"]
    assert got == pair(value, None, value)


def test_fr14_a_manual_access_beats_the_auto_one_and_auto_brings_it_back(client):
    add_report(client, 1, content_type="full_report", report_access="free")
    assert put(client, {"report_access": "paid"}).json()["curation"]["report_access"] == pair("paid", "free", "paid")
    assert put(client, {"report_access": None}).json()["curation"]["report_access"] == pair("free", "free", None)


def test_fr14_type_and_access_can_be_set_in_one_request_when_the_new_type_is_full_report(client):
    add_report(client, 1, content_type="news")
    r = put(client, {"content_type": "full_report", "report_access": "paid"})
    assert r.status_code == 200, r.text
    assert r.json()["curation"]["report_access"] == pair("paid", None, "paid")
    assert sorted(h["field"] for h in history(client)) == ["content_type", "report_access"]


@pytest.mark.parametrize("bad", ["Paid", "free ", " free", "", "open", "none", 1, ["free"], {"a": 1}, True], ids=repr)
def test_fr14_an_access_outside_the_list_is_422_and_nothing_is_saved(client, mir_db, bad):
    add_report(client, 1, content_type="full_report")
    before = snapshot(mir_db)
    r = put(client, {"report_access": bad})
    assert r.status_code == 422 and r.json()["detail"].startswith("參數錯誤")
    assert snapshot(mir_db) == before


@pytest.mark.parametrize("bad", ["Webinar", "Full Report", "FULL_REPORT", "News", "news ", " news", "short article",
                                 "", 5, ["news"], {"a": 1}, True], ids=repr)
def test_fr11_a_type_outside_the_list_is_422_and_nothing_is_saved(client, mir_db, bad):
    add_report(client, 1, content_type="news")
    before = snapshot(mir_db)
    r = put(client, {"content_type": bad})
    assert r.status_code == 422 and r.json()["detail"].startswith("參數錯誤")
    assert snapshot(mir_db) == before


def test_fr11_the_other_body_rules_of_the_route_still_hold(client, mir_db):
    add_report(client, 1, content_type="news")
    before = snapshot(mir_db)
    for raw in ('{"content_type": "news", "note": "x"}', "{}", "[]", '{"report_access": "paid", "x": 1}'):
        r = client.put("/api/reports/1/classification", content=raw.encode(), headers={**CSRF, "Content-Type": "application/json"})
        assert r.status_code == 422, raw
    assert snapshot(mir_db) == before


def test_fr11_the_new_fields_are_protected_like_the_other_writes(make_client, mir_db):
    anonymous = make_client(log_in=False)
    add_report(anonymous, 1, content_type="news")
    assert anonymous.put("/api/reports/1/classification", json={"content_type": "full_report"},
                         headers=CSRF).status_code == 401
    client = make_client()
    before = snapshot(mir_db)
    no_header = client.put("/api/reports/1/classification", json={"content_type": "full_report"})
    assert no_header.status_code == 403
    wrong_origin = client.put("/api/reports/1/classification", json={"report_access": "paid"},
                              headers={**CSRF, "Origin": "https://evil.example"})
    assert wrong_origin.status_code == 403
    not_json = client.put("/api/reports/1/classification", content=b'{"content_type": "full_report"}',
                          headers={**CSRF, "Content-Type": "text/plain"})
    assert not_json.status_code == 415
    assert snapshot(mir_db) == before


@pytest.mark.parametrize("rid, status", [("0", 422), ("-1", 422), ("abc", 422), (str(2 ** 63), 422),
                                         ("9" * 40, 422), (str(2 ** 63 - 1), 404), ("999", 404)])
def test_fr11_a_bad_or_missing_report_id_is_refused_for_the_new_fields(client, rid, status):
    add_report(client, 1, content_type="news")
    assert put(client, {"content_type": "full_report"}, rid).status_code == status
    assert put(client, {"report_access": "paid"}, rid).status_code == status


def test_fr15_an_access_cannot_be_set_while_the_type_is_not_full_report(client, mir_db):
    add_report(client, 1, content_type="news")
    before = snapshot(mir_db)
    r = put(client, {"report_access": "paid"})
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "curate.access_needs_full_report"
    assert isinstance(body["detail"], str) and body["detail"].strip()           # the reason is shown to the person
    assert snapshot(mir_db) == before
    assert activity(client, "curate_classify") == []


@pytest.mark.parametrize("kind", [None, "short_article"])
def test_fr15_not_judged_and_short_article_reports_are_refused_too(client, kind):
    add_report(client, 1, content_type=kind)
    assert put(client, {"report_access": "free"}).status_code == 422


def test_fr15_the_check_uses_the_effective_type_so_a_manual_full_report_may_have_an_access(client):
    add_report(client, 1, content_type="news")
    put(client, {"content_type": "full_report"})
    assert put(client, {"report_access": "paid"}).status_code == 200


def test_fr15_a_request_that_makes_the_type_not_full_report_and_sets_an_access_saves_nothing(client, mir_db):
    add_report(client, 1, content_type="full_report")
    before = snapshot(mir_db)
    r = put(client, {"content_type": "news", "report_access": "paid"})
    assert r.status_code == 422 and r.json()["code"] == "curate.access_needs_full_report"
    assert snapshot(mir_db) == before                 # not even the type change: one request, one decision


def test_fr15_going_back_to_automatic_is_always_allowed(client):
    add_report(client, 1, content_type="full_report")
    put(client, {"report_access": "paid"})
    put(client, {"content_type": "news"})
    r = put(client, {"report_access": None})
    assert r.status_code == 200 and r.json()["curation"]["report_access"]["user"] is None


def test_fr16_the_stored_access_is_kept_while_the_type_is_something_else(client):
    add_report(client, 1, content_type="full_report")
    put(client, {"report_access": "paid"})
    r = put(client, {"content_type": "news"})
    away = r.json()["curation"]
    assert away["content_type"]["value"] == "news"
    assert away["report_access"]["value"] is None and away["report_access"]["user"] == "paid"
    back = put(client, {"content_type": "full_report"}).json()["curation"]
    assert back["report_access"] == pair("paid", None, "paid")
    fields = [h["field"] for h in history(client)]
    assert fields.count("report_access") == 1             # moving the type did not touch the access history


def test_fr16_going_back_to_the_auto_type_also_brings_the_access_back(client):
    add_report(client, 1, content_type="full_report")
    put(client, {"report_access": "failed"})
    put(client, {"content_type": "short_article"})
    assert put(client, {"content_type": None}).json()["curation"]["report_access"]["value"] == "failed"


def test_fr17_a_refused_write_changes_nothing_and_logs_no_success(client, mir_db):
    add_report(client, 1, content_type="news")
    before = snapshot(mir_db)
    assert put(client, {"content_type": "Webinar"}).status_code == 422
    assert put(client, {"report_access": "paid"}).status_code == 422
    assert snapshot(mir_db) == before
    assert activity(client, "curate_classify") == [] and history(client) == []


# ======================================================================
# FR-18: export
# ======================================================================

def test_fr18_metadata_csv_has_the_type_and_the_access_as_the_last_two_columns(client):
    add_report(client, 1, content_type="full_report")                    # access never checked
    add_report(client, 2, content_type="news")
    add_report(client, 3, content_type="short_article")
    add_report(client, 4)                                                # not judged
    add_report(client, 5, content_type="news")
    put(client, {"content_type": "full_report", "report_access": "paid"}, 5)   # all manual
    add_report(client, 6, content_type="full_report")
    put(client, {"report_access": "form_required"}, 6)
    put(client, {"content_type": "news"}, 6)                              # access kept but not shown for News
    adopt(client, 1, 2, 3, 4, 5, 6)
    texts = zip_texts(export_zip(client))
    header = next(csv.reader(io.StringIO(texts["metadata.csv"], newline="")))
    assert header[-2:] == ["類型", "取得方式"] and header[-3] == "授權範圍"
    rows = csv_rows(texts)
    got = {rid: (row["類型"], row["取得方式"]) for rid, row in rows.items()}
    assert got == {1: ("Full Report", "未確認"), 2: ("News", ""), 3: ("Short Article", ""), 4: ("", ""),
                   5: ("Full Report", "需付費"), 6: ("News", "")}


@pytest.mark.parametrize("value, label", [("free", "免費下載"), ("form_required", "需提供個人資料"), ("paid", "需付費"),
                                          ("failed", "取得失敗"), ("unknown", "未確認")])
def test_fr18_each_access_value_is_written_with_its_chinese_label(client, value, label):
    add_report(client, 1, content_type="full_report")
    put(client, {"report_access": value})
    adopt(client, 1)
    assert csv_rows(zip_texts(export_zip(client)))[1]["取得方式"] == label


def test_fr18_the_auto_access_is_exported_when_the_client_chose_nothing(client):
    add_report(client, 1, content_type="full_report", report_access="free")
    adopt(client, 1)
    row = csv_rows(zip_texts(export_zip(client)))[1]
    assert (row["類型"], row["取得方式"]) == ("Full Report", "免費下載")


def test_fr18_the_markdown_files_and_zip_layout_do_not_change(client):
    add_report(client, 1, content_type="full_report")
    adopt(client, 1)
    names = export_zip(client).namelist()
    assert sorted(names) == ["Public source/Market Trend/0001_Report 1.md", "metadata.csv"]
