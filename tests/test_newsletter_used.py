"""「已用於電子報」(docs/features/newsletter_used.feature, NU-01 to NU-20), backend side.

Plan: docs/planning/newsletter_used_plan.md. Everything goes through the HTTP API (fake Claude client, temporary
SQLite, a fake clock in app.state.clock), so the tests stay valid whatever the internals look like. Only the
table `newsletter_use` is also read directly, because its columns are part of the contract (plan section 2).

Test names carry the scenario id (test_nu06_...). tests/test_newsletter_used_coverage.py checks every id has a test.
No network, no cost, no key-like strings.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from mir import db, newsletter
from mir.api import database
from mir.api.cli import migrate_command
from mir.api.config import ApiConfigError, ApiSettings
from mir.api.database import open_report_db, upgrade_schema
from tests.test_curate_api import (CSRF, account, activity, make_client, mir_db,  # noqa: F401
                                   sqlite_url, table_names)
from tests.test_newsletter import answer, api_error
from tests.test_newsletter_api import (add_eligible, adopt, client, free_lock, put_generate,  # noqa: F401
                                       reader, state, with_ai)
from tests.test_summarize_en import FakeClient

TAIWAN = timezone(timedelta(hours=8))
RETURN_STEP = "newsletter_return"
USED_CODE = "newsletter.excluded.used"
LIST_URL = "/api/curation/reports?page_size=100&include_hidden=true"


def route(rid: int) -> str:
    return f"/api/reports/{rid}/newsletter-use"


# ---------- helpers ----------

def tw(month: int, day: int, hour: int = 10, minute: int = 0, second: int = 0) -> datetime:
    """A Taiwan wall-clock time in 2026 (the week starts on Monday 00:00 there)."""
    return datetime(2026, month, day, hour, minute, second, tzinfo=TAIWAN)


def at(client, moment: datetime) -> None:
    client.app.state.clock = lambda: moment.timestamp()


def seed(client, *, adopted=(1, 2, 3, 4)) -> None:
    """#1-#3: adopted, eligible, business reader 3. #4: adopted, eligible, only the research reader 3."""
    for rid in (1, 2, 3):
        add_eligible(client, rid, scores={"業務": 3})
    add_eligible(client, 4, scores={"研發": 3})
    for rid in adopted:
        adopt(client, rid)


def set_fields(client, rid: int, **fields) -> None:
    with Session(client.app.state.engine) as session, session.begin():
        report = session.get(db.Report, rid)
        for name, value in fields.items():
            setattr(report, name, value)


def generate(client, key: str, when: datetime, ids: tuple[int, ...] | None = None):
    """PUT .../generate at `when` with a fake AI that answers for `ids` (None = for nobody, empty newsletter)."""
    at(client, when)
    if ids is not None:
        with_ai(client, answer(ids))
    return put_generate(client, key)


def generate_ok(client, key: str, when: datetime, ids: tuple[int, ...] | None = None) -> dict:
    r = generate(client, key, when, ids)
    assert r.status_code == 200, r.text
    return r.json()["reader"]


def marks(client) -> dict[int, dict | None]:
    """report id -> its newsletter_used field in the curation list (the field must exist on every item)."""
    r = client.get(LIST_URL)
    assert r.status_code == 200, r.text
    out = {}
    for item in r.json()["items"]:
        assert "newsletter_used" in item, f"report #{item['id']} has no newsletter_used field"
        out[item["id"]] = item["newsletter_used"]
    return out


def date_of(mark: dict | None) -> str | None:
    return None if mark is None else mark["date"]


def planned(client, key: str) -> list[int]:
    return [p["id"] for p in reader(client, key)["planned"]]


def left_out(client) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for entry in state(client)["excluded"]:
        out.setdefault(entry["id"], []).append(entry)
    return out


def use_rows(client) -> list[tuple]:
    """The table of the contract: (report_id, used_on, week_start, returned_at, returned_by)."""
    con = sqlite3.connect(client.app.state.engine.url.database)
    try:
        return con.execute("SELECT report_id, used_on, week_start, returned_at, returned_by "
                           "FROM newsletter_use ORDER BY report_id").fetchall()
    finally:
        con.close()


def add_back(client, rid: int, **kwargs):
    return client.put(route(rid), json={"returned": True}, headers=CSRF, **kwargs)


def log_daily_spend(client, when: datetime, cost: float = 2.0) -> None:
    """A newsletter AI cost an hour before `when`, enough to pass the 24-hour cap."""
    created = (when - timedelta(hours=1)).astimezone(UTC).replace(tzinfo=None)
    with Session(client.app.state.engine) as session, session.begin():
        session.add(db.ActivityLog(step="newsletter", cost_usd=cost, created_at=created))


# ---------- the table ----------

def test_nu01_table_has_the_contract_columns_and_is_required():
    model = getattr(db, "NewsletterUse", None)
    assert model is not None, "db.NewsletterUse (table newsletter_use) does not exist yet"
    cols = {c.name for c in model.__table__.columns}
    assert cols == {"report_id", "used_on", "week_start", "used_at", "returned_at", "returned_by"}
    assert [c.name for c in model.__table__.primary_key.columns] == ["report_id"]
    assert model.__table__.name == "newsletter_use"
    assert model.__table__ in database.REQUIRED_TABLES


# ---------- NU-01 to NU-04: marking ----------

def test_nu01_generate_marks_the_reports_in_the_newsletter(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8, 10), (1, 2, 3))
    found = marks(client)
    assert [date_of(found[i]) for i in (1, 2, 3)] == ["2026-12-08"] * 3
    assert found[4] is None
    assert use_rows(client) == [(1, "2026-12-08", "2026-12-07", None, None),
                                (2, "2026-12-08", "2026-12-07", None, None),
                                (3, "2026-12-08", "2026-12-07", None, None)]


def test_nu01_the_label_date_is_the_taiwan_date_not_the_utc_date(client):
    """2026-12-08 17:30 UTC is already 12/09 01:30 in Taiwan."""
    seed(client)
    generate_ok(client, "sales", datetime(2026, 12, 8, 17, 30, tzinfo=UTC), (1, 2, 3))
    assert {date_of(m) for i, m in marks(client).items() if i in (1, 2, 3)} == {"2026-12-09"}
    assert use_rows(client)[0][1:3] == ("2026-12-09", "2026-12-07")


def test_nu01_only_the_reports_that_went_into_this_newsletter_are_marked(client):
    """Generating the research newsletter marks #4 and leaves #1-#3 (business only) alone."""
    seed(client)
    generate_ok(client, "rd", tw(12, 8, 10), (4,))
    found = marks(client)
    assert date_of(found[4]) == "2026-12-08"
    assert [found[i] for i in (1, 2, 3)] == [None, None, None]


def test_nu02_a_saved_needs_review_newsletter_marks_its_reports(client):
    seed(client)
    at(client, tw(12, 8))
    with_ai(client, answer((1, 2, 3, 99)), answer((1, 2, 3, 99)))
    r = put_generate(client, "sales")
    assert r.status_code == 200 and r.json()["reader"]["draft"]["check"] == "needs_review"
    found = marks(client)
    assert [date_of(found[i]) for i in (1, 2, 3)] == ["2026-12-08"] * 3
    assert found[4] is None


class Failure:
    """One way a generate request can fail before anything is saved."""

    def __init__(self, name, status, prepare):
        self.name, self.status, self.prepare = name, status, prepare

    def __repr__(self):
        return self.name


def _ai_error(client, monkeypatch, when):
    client.app.state.llm_client = FakeClient(on_call=api_error)


def _daily_cap(client, monkeypatch, when):
    log_daily_spend(client, when)
    with_ai(client, answer((1, 2, 3)))


def _monthly_cap(client, monkeypatch, when):
    with Session(client.app.state.engine) as session, session.begin():
        session.add(db.AppSetting(key=db.RUN_SETTINGS_KEY, value={"monthly_ai_budget_usd": 0.0},
                                  updated_at=datetime(2026, 12, 1)))
    with_ai(client, answer((1, 2, 3)))


def _busy(client, monkeypatch, when):
    with_ai(client, answer((1, 2, 3)))
    assert newsletter._one_at_a_time.acquire(blocking=False)


def _no_key(client, monkeypatch, when):
    monkeypatch.setattr(newsletter, "has_api_key", lambda: False)
    client.app.state.llm_client = None


FAILURES = [Failure("ai_error", 502, _ai_error), Failure("daily_cap", 429, _daily_cap),
            Failure("monthly_cap", 429, _monthly_cap), Failure("busy", 409, _busy),
            Failure("no_key", 501, _no_key)]


@pytest.mark.parametrize("failure", FAILURES, ids=repr)
def test_nu03_a_failed_generate_marks_nothing_and_keeps_old_marks(client, monkeypatch, failure):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))             # #1-#3 used on 12/08
    before = marks(client)
    rows_before = use_rows(client)
    when = tw(12, 10)                                              # same week: they would be planned again
    at(client, when)
    failure.prepare(client, monkeypatch, when)
    try:
        sales = put_generate(client, "sales")
        research = put_generate(client, "rd")                      # #4 was never used
    finally:
        if newsletter._one_at_a_time.locked():
            newsletter._one_at_a_time.release()
    assert sales.status_code == failure.status, sales.text
    assert research.status_code == failure.status, research.text
    assert marks(client) == before and before[4] is None           # old marks unchanged, #4 still not marked
    assert use_rows(client) == rows_before


def test_nu03_a_conflict_marks_nothing_and_keeps_the_old_mark(client):
    """The saved newsletter changed while the AI was writing: nothing is overwritten, nothing is marked."""
    seed(client)
    draft = generate_ok(client, "sales", tw(12, 8), (1, 2, 3))["draft"]
    before = marks(client)
    at(client, tw(12, 10))
    app = client.app

    def edit_meanwhile():
        from mir.api.database import write_session
        from mir.settings import load_newsletter_settings
        newsletter.save_edit("sales", "typed meanwhile", draft["updated_at"], engine=app.state.engine,
                             write_session=lambda: write_session(app.state.write_engine), by="other tab",
                             settings=load_newsletter_settings())

    client.app.state.llm_client = FakeClient(answer((1, 2, 3)), on_call=edit_meanwhile)
    r = put_generate(client, "sales")
    assert r.status_code == 409, r.text
    assert marks(client) == before
    assert {date_of(m) for i, m in before.items() if i in (1, 2, 3)} == {"2026-12-08"}


def test_nu04_editing_the_content_does_not_change_the_marks(client):
    seed(client)
    draft = generate_ok(client, "sales", tw(12, 8), (1, 2, 3))["draft"]
    at(client, tw(12, 15))
    r = client.put("/api/newsletter/sales", json={"markdown": "# 我改過的\n", "updated_at": draft["updated_at"]},
                   headers=CSRF)
    assert r.status_code == 200, r.text
    found = marks(client)
    assert [date_of(found[i]) for i in (1, 2, 3)] == ["2026-12-08"] * 3
    assert use_rows(client) == [(i, "2026-12-08", "2026-12-07", None, None) for i in (1, 2, 3)]


# ---------- NU-05 to NU-10: the same issue, the next issue ----------

def test_nu05_regenerating_in_the_same_week_still_includes_the_same_reports(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 11))                                          # Friday, same week
    assert planned(client, "sales") == [1, 2, 3]
    assert left_out(client) == {}
    draft = generate_ok(client, "sales", tw(12, 11), (1, 2, 3))["draft"]
    assert "Report 1" in draft["markdown"] and "Report 3" in draft["markdown"]
    found = marks(client)
    assert [date_of(found[i]) for i in (1, 2, 3)] == ["2026-12-11"] * 3
    assert use_rows(client) == [(i, "2026-12-11", "2026-12-07", None, None) for i in (1, 2, 3)]


def test_nu06_next_week_the_used_reports_are_left_out_with_a_reason(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 14, 10))                                      # Monday of the next week
    assert planned(client, "sales") == []
    gone = left_out(client)
    assert sorted(gone) == [1, 2, 3]
    for rid in (1, 2, 3):
        [entry] = gone[rid]
        assert entry["reason"] == "已用於 12/08 電子報"
        assert entry["code"] == USED_CODE
        assert entry["params"] == {"date": "2026-12-08"}
        assert entry["reader"] is None
        assert entry["title"] == f"Report {rid}"
    assert planned(client, "rd") == [4]                              # an unused report is still planned


def test_nu06_a_used_report_that_cannot_be_planned_anyway_keeps_its_original_reason(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    set_fields(client, 2, summary_check="needs_review")
    at(client, tw(12, 15))
    gone = left_out(client)
    [entry] = gone[2]
    assert entry["code"] == "newsletter.excluded.needs_review" and entry["reason"] == "摘要需人工確認"
    assert gone[1][0]["code"] == USED_CODE and gone[3][0]["code"] == USED_CODE


def test_nu06_marks_do_not_hide_reports_in_the_same_week_but_the_next_week_does(client):
    """The boundary is the Monday; one second earlier the report is still plannable."""
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 13, 23, 59, 59))
    assert planned(client, "sales") == [1, 2, 3]
    at(client, tw(12, 14, 0, 0, 0))
    assert planned(client, "sales") == []


def test_nu07_used_in_one_newsletter_means_in_none_of_the_four(client):
    seed(client)
    generate_ok(client, "rd", tw(12, 8), (4,))                      # #4 only went into the research one
    set_fields(client, 4, readers=json.dumps(
        [{"reader": n, "score": 3, "reason": f"{n} 的理由"} for n in ("業務", "研發", "PM", "主管")],
        ensure_ascii=False))
    at(client, tw(12, 15))
    for key in ("sales", "rd", "pm", "ceo"):
        assert 4 not in planned(client, key), key
    entries = left_out(client)[4]
    assert len(entries) == 1                                          # listed once, not once per newsletter
    assert entries[0]["code"] == USED_CODE and entries[0]["reader"] is None
    assert entries[0]["params"] == {"date": "2026-12-08"}


def test_nu08_the_week_changes_at_monday_midnight_in_taiwan(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 13, 23, 59), (1, 2, 3))     # Sunday 23:59
    assert use_rows(client)[0][1:3] == ("2026-12-13", "2026-12-07")
    at(client, tw(12, 14, 0, 0))                                      # Monday 00:00
    assert planned(client, "sales") == []
    gone = left_out(client)
    for rid in (1, 2, 3):
        assert gone[rid][0]["reason"] == "已用於 12/13 電子報" and gone[rid][0]["params"] == {"date": "2026-12-13"}


def test_nu08_the_boundary_is_taiwan_time_not_utc(client):
    """Sunday 12/13 16:00 UTC is Monday 00:00 in Taiwan; Sunday 15:59 UTC is still Sunday there."""
    seed(client)
    generate_ok(client, "sales", tw(12, 10), (1, 2, 3))
    at(client, datetime(2026, 12, 13, 15, 59, tzinfo=UTC))
    assert planned(client, "sales") == [1, 2, 3]
    at(client, datetime(2026, 12, 13, 16, 0, tzinfo=UTC))
    assert planned(client, "sales") == []


def test_nu09_when_every_report_was_used_last_week_the_issue_is_empty(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 15))
    assert planned(client, "sales") == []
    ai = with_ai(client)
    draft = generate_ok(client, "sales", tw(12, 15))["draft"]
    assert newsletter.EMPTY_NOTE == "本期沒有適合這類讀者的採用報告。"
    assert newsletter.EMPTY_NOTE in draft["markdown"] and draft["check"] == "ok"
    assert ai.calls == []                                            # no AI call, like a newsletter with no reports
    # an empty issue marks nothing: the old marks stay
    assert use_rows(client) == [(i, "2026-12-08", "2026-12-07", None, None) for i in (1, 2, 3)]


def test_nu10_a_newsletter_saved_last_week_asks_to_be_regenerated(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 8, 12))
    assert reader(client, "sales")["draft"]["stale"] is False
    at(client, tw(12, 15))                                           # now none of the three is planned
    assert reader(client, "sales")["draft"]["stale"] is True
    assert reader(client, "sales")["planned"] == []


# ---------- NU-11 to NU-15: add back ----------

def test_nu11_add_back_moves_the_report_to_the_planned_list(client, account):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 15))
    assert 1 in left_out(client)
    r = add_back(client, 1)
    assert r.status_code == 200, r.text
    assert r.json() == {"report_id": 1, "newsletter_used": None}
    assert planned(client, "sales") == [1]
    gone = left_out(client)
    assert 1 not in gone and sorted(gone) == [2, 3]
    assert marks(client)[1] is None                                  # the curation card loses its label
    assert date_of(marks(client)[2]) == "2026-12-08"
    row = use_rows(client)[0]
    assert row[0] == 1 and row[3] is not None and row[4] == account["username"]
    rows = activity(client, RETURN_STEP)
    assert len(rows) == 1
    assert rows[0].reason == f"report=#1 | by {account['username']}"
    assert rows[0].status == "ok" and rows[0].error is None


def test_nu11_add_back_works_for_a_report_of_another_newsletter(client):
    seed(client)
    generate_ok(client, "rd", tw(12, 8), (4,))
    at(client, tw(12, 15))
    assert planned(client, "rd") == []
    assert add_back(client, 4).status_code == 200
    assert planned(client, "rd") == [4]


def test_nu12_generating_after_an_add_back_marks_the_report_again_with_the_new_date(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 15))
    assert add_back(client, 1).status_code == 200
    generate_ok(client, "sales", tw(12, 16), (1,))
    assert date_of(marks(client)[1]) == "2026-12-16"
    assert use_rows(client)[0] == (1, "2026-12-16", "2026-12-14", None, None)    # returned_at cleared again
    at(client, tw(12, 21, 9))                                        # the Monday after
    assert planned(client, "sales") == []
    [entry] = left_out(client)[1]
    assert entry["reason"] == "已用於 12/16 電子報" and entry["params"] == {"date": "2026-12-16"}


def test_nu13_add_back_does_not_jump_the_8_report_limit(client):
    """#1 is the oldest; eight newer reports fill the business newsletter; #1 stays out with the cap reason."""
    add_eligible(client, 1, scores={"業務": 3}, published_at=datetime(2026, 11, 1))
    adopt(client, 1)
    generate_ok(client, "sales", tw(12, 8), (1,))
    for rid in range(11, 19):
        add_eligible(client, rid, scores={"業務": 3}, published_at=datetime(2026, 12, 1))
        adopt(client, rid)
    at(client, tw(12, 15))
    assert planned(client, "sales") == list(range(11, 19))          # 8 reports; #1 is left out as used
    assert left_out(client)[1][0]["code"] == USED_CODE
    assert add_back(client, 1).status_code == 200
    assert planned(client, "sales") == list(range(11, 19))          # same eight: add back does not rank first
    [entry] = left_out(client)[1]
    assert entry["code"] == "newsletter.excluded.over_cap"
    assert entry["reason"] == "超過每份 8 篇上限" and entry["reader"] == "業務" and entry["params"] == {"cap": 8}


def test_nu13_an_added_back_report_that_ranks_first_is_planned_first(client):
    """Same rules as any report: newer first, so an added-back newer report is first, not last."""
    add_eligible(client, 1, scores={"業務": 3}, published_at=datetime(2026, 12, 3))
    add_eligible(client, 2, scores={"業務": 3}, published_at=datetime(2026, 11, 1))
    adopt(client, 1)
    adopt(client, 2)
    generate_ok(client, "sales", tw(12, 8), (1, 2))
    at(client, tw(12, 15))
    assert add_back(client, 2).status_code == 200
    assert add_back(client, 1).status_code == 200
    assert planned(client, "sales") == [1, 2]


def test_nu14_a_refused_add_back_changes_nothing_and_says_why(client):
    """The page shows the error on the row; the server side of it: 404 for an unknown report, nothing written."""
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 15))
    rows_before = use_rows(client)
    r = add_back(client, 9999)
    assert r.status_code == 404 and r.json()["code"] == "report.not_found" and r.json()["detail"]
    assert use_rows(client) == rows_before and activity(client, RETURN_STEP) == []
    assert 1 in left_out(client)


def test_nu15_adding_back_twice_is_a_no_op_the_second_time(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 15))
    first = add_back(client, 1)
    after_first = use_rows(client)
    second = add_back(client, 1)
    assert first.status_code == 200 and second.status_code == 200
    assert second.json() == {"report_id": 1, "newsletter_used": None}
    assert use_rows(client) == after_first                           # returned_at and returned_by did not move
    assert len(activity(client, RETURN_STEP)) == 1
    assert planned(client, "sales") == [1]


# ---------- NU-16 and NU-17: the curation list ----------

def test_nu16_the_curation_list_has_the_used_date_and_nothing_else_changes(client):
    seed(client)
    before = client.get(LIST_URL).json()
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    after = client.get(LIST_URL).json()
    by_id = {i["id"]: i for i in after["items"]}
    assert by_id[1]["newsletter_used"] == {"date": "2026-12-08"}
    assert by_id[4]["newsletter_used"] is None
    assert after["adopted_total"] == before["adopted_total"] == 4
    assert after["total"] == before["total"]
    assert client.get("/api/curation/reports?decision=adopted").json()["total"] == 4
    # the mark is shown whichever week it is (not only this week)
    at(client, tw(12, 30))
    assert client.get(LIST_URL).json()["items"] and date_of(marks(client)[1]) == "2026-12-08"


def test_nu16_the_field_is_exactly_date_only(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    assert marks(client)[1] == {"date": "2026-12-08"}


def test_nu17_unadopting_and_adopting_again_keeps_the_mark(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    adopt(client, 1, "undecided")
    adopt(client, 1)
    assert date_of(marks(client)[1]) == "2026-12-08"
    assert use_rows(client)[0] == (1, "2026-12-08", "2026-12-07", None, None)
    at(client, tw(12, 15))
    assert 1 not in planned(client, "sales")
    assert left_out(client)[1][0]["code"] == USED_CODE


# ---------- NU-18: the code and the params the page translates ----------

def test_nu18_the_reason_has_chinese_text_a_code_and_an_iso_date_param(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))    # all three planned reports answered, so no rewrite
    at(client, tw(12, 15))
    [entry] = left_out(client)[1]
    assert entry["reason"] == "已用於 12/08 電子報"                  # Chinese mode shows this as it is
    assert entry["code"] == USED_CODE
    assert entry["params"] == {"date": "2026-12-08"}                 # English mode formats this as 12/08


# ---------- NU-19: the add-back route is a write route ----------

def test_nu19_the_route_exists_and_is_put_only(client):
    seed(client)
    for method in ("GET", "POST", "DELETE", "PATCH"):
        assert client.request(method, route(1), json={"returned": True}, headers=CSRF).status_code == 405, method
    assert client.put(route(1) + "/", json={"returned": True}, headers=CSRF).status_code == 404


def test_nu19_needs_login(make_client):
    anonymous = make_client(log_in=False)
    r = anonymous.put(route(1), json={"returned": True}, headers=CSRF)
    assert r.status_code == 401 and r.json()["code"] == "auth.not_logged_in"


@pytest.mark.parametrize("headers", [{}, {"Origin": "https://evil.example"},
                                     {**CSRF, "Origin": "https://evil.example"}], ids=["no_header", "foreign_origin",
                                                                                      "header_and_foreign_origin"])
def test_nu19_needs_the_csrf_header_and_the_same_origin(client, headers):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 15))
    rows_before = use_rows(client)
    r = client.put(route(1), json={"returned": True}, headers=headers)
    assert r.status_code == 403
    assert use_rows(client) == rows_before and activity(client, RETURN_STEP) == []


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data"])
def test_nu19_needs_a_json_body(client, content_type):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 15))
    rows_before = use_rows(client)
    r = client.put(route(1), content=json.dumps({"returned": True}), headers={**CSRF, "Content-Type": content_type})
    assert r.status_code == 415
    assert use_rows(client) == rows_before and activity(client, RETURN_STEP) == []


def test_nu19_login_is_checked_before_the_cross_site_check_and_that_before_json(make_client):
    anonymous = make_client(log_in=False)
    assert anonymous.put(route(1), json={"returned": True}, headers={}).status_code == 401
    logged_in = make_client()
    r = logged_in.put(route(1), content="x", headers={"Content-Type": "text/plain"})
    assert r.status_code == 403                                       # no X-MIR-Request: 403 before 415


@pytest.mark.parametrize("body", [{}, {"returned": False}, {"returned": None}, {"returned": True, "extra": 1},
                                  {"extra": 1}, []], ids=["empty", "false", "null", "extra_field", "wrong_field",
                                                          "list"])
def test_nu19_only_returned_true_is_accepted(client, body):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    at(client, tw(12, 15))
    rows_before = use_rows(client)
    r = client.put(route(1), json=body, headers=CSRF)
    assert r.status_code == 422, r.text
    assert use_rows(client) == rows_before and activity(client, RETURN_STEP) == []


@pytest.mark.parametrize("rid", ["99999999999999999999", str(2 ** 63), "0", "-1", "abc"])
def test_nu19_a_huge_or_bad_report_id_is_422(client, rid):
    r = client.put(f"/api/reports/{rid}/newsletter-use", json={"returned": True}, headers=CSRF)
    assert r.status_code == 422, r.text
    assert activity(client, RETURN_STEP) == []


def test_nu19_an_unknown_report_in_range_is_404(client):
    r = add_back(client, 12345)
    assert r.status_code == 404 and r.json()["code"] == "report.not_found" and r.json()["detail"]
    assert activity(client, RETURN_STEP) == []


def test_nu19_a_report_that_is_not_marked_answers_200_and_changes_nothing(client):
    seed(client)
    generate_ok(client, "sales", tw(12, 8), (1, 2, 3))
    rows_before = use_rows(client)
    r = add_back(client, 4)                                           # #4 was never used
    assert r.status_code == 200 and r.json() == {"report_id": 4, "newsletter_used": None}
    assert use_rows(client) == rows_before
    assert activity(client, RETURN_STEP) == []
    r = add_back(client, 1)                                           # used, but not yet returned: this one counts
    assert r.status_code == 200 and len(activity(client, RETURN_STEP)) == 1


def test_nu19_a_report_with_no_row_at_all_answers_200_and_writes_nothing(client):
    seed(client)
    r = add_back(client, 1)
    assert r.status_code == 200 and r.json() == {"report_id": 1, "newsletter_used": None}
    assert use_rows(client) == [] and activity(client, RETURN_STEP) == []


# ---------- NU-20: the old data on the day of the upgrade ----------

def build_old_db(path: Path, *, with_use_table: bool, drop: tuple[str, ...] = ()) -> None:
    """A database from before this feature: four saved newsletters, three reports, no newsletter_use table.
    sales (12/02 Taiwan, written 12/01 20:00 UTC): #1 #2 | rd (11/25): #2 #3 #99 (no such report)
    pm (12/02 11:00 Taiwan): #3 | ceo: nothing in it (an empty issue)"""
    engine = create_engine(sqlite_url(path))
    keep = [t for t in db.Base.metadata.sorted_tables
            if t.name not in drop and (with_use_table or t.name != "newsletter_use")]
    db.Base.metadata.create_all(engine, tables=keep)
    with Session(engine) as session, session.begin():
        for rid in (1, 2, 3):
            session.add(db.Report(id=rid, url=f"https://example.com/r{rid}", title=f"Report {rid}",
                                  source_domain="example.com", status="summarized", relevance_level="高",
                                  summary_basis="full_text", summary_check="ok", summary="摘要",
                                  keyword_id="MT-08", library="Public source", category="Market Trend",
                                  readers=json.dumps([{"reader": "業務", "score": 3, "reason": "理由"}],
                                                     ensure_ascii=False),
                                  created_at=datetime(2026, 11, rid, 10, 0)))
        for key, ids, generated in (("業務", [1, 2], datetime(2026, 12, 1, 20, 0)),
                                    ("研發", [2, 3, 99], datetime(2026, 11, 25, 10, 0)),
                                    ("PM", [3], datetime(2026, 12, 2, 3, 0)),
                                    ("主管", [], datetime(2026, 12, 5, 3, 0))):
            session.add(db.NewsletterDraft(reader=key, report_ids=ids, ai_markdown="# x", markdown="# x", check="ok",
                                           generated_at=generated, generated_by="client",
                                           updated_at=generated, updated_by="client"))
    engine.dispose()


def raw_use_rows(path: Path) -> list[tuple]:
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT report_id, used_on, week_start, returned_at, returned_by "
                           "FROM newsletter_use ORDER BY report_id").fetchall()
    finally:
        con.close()


def run_migrate(path: Path) -> tuple[int, str]:
    lines: list[str] = []
    code = migrate_command({"MIR_DB_PATH": str(path)}, out=lines.append)
    return code, "\n".join(lines)


def test_nu20_the_api_asks_for_a_migrate_when_the_table_is_missing(tmp_path):
    path = tmp_path / "old.db"
    build_old_db(path, with_use_table=False)
    assert "newsletter_use" not in table_names(path)
    with pytest.raises(ApiConfigError, match="newsletter_use"):
        open_report_db(ApiSettings(db_path=path))


def test_nu20_migrate_marks_the_reports_of_the_saved_newsletters_as_used(tmp_path):
    path = tmp_path / "old.db"
    build_old_db(path, with_use_table=False)
    code, out = run_migrate(path)
    assert code == 0, out
    assert "newsletter_use" in table_names(path)
    # the date is the Taiwan date of generated_at; the report in several newsletters gets the latest one;
    # #99 does not exist, so it gets no row; the empty newsletter adds none
    assert raw_use_rows(path) == [(1, "2026-12-02", "2026-11-30", None, None),
                                  (2, "2026-12-02", "2026-11-30", None, None),
                                  (3, "2026-12-02", "2026-11-30", None, None)]
    open_report_db(ApiSettings(db_path=path))                         # the API starts now


def test_nu20_backfilled_rows_have_used_at_from_the_draft_and_week_start_is_the_taiwan_monday(tmp_path):
    """used_at = generated_at of the newest draft that holds the report (UTC); week_start = Monday (Taiwan) of used_on;
    returned_at and returned_by stay empty."""
    path = tmp_path / "old.db"
    build_old_db(path, with_use_table=False)
    assert run_migrate(path)[0] == 0
    con = sqlite3.connect(path)
    try:
        rows = con.execute("SELECT report_id, used_on, week_start, used_at, returned_at, returned_by "
                           "FROM newsletter_use ORDER BY report_id").fetchall()
    finally:
        con.close()
    assert [r[0] for r in rows] == [1, 2, 3]
    expected_used_at = {1: datetime(2026, 12, 1, 20, 0), 2: datetime(2026, 12, 1, 20, 0), 3: datetime(2026, 12, 2, 3, 0)}
    for report_id, used_on, week_start, used_at, returned_at, returned_by in rows:
        assert datetime.fromisoformat(used_at) == expected_used_at[report_id]      # naive UTC, as the other columns
        taiwan_day = expected_used_at[report_id].replace(tzinfo=UTC).astimezone(TAIWAN).date()
        assert used_on == taiwan_day.isoformat()
        assert week_start == (taiwan_day - timedelta(days=taiwan_day.weekday())).isoformat()
        assert returned_at is None and returned_by is None


def test_nu20_upgrade_schema_alone_does_the_backfill_in_the_same_run(tmp_path):
    path = tmp_path / "old.db"
    build_old_db(path, with_use_table=False)
    upgrade_schema(path, 5.0)
    assert [r[0] for r in raw_use_rows(path)] == [1, 2, 3]


def test_nu20_migrating_twice_does_not_change_the_rows(tmp_path):
    path = tmp_path / "old.db"
    build_old_db(path, with_use_table=False)
    assert run_migrate(path)[0] == 0
    first = raw_use_rows(path)
    assert first, "nothing was backfilled"
    assert run_migrate(path)[0] == 0
    assert raw_use_rows(path) == first


def test_nu20_no_backfill_when_the_table_already_exists(tmp_path):
    """A database that already has the table (and any rows or none) keeps it as it is, even if something else
    still needs upgrading (app_settings is missing here, so the migrate really runs)."""
    path = tmp_path / "half.db"
    build_old_db(path, with_use_table=True, drop=("app_settings",))
    assert "newsletter_use" in table_names(path)
    assert "app_settings" not in table_names(path)
    code, out = run_migrate(path)
    assert code == 0, out
    assert "app_settings" in table_names(path)
    assert raw_use_rows(path) == []


def test_nu20_after_the_upgrade_this_weeks_issue_leaves_the_old_reports_out(make_client, tmp_path):
    path = tmp_path / "old.db"
    build_old_db(path, with_use_table=False)
    assert run_migrate(path)[0] == 0
    app_client = make_client(db_path=path)
    for rid in (1, 2, 3):
        adopt(app_client, rid)
    at(app_client, tw(12, 9, 10))                                     # the week after the saved newsletters
    assert planned(app_client, "sales") == []
    gone = left_out(app_client)
    assert sorted(gone) == [1, 2, 3]
    for rid in (1, 2, 3):
        assert gone[rid][0]["code"] == USED_CODE and gone[rid][0]["params"] == {"date": "2026-12-02"}
        assert gone[rid][0]["reason"] == "已用於 12/02 電子報"
    assert date_of(marks(app_client)[1]) == "2026-12-02"
