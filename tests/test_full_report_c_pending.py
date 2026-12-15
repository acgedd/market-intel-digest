"""Full report, part C: "waiting for download", the 不下載 mark, the download=pending filter and its count, and the
detail fields about the form (contract sections 2 and 3; the contract is at the top of tests/test_full_report_c.py).

A temporary database behind a logged-in client. Reports are written straight into the tables: no AI, no web.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mir import db
from tests.full_report_b_support import pdf_dir  # noqa: F401  (fixture)
from tests.full_report_c_support import (LIST_URL, LISTS, REPORTS_URL, classify, client, curation_row,  # noqa: F401
                                         decide, detail, good_pdf, hours_ago, items_by_id, listed, no_real_child,
                                         pending_ids, saved_pdf_fields, seed, set_curation, state, tables)
from tests.test_curate_api import CSRF, account, activity, add_report, history, make_client, mir_db  # noqa: F401

TEXT_MARK = "ZQXREPORTTEXTMARK"
DEFAULT_COUNT = {"relevance": ["高", "中"], "download": "pending", "page_size": 1}    # what the number row asks


def keys_in(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_in(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys_in(v)}
    return set()


# ======================================================================
# section 2: every condition on its own
# ======================================================================

def test_fg02_a_form_report_without_a_pdf_is_waiting_for_download(client):
    seed(client, 1)
    for url in LISTS:
        item = items_by_id(client, url)[1]
        assert item["download_pending"] is True and item["skip_download"] is False
        assert item["report_upload_status"] is None
        assert (item["content_type"], item["report_access"], item["has_pdf"]) == ("full_report", "form_required", False)
        assert item["summary_source"] == "web_intro"               # written from the public page: 僅網頁介紹
    body = detail(client, 1)
    assert body["download_pending"] is True and body["skip_download"] is False
    assert body["report_upload_status"] is None and body["summary_source"] == "web_intro"


def test_fg02_the_three_fields_are_on_every_item_with_the_right_types(client):
    seed(client, 1)
    add_report(client, 2, content_type="news")
    add_report(client, 3)                                          # never judged
    for url in LISTS:
        for item in listed(client, url)["items"]:
            assert type(item["download_pending"]) is bool and type(item["skip_download"]) is bool
            assert "report_upload_status" in item
    for rid in (2, 3):
        body = detail(client, rid)
        assert (body["download_pending"], body["skip_download"], body["report_upload_status"]) == (False, False, None)


# name, columns of reports, columns of report_curation
NOT_PENDING = [
    ("access unknown", {"report_access": "unknown"}, {}),
    ("access never checked", {"report_access": None}, {}),
    ("access free", {"report_access": "free"}, {}),
    ("access paid", {"report_access": "paid"}, {}),
    ("access failed", {"report_access": "failed"}, {}),
    ("type news", {"content_type": "news"}, {}),
    ("type short article", {"content_type": "short_article"}, {}),
    ("type not judged", {"content_type": None}, {}),
    ("manual access paid", {}, {"user_report_access": "paid"}),
    ("manual access free", {}, {"user_report_access": "free"}),
    ("manual access unknown", {}, {"user_report_access": "unknown"}),
    ("manual type news", {}, {"user_content_type": "news"}),
    ("manual type short article", {}, {"user_content_type": "short_article"}),
    ("upload being processed", {"report_upload_status": "processing"}, {}),
    ("marked skip", {}, {"skip_download": True}),
    ("rejected", {}, {"decision": "rejected"}),
    ("excluded", {"status": "excluded"}, {}),
    ("near duplicate", {"duplicate_of": 2}, {}),
    ("content insufficient", {"content_insufficient": True}, {}),
    ("adopted but excluded", {"status": "excluded"}, {"decision": "adopted"}),
    ("adopted but a near duplicate", {"duplicate_of": 2}, {"decision": "adopted"}),
    ("adopted but content insufficient", {"content_insufficient": True}, {"decision": "adopted"}),
]
STILL_PENDING = [
    ("adopted", {}, {"decision": "adopted"}),
    ("decision taken back", {}, {"decision": None}),
    ("skip mark taken back", {}, {"skip_download": False}),
    ("skip mark never set", {}, {"skip_download": None}),
    ("manual access says the same", {}, {"user_report_access": "form_required"}),
    ("manual type says the same", {}, {"user_content_type": "full_report"}),
    ("last upload failed before a file was kept", {"report_upload_status": "failed", "report_error": "x"}, {}),
    ("low relevance", {"relevance_level": "低"}, {}),
    ("no summary yet", {"status": "new", "summary": None, "summary_basis": None}, {}),
    ("snippet only", {"summary_basis": "snippet_only"}, {}),
    ("content insufficient says false", {"content_insufficient": False}, {}),
]


def one_report(client, report_fields: dict, curation_fields: dict) -> None:
    add_report(client, 2, content_type="news")                     # the report a duplicate points at
    seed(client, 1, **report_fields)
    if curation_fields:
        set_curation(client, 1, **curation_fields)


def seen_as_pending(client) -> dict[str, bool]:
    """What every place says about report 1: the flag on both lists and the detail, and both filters."""
    answers = {}
    for url in LISTS:
        answers[f"flag {url}"] = items_by_id(client, url, include_hidden="true")[1]["download_pending"]
        answers[f"filter {url}"] = 1 in pending_ids(client, url)
        answers[f"filter+hidden {url}"] = 1 in pending_ids(client, url, include_hidden="true")
    answers["detail"] = detail(client, 1)["download_pending"]
    return answers


@pytest.mark.parametrize("name, report_fields, curation_fields", NOT_PENDING, ids=[c[0] for c in NOT_PENDING])
def test_fg07_one_condition_that_fails_is_enough(client, name, report_fields, curation_fields):
    one_report(client, report_fields, curation_fields)
    assert set(seen_as_pending(client).values()) == {False}, seen_as_pending(client)


@pytest.mark.parametrize("name, report_fields, curation_fields", STILL_PENDING, ids=[c[0] for c in STILL_PENDING])
def test_fg07_what_does_not_matter_leaves_it_waiting(client, name, report_fields, curation_fields):
    one_report(client, report_fields, curation_fields)
    assert set(seen_as_pending(client).values()) == {True}, seen_as_pending(client)


def test_fg07_a_saved_pdf_ends_the_wait_whoever_saved_it(client, pdf_dir):
    seed(client, 1, **saved_pdf_fields(pdf_dir, good_pdf("download")))
    seed(client, 2, **saved_pdf_fields(pdf_dir, good_pdf("upload"), source="upload"), report_upload_status="done")
    seed(client, 3, **saved_pdf_fields(pdf_dir, good_pdf("failed"), source="upload"),
         report_upload_status="failed", report_error="摘要失敗")
    seed(client, 4)
    for url in LISTS:
        items = items_by_id(client, url)
        assert {rid: items[rid]["download_pending"] for rid in items} == {1: False, 2: False, 3: False, 4: True}
        assert pending_ids(client, url) == [4]
        assert {rid: items[rid]["report_upload_status"] for rid in items} == {1: None, 2: "done", 3: "failed",
                                                                              4: None}
    assert [detail(client, rid)["download_pending"] for rid in (1, 2, 3, 4)] == [False, False, False, True]


def test_fg05_a_manual_access_makes_an_unknown_report_wait(client):
    seed(client, 1, report_access="unknown", access_evidence="沒有找到下載連結")
    assert detail(client, 1)["download_pending"] is False and pending_ids(client) == []
    r = classify(client, {"report_access": "form_required"})
    assert r.status_code == 200, r.text
    assert r.json()["curation"]["report_access"] == {"value": "form_required", "auto": "unknown",
                                                     "user": "form_required"}
    assert detail(client, 1)["download_pending"] is True
    for url in LISTS:
        assert pending_ids(client, url) == [1] and items_by_id(client, url)[1]["download_pending"] is True
    assert classify(client, {"report_access": None}).status_code == 200          # back to automatic: unknown again
    assert detail(client, 1)["download_pending"] is False and pending_ids(client) == []


def test_fg05_a_manual_type_and_access_make_a_news_item_wait(client):
    add_report(client, 1, content_type="news")
    assert classify(client, {"content_type": "full_report", "report_access": "form_required"}).status_code == 200
    assert detail(client, 1)["download_pending"] is True and pending_ids(client) == [1]
    assert classify(client, {"content_type": None}).status_code == 200           # a News item again
    assert detail(client, 1)["download_pending"] is False and pending_ids(client) == []
    assert state(client)["report_access"]["user"] == "form_required"             # the stored choice is kept (FR-16)


def test_fg05_a_manual_type_makes_an_automatic_form_access_count(client):
    add_report(client, 1, content_type="news", report_access="form_required")
    assert detail(client, 1)["download_pending"] is False
    assert classify(client, {"content_type": "full_report"}).status_code == 200
    assert detail(client, 1)["download_pending"] is True and pending_ids(client) == [1]


# ======================================================================
# the flag and the filter agree
# ======================================================================

def seed_every_kind(client, pdf_dir) -> dict[int, bool]:
    """One report of every kind; returns id -> waiting for download."""
    seed(client, 1)
    seed(client, 2, report_access="unknown")
    seed(client, 3, content_type="news")
    seed(client, 4)
    seed(client, 5)
    seed(client, 6, **saved_pdf_fields(pdf_dir, good_pdf("six")))
    seed(client, 7, **saved_pdf_fields(pdf_dir, good_pdf("seven"), source="upload"), report_upload_status="done")
    seed(client, 8, report_upload_status="processing", report_processing_started_at=hours_ago(0.1))
    seed(client, 9)
    seed(client, 10)
    seed(client, 11, status="excluded")
    seed(client, 12, duplicate_of=1)
    seed(client, 13, content_insufficient=True)
    seed(client, 14, report_access="paid")
    seed(client, 15, content_type=None)
    seed(client, 16)
    seed(client, 17, duplicate_of=1)
    seed(client, 18, report_upload_status="failed", report_error="x")
    seed(client, 19, relevance_level="低")
    add_report(client, 20)
    set_curation(client, 2, user_report_access="form_required")
    set_curation(client, 3, user_content_type="full_report")
    set_curation(client, 4, user_report_access="paid")
    set_curation(client, 5, user_content_type="news")
    set_curation(client, 9, skip_download=True)
    set_curation(client, 10, decision="rejected")
    set_curation(client, 16, decision="adopted")
    set_curation(client, 17, decision="adopted")
    waiting = {1, 2, 3, 16, 18, 19}
    return {rid: rid in waiting for rid in range(1, 21)}


@pytest.mark.parametrize("url", LISTS)
@pytest.mark.parametrize("hidden", ["true", "false"])
def test_fg07_the_flag_of_every_item_agrees_with_the_filter(client, pdf_dir, url, hidden):
    expected = seed_every_kind(client, pdf_dir)
    items = items_by_id(client, url, include_hidden=hidden)
    assert {rid: items[rid]["download_pending"] for rid in items} == {rid: expected[rid] for rid in items}
    wanted = sorted(rid for rid, waiting in expected.items() if waiting)
    assert pending_ids(client, url, include_hidden=hidden) == wanted
    assert listed(client, url, download="pending", include_hidden=hidden)["total"] == len(wanted)


def test_fg07_the_detail_agrees_with_the_lists(client, pdf_dir):
    expected = seed_every_kind(client, pdf_dir)
    assert {rid: detail(client, rid)["download_pending"] for rid in expected} == expected


def test_fg07_the_skip_flag_and_the_upload_status_are_shown_as_stored(client, pdf_dir):
    seed_every_kind(client, pdf_dir)
    for url in LISTS:
        items = items_by_id(client, url, include_hidden="true")
        assert [rid for rid, item in items.items() if item["skip_download"]] == [9]
        assert {rid: item["report_upload_status"] for rid, item in items.items()
                if item["report_upload_status"]} == {7: "done", 8: "processing", 18: "failed"}
    assert items_by_id(client)[9]["curation"]["skip_download"] is True
    assert items_by_id(client)[1]["curation"]["skip_download"] is False


# ======================================================================
# FG-06, FG-08: the filter and the count
# ======================================================================

def test_fg06_the_count_is_the_total_of_one_small_page(client):
    for rid in (1, 2, 3):
        seed(client, rid)
    add_report(client, 4, content_type="news")
    seed(client, 5, report_access="free")
    body = listed(client, LIST_URL, **DEFAULT_COUNT)
    assert body["total"] == 3 and len(body["items"]) == 1 and body["page_size"] == 1
    assert listed(client, REPORTS_URL, **DEFAULT_COUNT)["total"] == 3


def test_fg06_the_count_is_zero_when_nothing_waits(client):
    add_report(client, 1, content_type="news")
    seed(client, 2, report_access="paid")
    body = listed(client, LIST_URL, **DEFAULT_COUNT)
    assert (body["total"], body["items"]) == (0, [])


def test_fg07_the_count_only_has_what_the_client_must_still_do(client, pdf_dir):
    seed(client, 1)                                                              # waiting
    seed(client, 2, **saved_pdf_fields(pdf_dir, good_pdf("two"), source="upload"), report_upload_status="done")
    seed(client, 3)                                                              # 不下載
    seed(client, 4)                                                              # 不採用
    seed(client, 5, status="excluded")                                           # hidden
    seed(client, 6, duplicate_of=1)
    seed(client, 7, content_insufficient=True)
    assert classify(client, {"skip_download": True}, 3).status_code == 200
    assert decide(client, "rejected", 4).status_code == 200
    assert listed(client, LIST_URL, **DEFAULT_COUNT)["total"] == 1
    assert pending_ids(client) == [1] and pending_ids(client, include_hidden="true") == [1]


def test_fg06_the_count_follows_each_change(client):
    for rid in (1, 2, 3):
        seed(client, rid)

    def count() -> int:
        return listed(client, LIST_URL, **DEFAULT_COUNT)["total"]
    assert count() == 3
    assert classify(client, {"skip_download": True}, 1).status_code == 200
    assert count() == 2
    assert decide(client, "rejected", 2).status_code == 200
    assert count() == 1
    assert classify(client, {"skip_download": False}, 1).status_code == 200
    assert decide(client, "undecided", 2).status_code == 200
    assert count() == 3
    assert decide(client, "adopted", 3).status_code == 200                       # adopting does not end the wait
    assert count() == 3


@pytest.mark.parametrize("url", LISTS)
def test_fg08_download_pending_shows_only_the_waiting_reports(client, url):
    seed(client, 1)
    add_report(client, 2, content_type="news")
    seed(client, 3, report_access="failed")
    seed(client, 4)
    body = listed(client, url, download="pending")
    assert sorted(item["id"] for item in body["items"]) == [1, 4] and body["total"] == 2
    assert all(item["download_pending"] is True for item in body["items"])
    assert listed(client, url)["total"] == 4                                     # without it: everything


@pytest.mark.parametrize("url", LISTS)
def test_fg08_the_filter_combines_with_the_other_filters(client, url):
    seed(client, 1, relevance_level="高")
    seed(client, 2, relevance_level="低")
    seed(client, 3, relevance_level="中", keyword_id="TE-01")
    seed(client, 4, relevance_level="高", report_access="free")
    assert pending_ids(client, url) == [1, 2, 3]
    assert pending_ids(client, url, relevance=["高", "中"]) == [1, 3]
    assert pending_ids(client, url, relevance="低") == [2]
    assert pending_ids(client, url, topic="TE-01") == [3]
    assert pending_ids(client, url, access="form_required", content_type="full_report") == [1, 2, 3]
    assert pending_ids(client, url, access="free") == []
    assert pending_ids(client, url, content_type="news") == []


def test_fg08_the_filter_combines_with_the_decision_filter(client):
    for rid in (1, 2, 3):
        seed(client, rid)
    assert decide(client, "adopted", 2).status_code == 200
    assert decide(client, "rejected", 3).status_code == 200
    assert pending_ids(client, decision="undecided") == [1]
    assert pending_ids(client, decision="adopted") == [2]
    assert pending_ids(client, decision="rejected") == []


def test_fg08_paging_works_inside_the_filter(client):
    for rid in range(1, 6):
        seed(client, rid)
    add_report(client, 6, content_type="news")
    seen = []
    for number in (1, 2, 3):
        body = listed(client, LIST_URL, download="pending", page_size=2, page=number)
        assert body["total"] == 5
        seen += [item["id"] for item in body["items"]]
    assert sorted(seen) == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("url", LISTS)
@pytest.mark.parametrize("value", ["", "Pending", "PENDING", " pending", "pending ", "true", "1", "done", "all",
                                   "none", "skipped", "pending,done", "processing"])
def test_fg08_any_other_value_of_download_is_refused(client, url, value):
    seed(client, 1)
    r = client.get(f"{url}?download={value}")
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "request.invalid" and "items" not in r.json()


@pytest.mark.parametrize("url", LISTS)
def test_fg08_the_filter_needs_a_login(make_client, url):
    anonymous = make_client(log_in=False)
    seed(anonymous, 1)
    for query in ("download=pending", "download=nonsense"):
        assert anonymous.get(f"{url}?{query}").status_code == 401


# ======================================================================
# FG-09: 不下載
# ======================================================================

def test_fg09_marking_a_report_takes_it_out_of_the_wait(client, account):
    seed(client, 1)
    r = classify(client, {"skip_download": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"] is True and body["curation"]["skip_download"] is True and body["warnings"] == []
    assert state(client)["skip_download"] is True and curation_row(client, 1).skip_download is True
    assert detail(client, 1)["skip_download"] is True and detail(client, 1)["download_pending"] is False
    for url in LISTS:
        item = items_by_id(client, url)[1]
        assert (item["skip_download"], item["download_pending"]) == (True, False)
        assert pending_ids(client, url) == []
    assert items_by_id(client)[1]["curation"]["skip_download"] is True
    # nothing else about the report moved
    assert (item["content_type"], item["report_access"]) == ("full_report", "form_required")
    assert body["curation"]["decision"] == "undecided"


def test_fg09_one_history_row_and_one_activity_row(client, account):
    seed(client, 1)
    assert classify(client, {"skip_download": True}).status_code == 200
    [entry] = history(client)
    assert (entry["field"], entry["old_value"], entry["new_value"]) == ("skip_download", None, "true")
    assert entry["changed_by"] == account["username"] and entry["changed_at"].endswith("Z")
    [row] = activity(client, "curate_classify")
    assert "report_id=1" in row.reason and "skip_download: false -> true" in row.reason
    assert account["username"] in row.reason and row.status == "ok"


def test_fg09_pressing_again_takes_the_mark_back(client):
    seed(client, 1)
    assert classify(client, {"skip_download": True}).status_code == 200
    r = classify(client, {"skip_download": False})
    assert r.status_code == 200 and r.json()["changed"] is True
    assert r.json()["curation"]["skip_download"] is False and not curation_row(client, 1).skip_download
    assert detail(client, 1)["download_pending"] is True and pending_ids(client) == [1]
    newest, oldest = history(client)
    assert (newest["field"], newest["old_value"], newest["new_value"]) == ("skip_download", "true", None)
    assert (oldest["old_value"], oldest["new_value"]) == (None, "true")
    rows = activity(client, "curate_classify")
    assert len(rows) == 2 and "skip_download: true -> false" in rows[-1].reason


@pytest.mark.parametrize("first, again", [(True, True), (False, False)])
def test_fg09_the_same_value_again_writes_nothing(client, mir_db, first, again):
    seed(client, 1)
    if first:
        assert classify(client, {"skip_download": True}).status_code == 200
    before = tables(mir_db)
    rows_before = len(activity(client, "curate_classify"))
    r = classify(client, {"skip_download": again})
    assert r.status_code == 200 and r.json()["changed"] is False
    assert r.json()["curation"]["skip_download"] is first
    assert tables(mir_db) == before and len(activity(client, "curate_classify")) == rows_before


def test_fg09_false_on_a_report_that_was_never_marked_creates_no_row(client):
    seed(client, 1)
    assert classify(client, {"skip_download": False}).json()["changed"] is False
    assert curation_row(client, 1) is None and history(client) == []


@pytest.mark.parametrize("raw", ['{"skip_download": "true"}', '{"skip_download": "false"}', '{"skip_download": "yes"}',
                                 '{"skip_download": ""}', '{"skip_download": null}', '{"skip_download": 1}',
                                 '{"skip_download": 0}', '{"skip_download": 1.0}', '{"skip_download": [true]}',
                                 '{"skip_download": {"value": true}}', '{"skip_download": "True"}'])
def test_fg09_only_a_real_boolean_is_accepted(client, mir_db, raw):
    seed(client, 1)
    before = tables(mir_db)
    r = client.put("/api/reports/1/classification", content=raw,
                   headers={**CSRF, "Content-Type": "application/json"})
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "request.invalid"
    assert tables(mir_db) == before and activity(client, "curate_classify") == []


@pytest.mark.parametrize("body", [{"skip_download": True, "note": "x"}, {"skip_download": True, "skip": True},
                                  {"skipDownload": True}, {"skip_download": True, "download_pending": False},
                                  {"skip_download": True, "report_upload_status": "done"}])
def test_fg09_unknown_fields_are_still_refused(client, mir_db, body):
    seed(client, 1)
    before = tables(mir_db)
    assert classify(client, body).status_code == 422
    assert tables(mir_db) == before


def test_fg09_a_bad_value_next_to_a_good_one_saves_nothing(client, mir_db):
    seed(client, 1)
    before = tables(mir_db)
    assert classify(client, {"skip_download": "true", "category": "Technology"}).status_code == 422
    assert classify(client, {"skip_download": True, "category": "Nowhere"}).status_code == 422
    assert classify(client, {"skip_download": True, "report_access": "form"}).status_code == 422
    assert tables(mir_db) == before


def test_fg09_it_can_be_sent_together_with_the_other_fields(client):
    seed(client, 1)
    r = classify(client, {"skip_download": True, "category": "Technology"})
    assert r.status_code == 200 and r.json()["changed"] is True
    got = r.json()["curation"]
    assert got["skip_download"] is True and got["category"]["user"] == "Technology"
    assert sorted(h["field"] for h in history(client)) == ["category", "skip_download"]
    [row] = activity(client, "curate_classify")                                  # one row for the whole request
    assert "skip_download: false -> true" in row.reason and "category: auto -> Technology" in row.reason


def test_fg09_only_the_changed_field_gets_a_history_row(client):
    seed(client, 1)
    assert classify(client, {"skip_download": True, "category": "Technology"}).status_code == 200
    r = classify(client, {"skip_download": True, "category": "Competitors"})
    assert r.json()["changed"] is True
    assert [h["field"] for h in history(client)].count("skip_download") == 1
    assert "skip_download" not in activity(client, "curate_classify")[-1].reason


def test_fg09_the_other_fields_do_not_touch_the_mark(client):
    seed(client, 1)
    assert classify(client, {"skip_download": True}).status_code == 200
    assert classify(client, {"category": "Technology"}).json()["curation"]["skip_download"] is True
    assert classify(client, {"report_access": None, "content_type": None}).json()["curation"]["skip_download"] is True
    assert decide(client, "adopted").json()["curation"]["skip_download"] is True
    assert decide(client, "undecided").json()["curation"]["skip_download"] is True
    assert curation_row(client, 1).skip_download is True


def test_fg09_any_report_can_be_marked_and_it_only_changes_the_count(client):
    add_report(client, 1, content_type="news")
    add_report(client, 2)                                                        # not judged
    add_report(client, 3, source_type="upload", internal_only=True, library="Internal Insight")
    seed(client, 4, report_access="paid")
    for rid in (1, 2, 3, 4):
        r = classify(client, {"skip_download": True}, rid)
        assert r.status_code == 200 and r.json()["curation"]["skip_download"] is True, rid
        assert detail(client, rid)["download_pending"] is False
    assert pending_ids(client) == []
    # the mark is still there when such a report becomes a form report later
    assert classify(client, {"content_type": "full_report", "report_access": "form_required"}, 1).status_code == 200
    assert detail(client, 1)["download_pending"] is False and detail(client, 1)["skip_download"] is True
    assert classify(client, {"skip_download": False}, 1).status_code == 200
    assert detail(client, 1)["download_pending"] is True


def test_fg09_the_state_has_the_flag_before_anything_was_chosen(client):
    seed(client, 1)
    got = state(client)
    assert got["skip_download"] is False and got["updated_at"] is None and got["decision"] == "undecided"


def test_fg09_the_route_keeps_its_checks(make_client, client):
    seed(client, 1)
    assert client.put("/api/reports/1/classification", json={"skip_download": True}).status_code == 403
    assert client.put("/api/reports/1/classification", content="skip_download=true",
                      headers={**CSRF, "Content-Type": "application/x-www-form-urlencoded"}).status_code == 415
    assert classify(client, {"skip_download": True}, 999).status_code == 404
    assert make_client(log_in=False).put("/api/reports/1/classification", json={"skip_download": True},
                                         headers=CSRF).status_code == 401
    assert curation_row(client, 1) is None


def test_fg09_a_report_with_a_saved_pdf_can_still_carry_the_mark(client, pdf_dir):
    """Marked first, uploaded later: the mark stays in the data and the report is simply not waiting."""
    seed(client, 1, **saved_pdf_fields(pdf_dir, good_pdf("kept"), source="upload"), report_upload_status="done")
    assert classify(client, {"skip_download": True}).status_code == 200
    body = detail(client, 1)
    assert (body["skip_download"], body["download_pending"], body["has_pdf"]) == (True, False, True)


# ======================================================================
# FG-03, FG-04: the detail says where the form is and what it asks for
# ======================================================================

FORM_JSON = json.dumps({"signals": ["Marketo", "form"], "fields": ["First Name", "Company", "email"],
                        "cta": ["Get Your Copy Now"]})


def test_fg03_the_detail_has_the_application_page_and_the_requested_fields(client):
    seed(client, 1, title="OT Security Outlook 2027", publisher="Example Research", form_fields=FORM_JSON,
         form_page_url="https://example.com/resources/ot-white-paper?utm=1")
    body = detail(client, 1)
    assert body["form_page_url"] == "https://example.com/resources/ot-white-paper?utm=1"
    assert body["form_fields"] == ["First Name", "Company", "email"]
    assert body["form_signals"] == ["Marketo", "form"]
    assert (body["title"], body["publisher"]) == ("OT Security Outlook 2027", "Example Research")
    assert body["report_access"] == "form_required" and body["download_pending"] is True
    assert body["access_evidence"].startswith("表單（Marketo）")


def test_fg04_no_recognized_field_is_an_empty_list_and_the_page_is_still_there(client):
    seed(client, 1, form_page_url="https://example.com/r1",
         form_fields=json.dumps({"signals": ["HubSpot"], "fields": [], "cta": ["Get Your Copy Now"]}))
    body = detail(client, 1)
    assert body["form_fields"] == [] and body["form_signals"] == ["HubSpot"]
    assert body["form_page_url"] == "https://example.com/r1"


def test_fg04_a_report_without_form_data_has_empty_lists(client):
    seed(client, 1)                                                              # marked by hand: nothing stored
    add_report(client, 2, content_type="news")
    for rid in (1, 2):
        body = detail(client, rid)
        assert (body["form_page_url"], body["form_fields"], body["form_signals"]) == (None, [], [])


@pytest.mark.parametrize("stored", ["{broken", "", "null", "[]", '["email"]', '"email"', "5",
                                    '{"signals": "Marketo", "fields": "email"}', '{"fields": null, "signals": null}',
                                    '{"cta": ["Get"]}', '{"fields": {"a": 1}, "signals": {"b": 2}}'])
def test_fg04_unreadable_form_data_is_two_empty_lists_and_never_an_error(client, stored):
    seed(client, 1, form_fields=stored, form_page_url="https://example.com/r1")
    r = client.get("/api/reports/1")
    assert r.status_code == 200, r.text
    assert (r.json()["form_fields"], r.json()["form_signals"]) == ([], [])
    assert r.json()["form_page_url"] == "https://example.com/r1"
    for url in LISTS:
        assert client.get(url).status_code == 200


@pytest.mark.parametrize("stored", ["javascript:alert(1)", "data:text/html,<script>1</script>", "ftp://example.com/x",
                                    "file:///etc/passwd", "//example.com/x", "/resources/x", "example.com/x", "",
                                    "  ", "mailto:a@example.com", "JAVASCRIPT:alert(1)", "vbscript:x",
                                    "upload://" + "0" * 64])
def test_fg03_an_application_page_that_is_not_a_web_address_is_not_returned(client, stored):
    seed(client, 1, form_page_url=stored, form_fields=FORM_JSON)
    body = detail(client, 1)
    assert body["form_page_url"] is None
    assert body["form_fields"] == ["First Name", "Company", "email"]              # the rest is still shown


@pytest.mark.parametrize("stored", ["http://example.com/x", "https://example.com/x?a=1&b=2#form",
                                    "https://例子.example/白皮書"])
def test_fg03_a_web_address_is_returned_as_stored(client, stored):
    seed(client, 1, form_page_url=stored)
    assert detail(client, 1)["form_page_url"] == stored


def test_fg03_the_form_fields_are_only_on_the_detail(client):
    seed(client, 1, form_fields=FORM_JSON, form_page_url="https://example.com/r1")
    for url in LISTS:
        item = items_by_id(client, url)[1]
        for name in ("form_page_url", "form_fields", "form_signals", "report_upload_error",
                     "registration_obtained"):
            assert name not in item, (url, name)


# ======================================================================
# FG-11, FG-23: what the detail says about the uploaded PDF
# ======================================================================

def test_fg11_registration_obtained_is_true_only_for_an_uploaded_pdf(client, pdf_dir):
    seed(client, 1, **saved_pdf_fields(pdf_dir, good_pdf("up"), source="upload"), report_upload_status="done")
    seed(client, 2, **saved_pdf_fields(pdf_dir, good_pdf("down")), report_access="free")
    seed(client, 3)
    add_report(client, 4, source_type="upload", internal_only=True, library="Internal Insight")
    got = {rid: detail(client, rid)["registration_obtained"] for rid in (1, 2, 3, 4)}
    assert got == {1: True, 2: False, 3: False, 4: False}
    up = detail(client, 1)
    assert (up["pdf_source"], up["pdf_url"], up["has_pdf"]) == ("upload", None, True)
    assert up["report_upload_status"] == "done"
    assert up["source_type"] != "upload" and up["library"] == "Public source"     # still a public-source report
    assert up["report_access"] == "form_required"                                 # the access is what the site asks


def test_fg23_the_reason_of_a_failed_upload_is_on_the_detail(client, pdf_dir):
    seed(client, 1, **saved_pdf_fields(pdf_dir, good_pdf("failed"), source="upload"),
         report_upload_status="failed", report_error="摘要失敗：AI 沒有回應")
    body = detail(client, 1)
    assert body["report_upload_status"] == "failed" and body["report_upload_error"] == "摘要失敗：AI 沒有回應"
    assert body["report_error"] == "摘要失敗：AI 沒有回應"
    assert body["has_pdf"] is True and body["registration_obtained"] is True      # the file is still there
    assert body["summary_source"] == "web_intro" and body["summary"] == "Summary 1"   # the old summary, not 全文


@pytest.mark.parametrize("status", [None, "processing", "done"])
def test_fg23_the_upload_error_is_empty_unless_the_last_upload_failed(client, status):
    """report_error may hold the reason of a failed download (part B): that is not an upload error."""
    seed(client, 1, report_access="failed", report_error="HTTP 404；連結不是 PDF", report_upload_status=status)
    body = detail(client, 1)
    assert body["report_upload_error"] is None and body["report_error"] == "HTTP 404；連結不是 PDF"
    assert body["report_upload_status"] == status


def test_fg23_a_failed_upload_without_a_stored_reason_has_no_text(client):
    seed(client, 1, report_upload_status="failed", report_error=None)
    assert detail(client, 1)["report_upload_error"] is None


def test_fg10_the_pdf_text_is_still_in_no_response(client, pdf_dir):
    seed(client, 1, **saved_pdf_fields(pdf_dir, good_pdf("text"), source="upload",
                                       report_text="Body of the report. " * 30 + TEXT_MARK),
         report_upload_status="done", form_fields=FORM_JSON, form_page_url="https://example.com/r1")
    answers = [client.get("/api/reports/1"), client.get(REPORTS_URL), client.get(LIST_URL),
               client.get(f"{LIST_URL}?download=pending"), client.get("/api/reports/1/curation")]
    for r in answers:
        assert r.status_code == 200, r.text
        assert TEXT_MARK not in r.text, r.url
        found = keys_in(r.json())
        assert not found & {"report_text", "extracted_text", "pdf_sha256"}, r.url


def test_fg09_marking_writes_nothing_into_the_reports_table(client, mir_db):
    seed(client, 1)
    before = tables(mir_db)["reports"]
    assert classify(client, {"skip_download": True}).status_code == 200
    assert classify(client, {"skip_download": False}).status_code == 200
    assert tables(mir_db)["reports"] == before
    with Session(client.app.state.engine) as session:
        assert session.scalar(select(func.count()).select_from(db.CurationHistory)) == 2
