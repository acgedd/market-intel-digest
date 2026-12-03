"""The seeded reports that web/e2e/evidence.spec.ts opens must give the rows it expects."""

from __future__ import annotations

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
