"""Tests for mir.filter.check_dates (pure code, no AI)."""

from datetime import date

import pytest
from sqlalchemy.orm import Session

from mir import db
from mir.filter import check_dates
from mir.keywords import KeywordConfig, QueryRule, Topic

TODAY = date(2026, 11, 11)


def topic(id_, category):
    return Topic(id=id_, category=category, subcategory="", topic_en=id_, topic_zh=id_,
                 keywords_en=(), keywords_zh=(), priority="P1", product_lines=(), readers=(), note="")


CONFIG = KeywordConfig(
    topics=[topic("MT-01", "Market Trend"), topic("EV-01", "Industry Event")],
    product_lines=[], exclusions=[],
    query_rules=[QueryRule("日期", "預設只收錄過去 12 個月內發布；展會相關保留當屆與前一屆")],
)


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'f.db').as_posix()}"))


def add(engine, keyword_id, published, extract_status="ok", status="new"):
    with Session(engine) as session, session.begin():
        r = db.Report(url=f"https://a.com/{keyword_id}/{published}/{extract_status}/{status}",
                      source_domain="a.com", keyword_id=keyword_id, published_at=published,
                      extract_status=extract_status, status=status)
        session.add(r)
        session.flush()
        return r.id


def get(engine, report_id):
    with Session(engine) as session:
        return session.get(db.Report, report_id)


def test_old_report_excluded_with_reason(engine):
    rid = add(engine, "MT-01", date(2025, 11, 10))  # one day before the 12-month cutoff
    s = check_dates(CONFIG, engine=engine, today=TODAY, run_id="d1")
    r = get(engine, rid)
    assert r.status == "excluded" and r.date_status == "too_old"
    assert r.status_reason == "發布超過 12 個月"
    assert s.counts["too_old"] == 1


def test_recent_report_kept(engine):
    rid = add(engine, "MT-01", date(2025, 11, 11))  # exactly at cutoff
    check_dates(CONFIG, engine=engine, today=TODAY)
    r = get(engine, rid)
    assert r.status == "new" and r.date_status == "ok"


def test_unknown_date_is_kept_and_marked(engine):
    rid = add(engine, "MT-01", None)
    check_dates(CONFIG, engine=engine, today=TODAY)
    r = get(engine, rid)
    assert r.status == "new" and r.date_status == "unknown"


def test_event_keeps_previous_edition(engine):
    kept = add(engine, "EV-01", date(2025, 3, 1))   # 20 months old, within 24
    old = add(engine, "EV-01", date(2024, 10, 1))   # beyond 24 months
    check_dates(CONFIG, engine=engine, today=TODAY)
    assert get(engine, kept).status == "new"
    assert get(engine, old).status == "excluded"
    assert get(engine, old).status_reason.startswith("發布超過 24 個月")


def test_ev_prefix_is_event_even_if_topic_disabled(engine):
    rid = add(engine, "EV-99", date(2025, 3, 1))  # not in the enabled topic list
    check_dates(CONFIG, engine=engine, today=TODAY)
    assert get(engine, rid).status == "new"


def test_only_extracted_new_reports_are_checked(engine):
    not_extracted = add(engine, "MT-01", date(2020, 1, 1), extract_status=None)
    excluded = add(engine, "MT-01", date(2020, 1, 1), status="excluded")
    check_dates(CONFIG, engine=engine, today=TODAY)
    assert get(engine, not_extracted).date_status is None
    assert get(engine, excluded).date_status is None


def test_every_report_logged_and_run_is_idempotent(engine):
    add(engine, "MT-01", date(2020, 1, 1))
    add(engine, "MT-01", None)
    add(engine, "MT-01", date(2026, 10, 1))
    check_dates(CONFIG, engine=engine, today=TODAY, run_id="d1")
    log = db.recent_activity(run_id="d1", engine=engine)
    assert [r.step for r in log].count("date_check") == 3
    assert log[0].step == "date_check_run" and log[0].result_count == 3 and log[0].kept_count == 2
    assert "日期不明" in " ".join(r.reason for r in log)
    assert sum(check_dates(CONFIG, engine=engine, today=TODAY).counts.values()) == 0  # nothing left
