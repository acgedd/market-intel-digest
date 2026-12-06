"""i18n, backend side, part 2: report detail and the activity list / stream (docs/features/i18n.feature L-07, L-08).

- `omitted_code` next to `omitted_reason` (plan 3.4): omitted.see_source, omitted.see_sharepoint, omitted.internal_no_public.
- /api/activity (list) and /api/activity/stream (SSE, a real uvicorn like test_api.py) send `reason_code` and
  `reason_params` (an object, or null) with every row; the old `reason` text is still sent.
Uses the fixtures of tests/test_api.py. Written before the code: fails until the backend sends the new fields.
"""

from __future__ import annotations

import json

import pytest

from mir import db
from tests.i18n_codes import CODE_PATTERN, OMITTED_CODES
from tests.test_api import (  # noqa: F401  (fixtures are used by name)
    OMITTED, UPLOAD_NO_PUBLIC, UPLOAD_SHAREPOINT, activity_events, app, article_report, authed, build_app, clock,
    client, http_login, live, log, make_settings, mir_db, read_events, reports, sleeps, settings)

HARD_TO_FIT = "公司營收達1,250億元" + "述" * 220      # the sentence is longer than the allowed text: the evidence is left out
SUMMARY_LINE = "營收 1,250 億元"


def omitted_entry(authed, **fields) -> dict:
    article_report(authed.app, HARD_TO_FIT, SUMMARY_LINE, **fields)
    [evidence] = authed.get("/api/reports/1").json()["number_evidence"]
    assert evidence["omitted"] is True
    return evidence


# ---------- L-08: omitted_code ----------

@pytest.mark.parametrize("fields, code, text", [
    (dict(source_type="search"), "omitted.see_source", OMITTED),
    (dict(source_type=None), "omitted.see_source", OMITTED),
    (dict(source_type="upload", sharepoint_url="https://contoso.sharepoint.com/sites/r/a.pdf"),
     "omitted.see_sharepoint", UPLOAD_SHAREPOINT),
    (dict(source_type="upload", sharepoint_url=None), "omitted.internal_no_public", UPLOAD_NO_PUBLIC),
    (dict(source_type="upload", sharepoint_url=""), "omitted.internal_no_public", UPLOAD_NO_PUBLIC),
], ids=["collected", "no source type", "upload with link", "upload no link", "upload empty link"])
def test_l08_omitted_code_next_to_the_text(authed, fields, code, text):
    evidence = omitted_entry(authed, **fields)
    assert evidence["omitted_reason"] == text            # the old text is unchanged
    assert evidence["omitted_code"] == code


def test_l08_the_three_codes_are_exactly_the_contract_values():
    assert OMITTED_CODES == ("omitted.see_source", "omitted.see_sharepoint", "omitted.internal_no_public")


def test_l08_not_omitted_means_no_code(authed):
    # long enough that the 12-character sentence is under the 30 % evidence limit (an article of ~26 characters allows 7)
    article_report(authed.app, "公司營收達1,250億元。" + "結語" * 100 + "。", SUMMARY_LINE)
    body = authed.get("/api/reports/1").json()
    shown = [e for e in body["number_evidence"] if not e["omitted"]]
    assert shown
    for entry in shown:
        assert entry["omitted_reason"] is None and entry.get("omitted_code") is None


def test_l08_quote_items_carry_the_same_code(authed):
    from tests.test_api import _json
    quote = "營收達1,250億元" + "述" * 300
    article_report(authed.app, "營收達1,250億元。" + "結語" * 60 + "。", SUMMARY_LINE, source_type="upload", sharepoint_url=None,
                   cited_numbers=_json([{"number": "1,250", "quote": quote}]),
                   key_numbers=_json([{"value": "1,250 億元", "quote": "x" * 2500}]))
    body = authed.get("/api/reports/1").json()
    items = [i for i in body["cited_numbers"] + body["key_numbers"] if i["omitted"]]
    assert items
    for item in items:
        assert item["omitted_reason"] == UPLOAD_NO_PUBLIC
        assert item["omitted_code"] == "omitted.internal_no_public"


def test_l08_every_omitted_entry_everywhere_has_a_valid_code(authed):
    omitted_entry(authed, source_type="upload", sharepoint_url=None)
    body = authed.get("/api/reports/1").json()
    every = body["number_evidence"] + body["cited_numbers"] + body["key_numbers"]
    for item in every:
        if item.get("omitted"):
            assert item["omitted_code"] in OMITTED_CODES, item
        else:
            assert item.get("omitted_code") is None, item


# CONTRACT GAP (flagged to the manager): plan 3.4 says the fixed explanations inside the quality-check notes get a code,
# but names no field. This test assumes: when summary_check_note is not null, the detail also has
# `summary_check_note_code` (a string) and `summary_check_note_params` (an object or null). Rename it here if the
# backend worker picks other names; the point is that a front end can translate the fixed part of the note.
def test_l08_quality_check_note_has_a_code(authed, app):
    from tests.test_api import add_report
    add_report(app.state.engine, 1, status="summarized", summary="營收 99 億元", summary_basis="full_text",
               extracted_text="The market grew.", summary_check="needs_review", summary_check_note="數字「99」不在原文中")
    body = authed.get("/api/reports/1").json()
    assert body["summary_check_note"] == "數字「99」不在原文中"                         # the old text stays
    assert isinstance(body.get("summary_check_note_code"), str) and CODE_PATTERN.match(body["summary_check_note_code"]), body
    params = body.get("summary_check_note_params")
    assert params is None or isinstance(params, dict)


# ---------- L-07: /api/activity ----------

def test_l07_list_rows_have_reason_code_and_params_as_an_object(authed, app):
    log(app, "search_run", reason="搜尋完成", reason_code="activity.search_done", reason_params={"found": 12, "kept": 5})
    log(app, "dev_fake", reason="old style row")
    # the login of `authed` wrote an `auth` row too, and the list is newest first: pick the rows by step
    [new] = authed.get("/api/activity?step=search_run").json()["items"]
    [old] = authed.get("/api/activity?step=dev_fake").json()["items"]
    assert new["reason_code"] == "activity.search_done" and new["reason_params"] == {"found": 12, "kept": 5}
    assert new["reason"] == "搜尋完成"                                            # the old text is still sent
    assert old["reason_code"] is None and old["reason_params"] is None and old["reason"] == "old style row"


def test_l07_a_row_without_params_has_null_not_a_string(authed, app):
    log(app, "dev_fake", reason="x", reason_code="activity.sample")
    [row] = authed.get("/api/activity?step=dev_fake").json()["items"]
    assert row["reason_code"] == "activity.sample" and row["reason_params"] is None


def test_l07_params_come_back_as_json_not_as_text(authed, app):
    log(app, "dev_fake", reason="x", reason_code="activity.sample", reason_params={"minutes": 15, "limit_usd": 10.5, "name": "MT-08"})
    [row] = authed.get("/api/activity?step=dev_fake").json()["items"]
    assert row["reason_params"] == {"minutes": 15, "limit_usd": 10.5, "name": "MT-08"}
    assert isinstance(row["reason_params"], dict)


def test_l07_a_key_inside_params_is_masked_on_the_way_out(authed, app):
    from sqlalchemy.orm import Session
    fake = "sk-" + "ant-" + "api03-" + "ABCDEFGHIJKLMNOP"      # built at runtime: no key-shaped text in git
    with Session(app.state.engine) as s, s.begin():
        s.add(db.ActivityLog(step="old", reason="x", reason_code="activity.sample", reason_params=json.dumps({"note": fake})))
    r = authed.get("/api/activity?step=old")
    assert fake not in r.text


def test_l07_a_broken_params_text_does_not_break_the_list(authed, app):
    """An old or hand-edited row with reason_params that is not JSON: the list still works, params is null, the reason is shown."""
    from sqlalchemy.orm import Session
    with Session(app.state.engine) as s, s.begin():
        s.add(db.ActivityLog(step="odd", reason="plain reason", reason_code="activity.sample", reason_params="{not json"))
    r = authed.get("/api/activity?step=odd")
    assert r.status_code == 200, r.text
    [row] = r.json()["items"]
    assert row["reason"] == "plain reason" and row["reason_params"] is None


# ---------- L-07: the SSE stream ----------

def test_l07_stream_rows_have_reason_code_and_params(live):
    base, app = live()
    c = http_login(base)
    written = {}

    def write():
        written["id"] = log(app, "search_run", run_id="cc33", reason="搜尋完成", reason_code="activity.search_done",
                            reason_params={"found": 12, "kept": 5})

    with c.stream("GET", "/api/activity/stream") as r:
        events = read_events(r, on_connected=write, until=lambda ev: activity_events(ev))
    [(data, eid)] = activity_events(events)
    assert eid == written["id"] == data["id"]
    assert data["reason_code"] == "activity.search_done"
    assert data["reason_params"] == {"found": 12, "kept": 5}
    assert data["reason"] == "搜尋完成"


def test_l07_stream_row_without_a_code_has_nulls(live):
    base, app = live()
    c = http_login(base)

    def write():
        log(app, "dev_fake", reason="old style")

    with c.stream("GET", "/api/activity/stream") as r:
        events = read_events(r, on_connected=write, until=lambda ev: activity_events(ev))
    [(data, _)] = activity_events(events)
    assert data["reason"] == "old style"
    assert "reason_code" in data and data["reason_code"] is None
    assert "reason_params" in data and data["reason_params"] is None
