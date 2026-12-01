"""s22 newsletter, Task B1: table, settings, planning and Markdown (no AI).

Temporary SQLite only: no network, no cost, no real data.
"""

from __future__ import annotations

import json
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from mir import db, newsletter
from mir.api import database
from mir.api.cli import migrate_command
from mir.api.config import ApiConfigError, ApiSettings
from mir.api.database import open_report_db
from mir.newsletter import (INTERNAL_LABEL, NO_LINK_NOTE, SNIPPET_LABEL, _left_out_reason, plan_newsletters,
                            reader_state, render_markdown, reports_without_link)
from mir.quality import newsletter_eligible
from mir.settings import SettingsError, load_newsletter_settings
from tests.test_curate_api import make_old_db, sqlite_url, table_names

SETTINGS = load_newsletter_settings()
ISSUE = date(2026, 12, 1)


@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'nl.db').as_posix()}"))


def readers(**scores: int | None) -> str:
    """readers JSON: scores keyed by reader name; a None score leaves the key out (old format)."""
    rows = []
    for name in ("業務", "研發", "PM", "主管"):
        score = scores.get(name, 1)
        row = {"reader": name, "reason": f"{name} 的理由"}
        if score is not None:
            row["score"] = score
        rows.append(row)
    return json.dumps(rows, ensure_ascii=False)


def add(engine, n: int, *, adopted: bool = True, decision: str | None = None, scores=None, primary=None,
        published=None, **fields) -> int:
    """Insert report #n (the id is fixed so tests can name it) that is eligible by default."""
    values = dict(id=n, url=f"https://example.com/r{n}", title=f"Report {n}", source_domain="example.com",
                  status="summarized", relevance_level="高", summary_basis="full_text", summary_check="ok",
                  summary="摘要", readers=readers(**(scores if scores is not None else {"研發": 3})), primary_reader=primary,
                  published_at=published)
    values.update(fields)
    with Session(engine) as session, session.begin():
        session.add(db.Report(**values))
        session.flush()
        if adopted or decision:
            session.add(db.ReportCuration(report_id=n, decision=decision or "adopted"))
    return n


def plan(engine):
    with Session(engine) as session:
        return plan_newsletters(session, SETTINGS)


# ---------- planning ----------

def test_only_adopted_reports_are_planned(engine):
    add(engine, 1)
    add(engine, 2, adopted=False)                       # undecided: no curation row
    add(engine, 3, decision="rejected")
    add(engine, 4, adopted=False, decision="undecided")
    result = plan(engine)
    assert result.by_reader["研發"] == [1]
    assert all(2 not in ids and 3 not in ids and 4 not in ids for ids in result.by_reader.values())
    assert result.excluded == []
    assert list(result.by_reader) == ["業務", "研發", "PM", "主管"]


def test_excluded_reasons(engine):
    add(engine, 1, status="new")
    add(engine, 2, relevance_level="低")
    add(engine, 3, duplicate_of=6)
    add(engine, 4, content_insufficient=True)
    add(engine, 5, summary_check="needs_review")
    add(engine, 6, scores={})                           # every reader scored 1
    add(engine, 7)
    result = plan(engine)
    assert [(e.report_id, e.reason, e.reader) for e in result.excluded] == [
        (1, "還沒有摘要", None),
        (2, "相關度不是高或中", None),
        (3, "近似重複（和 #6 重複）", None),
        (4, "內容不足", None),
        (5, "摘要需人工確認", None),
        (6, "沒有讀者給 2 分以上", None),
    ]
    assert result.excluded[0].title == "Report 1"
    assert result.by_reader["研發"] == [7]


def test_score_order_and_cap(engine):
    add(engine, 1, scores={"研發": 2}, published=date(2026, 11, 30))            # 2 points
    add(engine, 2, scores={"研發": 3}, published=date(2026, 10, 1))
    add(engine, 3, scores={"研發": 3}, published=date(2026, 11, 1))
    add(engine, 4, scores={"研發": 3}, published=date(2026, 11, 1))             # same day as 3: lower id first
    add(engine, 5, scores={"研發": 3}, published=None)                          # undated goes last of the 3s
    add(engine, 6, scores={"研發": 3}, primary="研發", published=date(2026, 1, 1))   # primary reader: first
    for n in (7, 8, 9, 10):
        add(engine, n, scores={"研發": 2}, published=date(2026, 11, 29) if n < 9 else date(2026, 9, 1))
    result = plan(engine)
    assert len(result.by_reader["研發"]) == 8
    assert result.by_reader["研發"] == [6, 3, 4, 2, 5, 1, 7, 8]
    cut = [e for e in result.excluded]
    assert [(e.report_id, e.reason, e.reader) for e in cut] == [(9, "超過每份 8 篇上限", "研發"),
                                                                 (10, "超過每份 8 篇上限", "研發")]
    assert result.scores[("研發", 6)] == 3 and result.scores[("研發", 1)] == 2


def test_report_goes_to_every_reader_it_scores_for(engine):
    add(engine, 1, scores={"研發": 3, "PM": 2, "業務": 1})
    result = plan(engine)
    assert result.by_reader == {"業務": [], "研發": [1], "PM": [1], "主管": []}
    assert result.scores == {("研發", 1): 3, ("PM", 1): 2}


def test_score_none_counts_as_two(engine):
    add(engine, 1, scores={"PM": 3}, published=date(2026, 10, 1))
    add(engine, 2, scores={"PM": None}, published=date(2026, 12, 1))           # old format: no score
    result = plan(engine)
    assert result.by_reader["PM"] == [1, 2]
    assert result.scores[("PM", 2)] == 2


def test_over_cap_report_still_goes_to_other_readers(engine):
    for n in range(1, 9):                               # 8 reports fill the R&D newsletter
        add(engine, n, scores={"研發": 3}, published=date(2026, 11, 20))
    add(engine, 9, scores={"研發": 2, "PM": 3}, published=date(2026, 11, 20))
    result = plan(engine)
    assert result.by_reader["研發"] == list(range(1, 9))
    assert result.by_reader["PM"] == [9]
    assert [(e.report_id, e.reason, e.reader) for e in result.excluded] == [(9, "超過每份 8 篇上限", "研發")]


@pytest.mark.parametrize("status,level,reason", [
    ("filtered_out", "低", "相關度不是高或中"),
    ("filtered_out", "無關", "相關度不是高或中"),
    ("new", "高", "還沒有摘要"),
    ("new", "中", "還沒有摘要"),
    ("new", None, "還沒有摘要"),
    ("summarized", "低", "相關度不是高或中"),
    ("summarized", None, "相關度不是高或中"),
])
def test_reason_order_relevance_then_status(engine, status, level, reason):
    add(engine, 1, status=status, relevance_level=level)
    assert [(e.report_id, e.reason) for e in plan(engine).excluded] == [(1, reason)]


def test_left_out_none_means_eligible():
    """_left_out_reason may return None only for reports quality.newsletter_eligible() accepts."""
    base = dict(status="summarized", relevance_level="高", summary_check="ok", duplicate_of=None,
                content_insufficient=False, readers=readers(研發=3))
    cases = [dict(), dict(relevance_level="中"), dict(status="new"), dict(status="filtered_out"),
             dict(relevance_level="低"), dict(relevance_level="無關"), dict(relevance_level=None),
             dict(duplicate_of=3), dict(content_insufficient=True), dict(content_insufficient=None),
             dict(summary_check="needs_review"), dict(summary_check=None), dict(readers=readers(研發=1)),
             dict(readers=None), dict(status="new", relevance_level=None, duplicate_of=2)]
    for n, extra in enumerate(cases, start=1):
        r = db.Report(id=n, url=f"https://example.com/{n}", **{**base, **extra})
        if _left_out_reason(r) is None:
            assert newsletter_eligible(r), extra
    assert _left_out_reason(db.Report(id=99, url="https://example.com/99", **base)) is None


def test_bad_readers_json_is_not_planned(engine):
    add(engine, 1, readers="not json")
    add(engine, 2, readers=None)
    result = plan(engine)
    assert all(not ids for ids in result.by_reader.values())
    assert [(e.report_id, e.reason) for e in result.excluded] == [(1, "沒有讀者給 2 分以上"),
                                                                  (2, "沒有讀者給 2 分以上")]


# ---------- Markdown ----------

def make_report(**fields) -> db.Report:
    values = dict(id=1, url="https://example.com/a", title="Switch market", publisher="Acme Research",
                  source_domain="example.com", published_at=date(2026, 11, 5), summary_basis="full_text",
                  internal_only=False)
    values.update(fields)
    return db.Report(**values)


def test_render_markdown_labels_and_links():
    flagged = make_report(summary_basis="snippet_only", internal_only=True, final_url="https://final.example/x")
    plain = make_report(id=2, url="https://example.com/b", title="Plain", publisher=None, published_at=None)
    text = render_markdown("研發", ISSUE, ["重點一", "重點二"],
                           [(flagged, "因為它很重要", "這是摘要。"), (plain, "第二篇的理由", "第二篇摘要。")])
    assert text.startswith("# 研發（R&D）電子報（2026-12-01）\n\n給誰：研發（R&D）\n\n## 本期重點\n\n- 重點一\n- 重點二\n\n## 推薦報告\n\n")
    assert f"標示：{SNIPPET_LABEL}、{INTERNAL_LABEL}\n" in text
    assert "標示：僅依搜尋摘要、僅限內部使用" in text
    assert "[原文連結](https://final.example/x)" in text            # final_url wins
    assert "[原文連結](https://example.com/b)" in text              # else url
    assert text.count("標示：") == 1                                 # the plain report has no label line
    assert "發布單位：Acme Research｜發布日期：2026-11-05" in text
    assert "發布單位：example.com｜發布日期：未標示" in text           # no publisher -> source_domain; no date
    assert "**為什麼要看：**因為它很重要" in text
    assert "### Switch market\n\n發布單位" in text
    assert text.endswith("[原文連結](https://example.com/b)\n")


def test_render_markdown_keeps_one_line_per_field():
    r = make_report(title="Two\nlines  [x]", url="https://example.com/a b(1)")
    text = render_markdown("業務", ISSUE, ["a\nb"], [(r, "why\n\n- not a list", "sum\n# not a heading")])
    assert "### Two lines ［x］\n" in text
    assert "- a b\n" in text
    assert "**為什麼要看：**why - not a list\n" in text
    assert "\nsum # not a heading\n" in text
    assert "[原文連結](https://example.com/a%20b%281%29)" in text


def test_markdown_injection_in_text_fields_makes_no_links():
    evil = make_report(title="[x](https://evil.example)", publisher="[p](https://evil.example/p)")
    other = make_report(id=2, url="https://example.com/b", title="Other")
    text = render_markdown("研發", ISSUE, ["[h](https://evil.example/h) 重點", "- 巢狀", "# 標題"],
                           [(evil, "[w](https://evil.example/w) **粗** <b>x</b>", "[y](javascript:alert(1))"),
                            (other, "理由", "# 標題")])
    assert text.count("](") == 2                                   # one 原文連結 per report, nothing else
    assert text.count("[原文連結](") == 2
    assert "[x]" not in text and "［x］(https://evil.example)" in text
    assert "**粗**" not in text and text.count("**") == 4          # only the program's own 為什麼要看 marks
    assert "<b>" not in text and "＜b＞x＜/b＞" in text
    lines = text.splitlines()
    own = ("# 研發（R&D）電子報", "## 本期重點", "## 推薦報告", "### ")
    assert [ln for ln in lines if ln.startswith("#") and not ln.startswith(own)] == []
    assert [ln for ln in lines if ln.startswith("- ")] == ["- ［h］(https://evil.example/h) 重點", "- － 巢狀", "- ＃ 標題"]


def test_summary_that_looks_like_heading_or_list_is_plain_text():
    r = make_report()
    text = render_markdown("業務", ISSUE, ["重點"], [(r, "理由", "# 標題"), (r, "理由", "- 項目")])
    lines = text.splitlines()
    assert "＃ 標題" in lines and "－ 項目" in lines
    assert [ln for ln in lines if ln.startswith("- ")] == ["- 重點"]
    assert [ln for ln in lines if ln.startswith("#") and not ln.startswith(("# 業務", "## ", "### "))] == []


def test_sanitizer_keeps_numbers():
    r = make_report(title="US$12.5 億的市場")
    text = render_markdown("主管", ISSUE, ["成長 45%，約 US$12.5 億"],
                           [(r, "年增 45%，規模 1,234.5 萬", "CAGR 7.2%，2030 年 US$12.5 億")])
    for piece in ("US$12.5 億", "45%", "1,234.5 萬", "7.2%", "2030"):
        assert piece in text


@pytest.mark.parametrize("url", ["ftp://example.com/a", "javascript:alert(1)", "mailto:a@b.com", "https://",
                                 "//example.com/a", "example.com/a", "", "https://exa\nmple.com/"])
def test_unsafe_report_url_gets_no_link(url):
    r = make_report(url=url, final_url=None)
    text = render_markdown("研發", ISSUE, ["重點"], [(r, "理由", "摘要")])
    assert NO_LINK_NOTE in text and NO_LINK_NOTE == "原文連結：網址不是 http/https，未附連結"
    assert text.count("](") == 0
    assert reports_without_link([(r, "", "")]) == [r.id]


def test_link_scheme_is_case_insensitive_and_final_url_falls_back():
    r = make_report(url="HTTPS://Example.com/a", final_url="javascript:alert(1)")
    assert "[原文連結](HTTPS://Example.com/a)" in render_markdown("研發", ISSUE, ["重點"], [(r, "理由", "摘要")])
    ok = make_report(url="https://example.com/a")
    assert reports_without_link([(ok, "", "")]) == []
    brackets = make_report(url="https://example.com/a[1]<b>")
    assert "[原文連結](https://example.com/a%5B1%5D%3Cb%3E)" in render_markdown(
        "研發", ISSUE, ["重點"], [(brackets, "理由", "摘要")])


def test_render_markdown_empty():
    assert render_markdown("業務", ISSUE, [], []) == (
        "# 業務電子報（2026-12-01）\n\n給誰：業務\n\n本期沒有適合這類讀者的採用報告。\n")


# ---------- reader state ----------

def save_draft(engine, reader: str, report_ids: list[int], *, markdown="# edited", ai_markdown="# ai"):
    with Session(engine) as session, session.begin():
        session.add(db.NewsletterDraft(
            reader=reader, report_ids=report_ids, ai_markdown=ai_markdown, markdown=markdown, check="ok",
            check_note=None, prompt_version="newsletter_v1", cost_usd=0.1,
            generated_at=datetime(2026, 12, 1, 3, 4, 5), generated_by="client",
            updated_at=datetime(2026, 12, 1, 3, 4, 5, 123000), updated_by="client"))


def state(engine, reader="研發"):
    with Session(engine) as session:
        return reader_state(session, reader, plan_newsletters(session, SETTINGS))


def test_reader_state_without_draft(engine):
    add(engine, 1, scores={"研發": 3})
    s = state(engine)
    assert s == {"key": "rd", "reader": "研發", "title": "研發（R&D）",
                 "planned": [{"id": 1, "title": "Report 1", "score": 3}], "draft": None}


@pytest.mark.parametrize("title", [None, ""])
def test_planned_title_falls_back_to_url(engine, title):
    add(engine, 1, scores={"研發": 3}, title=title)
    assert state(engine)["planned"][0]["title"] == "https://example.com/r1"
    add(engine, 2, status="new", title=title)
    assert [e.title for e in plan(engine).excluded] == ["https://example.com/r2"]


def test_reader_state_draft_edited_and_stale(engine):
    add(engine, 1, scores={"研發": 3})
    add(engine, 2, scores={"研發": 2})
    save_draft(engine, "研發", [1, 2])
    d = state(engine)["draft"]
    assert d == {"markdown": "# edited", "edited": True, "check": "ok", "check_note": None,
                 "generated_at": "2026-12-01T03:04:05Z", "updated_at": "2026-12-01T03:04:05.123Z",
                 "stale": False}
    with Session(engine) as session, session.begin():
        row = session.get(db.NewsletterDraft, "研發")
        row.markdown = row.ai_markdown
    assert state(engine)["draft"]["edited"] is False


def test_stale_when_adopted_set_or_order_changes(engine):
    add(engine, 1, scores={"研發": 3})
    save_draft(engine, "研發", [1])
    assert state(engine)["draft"]["stale"] is False
    add(engine, 2, scores={"研發": 3})                     # a newly adopted report
    assert state(engine)["draft"]["stale"] is True
    save_draft_row_ids(engine, [2, 1])                      # same ids, different order = stale too
    assert state(engine)["draft"]["stale"] is True
    save_draft_row_ids(engine, [1, 2])
    assert state(engine)["draft"]["stale"] is False
    with Session(engine) as session, session.begin():       # the client un-adopts #2
        session.get(db.ReportCuration, 2).decision = "rejected"
    assert state(engine)["draft"]["stale"] is True


def save_draft_row_ids(engine, ids):
    with Session(engine) as session, session.begin():
        session.get(db.NewsletterDraft, "研發").report_ids = ids


# ---------- config ----------

def test_config_file_loads():
    s = load_newsletter_settings()
    assert set(s.prompts) == {"業務", "研發", "PM", "主管"}
    assert s.prompts["研發"] == "newsletter_rd_v1"
    assert s.max_reports_per_reader == 8
    assert (s.highlights_min, s.highlights_max) == (3, 5)
    assert s.max_cost_usd_per_day == 2.0 and s.effort == "medium" and s.max_output_tokens == 16000
    assert (s.why_max_chars, s.summary_max_chars) == (80, 150)
    assert s.input_prompt == "newsletter_v1_input" and s.retry_prompt == "newsletter_v1_retry"


def good_config() -> str:
    return (newsletter.NEWSLETTER_SETTINGS_PATH.read_text(encoding="utf-8"))


def test_bad_config_names_key(tmp_path):
    path = tmp_path / "newsletter.toml"
    path.write_text(good_config().replace("max_reports_per_reader = 8", "max_reports_per_reader = 0"),
                    encoding="utf-8")
    with pytest.raises(SettingsError) as err:
        load_newsletter_settings(path)
    assert "newsletter.toml" in str(err.value) and "max_reports_per_reader" in str(err.value)


@pytest.mark.parametrize("old,new,key", [
    ("effort = \"medium\"", "effort = \"max\"", "effort"),
    ("highlights_min = 3", "highlights_min = 9", "highlights_min"),
    ("max_cost_usd_per_day = 2.0", "max_cost_usd_per_day = 0", "max_cost_usd_per_day"),
    ("why_max_chars = 80", "why_max_chars = 0", "why_max_chars"),
    ("\"PM\" = \"newsletter_pm_v1\"", "", "PM"),
    ("\"PM\" = \"newsletter_pm_v1\"", "\"PM\" = \"../x\"", "PM"),
    ("input_prompt = \"newsletter_v1_input\"", "input_prompt = \"a b\"", "input_prompt"),
])
def test_bad_config_values(tmp_path, old, new, key):
    path = tmp_path / "newsletter.toml"
    text = good_config()
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(SettingsError) as err:
        load_newsletter_settings(path)
    assert key in str(err.value)


def test_missing_config_file(tmp_path):
    with pytest.raises(SettingsError, match="找不到設定檔"):
        load_newsletter_settings(tmp_path / "nope.toml")


# ---------- table and migrate ----------

def test_migrate_adds_newsletter_table(tmp_path):
    path = tmp_path / "old.db"
    make_old_db(path)
    # a database as it was after s21: curation tables exist, newsletter_drafts does not
    engine = create_engine(sqlite_url(path))
    db.Base.metadata.create_all(engine, tables=[db.ReportCuration.__table__, db.CurationHistory.__table__])
    engine.dispose()
    assert "newsletter_drafts" not in table_names(path)
    with pytest.raises(ApiConfigError, match="newsletter_drafts"):
        open_report_db(ApiSettings(db_path=path))
    lines: list[str] = []
    assert migrate_command({"MIR_DB_PATH": str(path)}, out=lines.append) == 0, lines
    assert "newsletter_drafts" in table_names(path)
    open_report_db(ApiSettings(db_path=path))                # the API accepts it now


def test_required_tables_include_newsletter():
    assert db.NewsletterDraft.__table__ in database.REQUIRED_TABLES


def test_draft_table_columns():
    cols = {c.name for c in db.NewsletterDraft.__table__.columns}
    assert cols == {"reader", "report_ids", "ai_markdown", "markdown", "check", "check_note", "prompt_version",
                    "cost_usd", "generated_at", "generated_by", "updated_at", "updated_by"}
    assert [c.name for c in db.NewsletterDraft.__table__.primary_key.columns] == ["reader"]


def test_constants():
    assert newsletter.READER_KEYS == {"sales": "業務", "rd": "研發", "pm": "PM", "ceo": "主管"}
    assert newsletter.READER_TITLES == {"業務": "業務", "研發": "研發（R&D）", "PM": "產品經理（PM）", "主管": "高階主管"}
