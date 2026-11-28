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
    """reports.spec.ts counts the 高 and 中 reports."""
    assert {r["relevance_level"] for r in _reports() if r["id"] in (13, 14)} == {"低"}
