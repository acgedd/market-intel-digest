"""The seeded reports that web/e2e/evidence.spec.ts opens must give the rows it expects."""

from __future__ import annotations

from datetime import timezone

from mir import db
from mir.api.routes_reports import detail_item
from tests.e2e_seed import _reports


def seeded_detail(rid: int) -> dict:
    [row] = [r for r in _reports() if r["id"] == rid]
    return detail_item(db.Report(**row))


def rows_of(rid: int) -> list[tuple]:
    return [(e["number"], e["found"], e["omitted"], e["source_sentence"] is not None)
            for e in seeded_detail(rid)["number_evidence"]]


def test_report_13_has_one_shown_row_and_one_left_out_by_the_limit():
    assert rows_of(13) == [("1,250 億元", True, False, True), ("3,400 台", True, True, False)]


def test_report_14_has_a_number_that_is_not_in_its_text():
    assert rows_of(14) == [("7,777", False, False, False)]


def test_evidence_reports_do_not_change_the_list_counts():
    """curate-filters.spec.ts and report-detail.spec.ts count the 高 and 中 reports."""
    assert {r["relevance_level"] for r in _reports() if r["id"] in (13, 14)} == {"低"}


def _default_list():
    """What the 挑選與歸類 default list shows (相關度 高 and 中; hidden ones only when adopted)."""
    from tests.e2e_seed import ADOPTED_IDS

    def hidden(r: dict) -> bool:
        return r.get("status") == "excluded" or r.get("duplicate_of") is not None or bool(r.get("content_insufficient"))

    return [r for r in _reports()
            if r["relevance_level"] in ("高", "中") and (not hidden(r) or r["id"] in ADOPTED_IDS)]


def test_ui_curate_numbers_for_the_count_row():
    """web/e2e/ui-curate.spec.ts (UC-01, UC-03, UC-04): 7 reports in the default list, 5 undecided, 2 found this week."""
    from tests.e2e_seed import ADOPTED_IDS, found_this_week

    shown = _default_list()
    assert [r["id"] for r in shown] == [1, 2, 3, 4, 7, 10, 11]
    assert sorted(r["id"] for r in shown if r["id"] not in ADOPTED_IDS) == [2, 3, 4, 10, 11]
    # "found this week" is created_at on or after the Monday date at 00:00 (what the list API compares)
    monday = found_this_week(0)
    assert [r["id"] for r in shown if r["created_at"] >= monday] == [10, 11]
    # nothing else is that new, whatever the day: the other reports are all from 2026-11-20 and before
    assert all(r["created_at"] < monday for r in _reports() if r["id"] not in (10, 11))
    # the order of the list (newest first, then the larger id) is the one it had before: 11, 10, 7, 4, 3, 2, 1
    order = sorted(shown, key=lambda r: (r["created_at"], r["id"]), reverse=True)
    assert [r["id"] for r in order] == [11, 10, 7, 4, 3, 2, 1]


def test_ui_curate_found_this_week_is_in_the_current_taiwan_week():
    from datetime import datetime, timedelta

    from tests.e2e_seed import TAIPEI, found_this_week

    taipei = found_this_week(0).replace(tzinfo=timezone.utc).astimezone(TAIPEI)
    today = datetime.now(TAIPEI).date()
    assert taipei.weekday() == 0  # a Monday in Taipei time as well
    assert taipei.date() == today - timedelta(days=today.weekday())  # the Monday of this Taiwan week
    assert found_this_week(2) - found_this_week(1) == timedelta(minutes=1)


def test_ui_curate_long_title_and_paging_reports_are_low():
    """UC-12 needs a ~120 character title without spaces; UC-11 needs 相關度 低 to have two pages. All of them are 低."""
    from tests.e2e_seed import LONG_TITLE, PAGING_IDS

    rows = _reports()
    long_row = next(r for r in rows if r["title"] == LONG_TITLE)
    assert len(LONG_TITLE) == 120 and " " not in LONG_TITLE
    assert long_row["relevance_level"] == "低" and long_row["source_domain"] == "long-title.example.com"
    assert {r["relevance_level"] for r in rows if r["id"] == long_row["id"] or r["id"] in PAGING_IDS} == {"低"}
    low = [r for r in rows if r["relevance_level"] == "低"]
    assert len(low) == 24  # 5, 13, 14, the long title, and 16-35: two pages of 20
    assert not any(r.get("duplicate_of") or r.get("content_insufficient") or r.get("status") == "excluded" for r in low)
    assert [r["id"] for r in rows] == list(range(1, 36))


def test_newsletter_seed_matches_the_plan(tmp_path):
    """The seeded 研發 newsletter is not stale; report 7 is adopted but left out as a near-duplicate;
    reports that other specs adopt and reset (4, 10, 14) stay undecided."""
    from sqlalchemy.orm import Session

    from mir.curation import adopted_report_ids
    from mir.newsletter import plan_newsletters, reader_state
    from mir.settings import load_newsletter_settings
    from tests.e2e_seed import NEWSLETTER_RD_MARKDOWN, _seed_newsletter

    engine = db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'seed.db').as_posix()}"))
    with Session(engine) as session:
        for row in _reports():
            session.add(db.Report(**row))
        session.commit()
        _seed_newsletter(session)
        assert sorted(adopted_report_ids(session)) == [1, 7]
        plan = plan_newsletters(session, load_newsletter_settings())
        assert plan.by_reader["研發"] == [1]
        assert [(e.report_id, e.reason) for e in plan.excluded] == [(7, "近似重複（和 #1 重複）")]
        draft = reader_state(session, "研發", plan)["draft"]
        assert draft["stale"] is False and draft["edited"] is False and draft["check"] == "ok"
        assert draft["updated_at"].endswith(".123Z")
    assert "<b>x</b>" in NEWSLETTER_RD_MARKDOWN and "(https://" in NEWSLETTER_RD_MARKDOWN
    engine.dispose()


def test_keyword_seed_has_three_topics_for_the_settings_spec(tmp_path, monkeypatch):
    """web/e2e/settings.spec.ts expects two P1 topics (on by default) and one P2 (off), no notes."""
    import tests.e2e_seed as seed
    from mir.keywords import load_keyword_json

    monkeypatch.setattr(seed, "_temp_base", lambda: tmp_path)
    folder = tmp_path / (seed.PREFIX + "keywords-test")
    folder.mkdir()
    path = folder / "keywords-e2e.json"
    seed._write_keywords(path)
    config = load_keyword_json(path)
    assert [(t.id, t.priority) for t in config.topics] == [("E2E-01", "P1"), ("E2E-02", "P1"), ("E2E-03", "P2")]
    assert all(t.note == "" for t in config.topics)


# ---------- 「已用於電子報」 (web/e2e/newsletter-used.spec.ts, docs/features/newsletter_used.feature) ----------

def test_newsletter_use_seed_report_2_was_used_in_an_earlier_week_and_not_returned():
    """The e2e database has one newsletter_use row: report 2, used last week (Taiwan time), not added back. That is
    what makes NU-06, NU-11, NU-16 and NU-18 testable without calling the AI. The week of the row is always an
    earlier week than the one the tests run in, so it never turns into 'same week' on a Monday morning."""
    import sqlite3
    from datetime import date, datetime, timedelta

    from tests import e2e_seed

    made = e2e_seed.create()
    try:
        con = sqlite3.connect(made["db"])
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            assert "newsletter_use" in tables, "the seed database has no newsletter_use table"
            rows = con.execute("SELECT report_id, used_on, week_start, returned_at, returned_by "
                               "FROM newsletter_use ORDER BY report_id").fetchall()
        finally:
            con.close()
    finally:
        e2e_seed.cleanup(made["dir"])
    assert [r[0] for r in rows] == [2]
    [(_, used_on, week_start, returned_at, returned_by)] = rows
    today = datetime.now(e2e_seed.TAIPEI).date()
    this_monday = today - timedelta(days=today.weekday())
    used, week = date.fromisoformat(used_on), date.fromisoformat(week_start)
    assert week.weekday() == 0 and week <= used < week + timedelta(days=7)      # week_start is the Monday of used_on
    assert week < this_monday                                                   # an earlier week than the current one
    assert returned_at is None and returned_by is None


def test_newsletter_use_seed_does_not_change_the_list_counts_or_the_adopted_reports():
    """Report 2 stays undecided: the 7 reports of the default list, 待挑選 5 and 已採用 2 are as before."""
    from tests.e2e_seed import ADOPTED_IDS

    assert 2 not in ADOPTED_IDS
    assert [r["id"] for r in _default_list()] == [1, 2, 3, 4, 7, 10, 11]
