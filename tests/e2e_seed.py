"""Test database for the front-end end-to-end tests (web/e2e). Not a test module, not an API.

  python tests/e2e_seed.py create                 new temp folder with a seeded report DB, an empty
                                                  login DB, a small keywords.json and a random test account;
                                                  prints one JSON line
  python tests/e2e_seed.py add-activity --db P    write one activity row (--error TEXT makes it an error row)
  python tests/e2e_seed.py cleanup --dir D        delete a folder made by `create`
  python tests/e2e_seed.py fixtures --dir D --nonce N
                                                  s20: write four small upload files (pdf, pptx, docx, xlsx; each
                                                  with >= 200 characters of unique text) into D/fixtures; prints JSON
  python tests/e2e_seed.py max-activity-id --db P print the highest activity_log id (s20 clean-up marker)
  python tests/e2e_seed.py reset-newsletter-use --db P
                                                  「已用於電子報」: put the seeded newsletter_use row of report 2 back (used in
                                                  an earlier week, not added back); web/e2e/newsletter-used.spec.ts calls it
  python tests/e2e_seed.py purge-uploads --db P --after-activity N
                                                  s20: remove the uploaded reports (source_type = 'upload') and every
                                                  row that points at them, and activity rows newer than N
  python tests/e2e_seed.py add-full-report-rows --db P
                                                  full report part A: add five reports (ids 101-105: two Full Report, one
                                                  News, one Short Article, one without a type)
  python tests/e2e_seed.py remove-full-report-rows --db P --after-activity N
                                                  take those five reports and what was saved about them away again
  python tests/e2e_seed.py add-full-report-b-rows --db P [--pdf-dir D]
                                                  full report part B: add two Full Reports (111 with a saved PDF, written
                                                  to D/<sha256>.pdf; 112 whose download failed); prints JSON. D is the
                                                  `pdf_dir` of `create` (default: the environment's MIR_PDF_DIR)
  python tests/e2e_seed.py remove-full-report-b-rows --db P --after-activity N [--pdf-dir D]
                                                  take those two reports, what was saved about them and the PDF away again
  python tests/e2e_seed.py add-full-report-c-rows --db P
                                                  full report part C: add three Full Reports that ask for personal data
                                                  and have no PDF yet (121 and 123 with recognized form fields, 122
                                                  without); prints JSON
  python tests/e2e_seed.py remove-full-report-c-rows --db P --after-activity N [--pdf-dir D]
                                                  take those three reports and what was saved about them away again,
                                                  and the PDFs that were uploaded to them (D/<sha256>.pdf)

Never touches the real mir.db, anything under data/, or data/backups/: only files inside a
fresh mir-e2e-* folder in the system temp folder are accepted.
The random password is printed only to stdout for the test runner; it is never written to a file.
No Claude or Tavily call.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sqlalchemy.orm import Session  # noqa: E402

from mir import db  # noqa: E402
from mir.api.passwords import hash_password, new_pepper  # noqa: E402
from mir.keywords import CATEGORY_TO_SCOPE, KeywordConfig, QueryRule, Topic, write_keyword_json  # noqa: E402

PREFIX = "mir-e2e-"
TEST_USER = "e2e-client"
STALE_SECONDS = 3600              # leftover test folders (files still locked at teardown) removed after 1 hour
BASE_TIME = datetime(2026, 11, 20, 2, 0)          # UTC, naive like the pipeline writes it


def _temp_base() -> Path:
    return Path(tempfile.gettempdir()).resolve()


def _refuse_if_protected(path: Path) -> None:
    """Only <temp>/mir-e2e-*/<file> is accepted. Anything else (mir.db, data/, backups, the project) is refused."""
    path = path.resolve()
    folder = path.parent
    if folder.parent != _temp_base() or not folder.name.startswith(PREFIX):
        raise SystemExit(f"拒絕執行：{path} 不在暫存的 {PREFIX}* 資料夾裡")
    if path.is_relative_to(ROOT.resolve()) or path == (ROOT / "mir.db").resolve():
        raise SystemExit(f"拒絕執行：{path} 在專案資料夾裡")


def _remove_stale(base: Path) -> None:
    """Folders from earlier runs that could not be deleted (Windows keeps SQLite files locked for a while)."""
    now = time.time()
    for old in base.glob(PREFIX + "*"):
        try:
            if old.is_dir() and now - old.stat().st_mtime > STALE_SECONDS:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass


NUMBER_TEXT = ("根據 2026 年調查，全球工業乙太網路交換器市場規模達 12.5 億美元。"
               "分析師預估未來五年年成長 8.2%。其他段落與數字無關。")

# For web/e2e/evidence.spec.ts (checked by tests/test_e2e_seed.py). About 100 characters, so 30% of
# it holds the first sentence but not both.
CAP_FIRST = "甲公司年營收達 1,250 億元。"
CAP_SECOND = "乙公司年出貨 3,400 台交換器。"
CAP_TEXT = CAP_FIRST + CAP_SECOND + "其他段落與數字無關。" * 6

# For web/e2e/ui-curate.spec.ts (docs/features/ui_curate.feature; checked by tests/test_e2e_seed.py).
# - 本週新增 = 2: reports 10 and 11 are "found" in the current Taiwan week (created_at is set when the seed is made).
# - Report 15 is 低 and has a 120-character title with no spaces (UC-12, a 375 px wide screen). Reports 16-35 are 低 too,
#   so that 相關度 低 has two pages (24 reports, UC-11). All of them are 低: the counts of 高 and 中 reports do not change.
TAIPEI = timezone(timedelta(hours=8))          # Taiwan has no daylight saving time
LONG_TITLE = ("SupercalifragilisticIndustrialEthernetSwitchMarketOutlook" * 3)[:120]
PAGING_IDS = range(16, 36)


def found_this_week(minutes: int) -> datetime:
    """A "found" time inside the current Taiwan week. It is the Monday of that week at 00:00 plus a few minutes, written
    as the naive UTC time the database holds. That is inside the week when counted in Taipei time (Monday 08:00) and
    also passes the list API's filter (created_at >= the Monday date at 00:00), so the seed is right whichever way
    the page and the API draw the line. It can be a few hours in the future early on a Monday, which nothing checks."""
    today = datetime.now(TAIPEI).date()
    monday = today - timedelta(days=today.weekday())
    return datetime(monday.year, monday.month, monday.day) + timedelta(minutes=minutes)


def _reports() -> list[dict]:
    """Reports covering every filter and every warning the dashboard shows."""
    readers = json.dumps([
        {"reader": "PM", "score": 3, "reason": "市場規模可用於產品規劃"},
        {"reader": "主管", "score": 2, "reason": "了解市場成長"},
        {"reader": "研發", "score": 1, "reason": "與研發關聯低"},
        {"reader": "業務", "score": 1, "reason": "沒有客戶案例"},
    ], ensure_ascii=False)
    # report 1 is also listed for 研發 (score 2): the seeded 研發 newsletter (web/e2e/newsletter.spec.ts) is for it
    readers_rd = json.dumps([
        {"reader": "PM", "score": 3, "reason": "市場規模可用於產品規劃"},
        {"reader": "主管", "score": 2, "reason": "了解市場成長"},
        {"reader": "研發", "score": 2, "reason": "了解交換器市場的技術走向"},
        {"reader": "業務", "score": 1, "reason": "沒有客戶案例"},
    ], ensure_ascii=False)
    full = dict(extract_status="ok", filter_basis="full_text", summary_basis="full_text", summary_check="ok",
                library="Public source", readers=readers,
                key_points=json.dumps(["重點一", "重點二"], ensure_ascii=False))
    rows = [
        dict(title="E2E 01 工業交換器市場規模報告", keyword_id="MT-08", topic_ids="MT-08", relevance_level="高",
             category="Competitors", primary_reader="PM", source_domain="example-research.com",
             published_at=date(2026, 10, 1),
             summary="全球工業乙太網路交換器市場規模達 12.5 億美元，預估年成長 8.2%。",
             cited_numbers=json.dumps([{"number": "12.5 億美元",
                                        "quote": "全球工業乙太網路交換器市場規模達 12.5 億美元"}], ensure_ascii=False),
             key_numbers=json.dumps([{"type": "市場規模", "value": "12.5 億美元",
                                      "quote": "市場規模達 12.5 億美元"}], ensure_ascii=False),
             extracted_text=NUMBER_TEXT,
             # a saved English version: the e2e tests only show it and never ask for a new one (that
             # would call Claude if the developer's .env holds a key)
             summary_en="Example Research puts the global industrial Ethernet switch market at a size of "
                        "1.25 billion US dollars.",
             key_points_en=json.dumps(["Point one.", "Point two.", "Point three."]),
             readers_en=json.dumps([{"reader": r, "reason": f"English reason for {r}."}
                                    for r in ("PM", "主管", "研發", "業務")], ensure_ascii=False),
             summary_en_check="ok", summary_en_prompt_version="summarize_en_v1",
             summary_en_at=datetime(2026, 11, 30, 12, 0), **{**full, "readers": readers_rd}),
        dict(title="E2E 02 只有搜尋摘要的市場報告", keyword_id="MT-01", topic_ids="MT-01", relevance_level="高",
             category="Market Trend", primary_reader="主管", source_domain="paid-research.com",
             published_at=date(2026, 9, 15), extract_status="paywall", filter_basis="snippet_only",
             summary_basis="snippet_only", summary="【僅依搜尋摘要】工業電腦市場持續成長。",
             snippet="工業電腦市場持續成長。", summary_check="ok", readers=readers),
        dict(title="E2E 03 需要人工確認的技術文章", keyword_id="TE-01", topic_ids="TE-01", relevance_level="中",
             category="Technology", primary_reader="研發", source_domain="tech-news.example.org",
             published_at=date(2026, 8, 20), summary="TSN 標準採用增加，部分廠商導入 3 項新功能。",
             summary_check="needs_review", summary_check_note="數字 3 在原文找不到",
             extracted_text="TSN 標準採用增加。",
             **{k: v for k, v in full.items() if k != "summary_check"}),
        dict(title="E2E 04 展會回顧", keyword_id="EV-01", topic_ids="EV-01", relevance_level="中",
             category="Exhibition", primary_reader="PM", source_domain="expo.example.com",
             published_at=date(2026, 7, 5), summary="展會重點整理。", **full),
        dict(title="E2E 05 相關度低的新聞", keyword_id="MT-02", topic_ids="MT-02", relevance_level="低",
             category="Market Trend", source_domain="news.example.com", published_at=date(2026, 6, 1)),
        dict(title="E2E 06 無關的頁面", keyword_id="MT-02", topic_ids="MT-02", relevance_level="無關",
             source_domain="news.example.com", published_at=date(2026, 6, 2)),
        dict(title="E2E 07 近似重複的轉載", keyword_id="MT-08", topic_ids="MT-08", relevance_level="高",
             category="Competitors", primary_reader="PM", source_domain="repost.example.com",
             published_at=date(2026, 10, 2), summary="全球工業乙太網路交換器市場規模達 12.5 億美元。",
             duplicate_of=1, duplicate_reason="與 #1 內容相同（轉載）", **full),
        dict(title="E2E 08 內容不足的報告", keyword_id="CP-02", topic_ids="CP-02", relevance_level="中",
             category="Competitors", primary_reader="主管", source_domain="short.example.com",
             published_at=date(2026, 9, 1), summary="【僅依搜尋摘要】簡短消息。", summary_basis="snippet_only",
             filter_basis="snippet_only", content_insufficient=True),
        dict(title="E2E 09 已排除的社群貼文", keyword_id="MT-01", topic_ids="MT-01", relevance_level="高",
             source_domain="social.example.com", published_at=date(2026, 9, 2),
             status="excluded", status_reason="社群網站排除"),
        dict(title="E2E 10 競爭者動態", keyword_id="CP-02", topic_ids="CP-02", relevance_level="中",
             category="Competitors", primary_reader="主管", source_domain="example-research.com",
             published_at=date(2026, 8, 1), summary="競爭者推出新產品。", created_at=found_this_week(1), **full),
        dict(title="E2E 11 待摘要的高相關報告", keyword_id="TE-02", topic_ids="TE-02", relevance_level="高",
             source_domain="tech-news.example.org", published_at=date(2026, 11, 1),
             summary_pending=True, extract_status="ok", extracted_text="尚未摘要的全文。",
             created_at=found_this_week(2)),
        dict(title="E2E 12 還沒篩選的報告", keyword_id="TE-02", topic_ids="TE-02", relevance_level=None,
             source_domain="unfiltered.example.net", published_at=None),
        # 13 and 14 are 低, so the list counts of 高 and 中 reports stay the same
        dict(title="E2E 13 對照超過上限的短文", keyword_id="MT-08", topic_ids="MT-08", relevance_level="低",
             category="Market Trend", source_domain="short-article.example.com",
             published_at=date(2026, 5, 3), summary="甲公司營收 1,250 億元，乙公司出貨 3,400 台。",
             cited_numbers=json.dumps([{"number": "1,250 億元", "quote": CAP_FIRST},
                                       {"number": "3,400 台", "quote": CAP_SECOND}], ensure_ascii=False),
             extracted_text=CAP_TEXT, **full),
        dict(title="E2E 14 原文沒有的數字", keyword_id="MT-08", topic_ids="MT-08", relevance_level="低",
             category="Market Trend", source_domain="short-article.example.com",
             published_at=date(2026, 5, 4), summary="丙公司毛利為 7,777 億元。",
             extracted_text=CAP_TEXT, **full),
        # 15 is for web/e2e/ui-curate.spec.ts (UC-12): a title that is one long word. Also 低.
        dict(title=LONG_TITLE, keyword_id="MT-02", topic_ids="MT-02", relevance_level="低",
             category="Market Trend", primary_reader="PM", source_domain="long-title.example.com",
             published_at=date(2026, 5, 5), summary="標題很長的報告，用來檢查窄螢幕的版面。", **full),
    ]
    # 16-35: 低 reports that only make 相關度 低 longer than one page (UC-11); they are older than every other report
    rows += [dict(title=f"E2E {n} 分頁用的相關度低報告", keyword_id="MT-02", topic_ids="MT-02", relevance_level="低",
                  category="Market Trend", source_domain="paging.example.com", published_at=date(2026, 4, 1),
                  created_at=BASE_TIME - timedelta(hours=n))
             for n in PAGING_IDS]
    out = []
    for i, row in enumerate(rows, 1):
        row = dict(row)
        row.setdefault("status", "summarized" if row.get("summary") else "new")
        created = row.pop("created_at", BASE_TIME + timedelta(hours=i))
        row.update(id=i, url=f"https://{row['source_domain']}/e2e/{i}",
                   created_at=created, updated_at=BASE_TIME + timedelta(hours=i))
        if row.get("summary"):
            row.setdefault("summarized_at", BASE_TIME + timedelta(hours=i, minutes=5))
        out.append(row)
    return out


# For web/e2e/newsletter.spec.ts (checked by tests/test_e2e_seed.py). Reports 1 and 7 are adopted: 1 is in the 研發
# newsletter, 7 (a near-duplicate of 1) shows in the 未放入 list. Reports 4, 10 and 14 are left undecided because
# curate.spec.ts and curation-detail.spec.ts adopt them and put them back afterwards.
ADOPTED_IDS = (1, 7)
NEWSLETTER_RD_IDS = [1]
NEWSLETTER_RD_MARKDOWN = """# 研發（R&D）電子報（2026-11-30）

給誰：研發（R&D）

## 本期重點

- 工業乙太網路交換器市場持續成長。

## 推薦報告

### E2E 01 工業交換器市場規模報告

發布單位：example-research.com｜發布日期：2026-10-01

**為什麼要看：**了解交換器市場的技術走向。

全球工業乙太網路交換器市場規模達 12.5 億美元。

<b>x</b>

[原文連結](https://example-research.com/e2e/1)
"""


def _seed_newsletter(session: Session) -> None:
    """Adopt reports 1 and 7 and save one 研發 newsletter written for report 1 (same ids as the plan gives, so it is not stale)."""
    at = BASE_TIME + timedelta(days=9)
    for rid in ADOPTED_IDS:
        session.add(db.ReportCuration(report_id=rid, decision="adopted", decided_by=TEST_USER, decided_at=at,
                                      updated_at=at))
    session.add(db.NewsletterDraft(
        reader="研發", report_ids=list(NEWSLETTER_RD_IDS), ai_markdown=NEWSLETTER_RD_MARKDOWN,
        markdown=NEWSLETTER_RD_MARKDOWN, check="ok", check_note=None, prompt_version="newsletter_rd_v1",
        cost_usd=0.0, generated_at=at, generated_by=TEST_USER, updated_at=at.replace(microsecond=123000),
        updated_by=TEST_USER))
    session.commit()


# For web/e2e/newsletter-used.spec.ts (docs/features/newsletter_used.feature NU-06, NU-11, NU-16, NU-18).
# Report 2 (E2E 02, snippet-only, 高, PM 3 and 主管 2: it can go into two newsletters) is left undecided in the seed. The
# seed says it was used in a newsletter written on the Wednesday of last week (Taiwan time) and not added back, so it is
# "used in an earlier week" whenever the tests run. The spec adopts it through the API, looks at the newsletter page and
# curate page, adds it back, and puts everything back (reset-newsletter-use). Nothing else in the seed changes: report 2 is
# not adopted, so no newsletter or count looks at it, and the curate list only shows one more label on its card.
USED_REPORT_ID = 2


def _used_values(now: datetime | None = None) -> dict:
    """used_on = Wednesday of last week in Taiwan; week_start = that Monday; used_at = 10:00 Taiwan that day (UTC, naive)."""
    today = (now or datetime.now(TAIPEI)).astimezone(TAIPEI).date()
    last_monday = today - timedelta(days=today.weekday() + 7)
    used_on = last_monday + timedelta(days=2)
    used_at = datetime(used_on.year, used_on.month, used_on.day, 10, 0, tzinfo=TAIPEI).astimezone(timezone.utc)
    return {"report_id": USED_REPORT_ID, "used_on": used_on.isoformat(), "week_start": last_monday.isoformat(),
            "used_at": used_at.replace(tzinfo=None).isoformat(sep=" ")}


def _write_used_row(con: sqlite3.Connection) -> None:
    """Insert or restore report 2's row. A database without the table (the code before this feature) is left alone."""
    if con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'newsletter_use'").fetchone() is None:
        return
    con.execute("DELETE FROM newsletter_use WHERE report_id = ?", (USED_REPORT_ID,))
    con.execute("INSERT INTO newsletter_use (report_id, used_on, week_start, used_at, returned_at, returned_by) "
                "VALUES (:report_id, :used_on, :week_start, :used_at, NULL, NULL)", _used_values())


def reset_newsletter_use(path: str) -> None:
    target = Path(path)
    _refuse_if_protected(target)
    con = sqlite3.connect(target, timeout=30)
    try:
        _write_used_row(con)
        con.commit()
    finally:
        con.close()


# For web/e2e/settings.spec.ts: the keyword file of the server (data/keywords.json) with three made-up topics. Two P1
# are on by default, the P2 is off. Written with the same function the deploy bundle uses (no workbook, no note).
KEYWORD_TOPICS = (("E2E-01", "P1", "測試主題一"), ("E2E-02", "P1", "測試主題二"), ("E2E-03", "P2", "測試主題三"))


def _write_keywords(path: Path) -> None:
    _refuse_if_protected(path)
    topics = [Topic(id=topic_id, category="Market Trend", subcategory="", topic_en=f"E2E topic {topic_id}",
                    topic_zh=name, keywords_en=("industrial ethernet",), keywords_zh=(), priority=priority,
                    product_lines=(), readers=(), note="")
              for topic_id, priority, name in KEYWORD_TOPICS]
    rules = [QueryRule(scope=scope, rule="(report|forecast)") for scope in CATEGORY_TO_SCOPE.values()]
    write_keyword_json(KeywordConfig(topics=topics, product_lines=[], exclusions=[], query_rules=rules), path)


def create() -> dict:
    base = _temp_base()
    _remove_stale(base)
    folder = Path(tempfile.mkdtemp(prefix=PREFIX, dir=base))
    report_db, auth_db = folder / "mir-e2e.db", folder / "auth-e2e.db"
    _refuse_if_protected(report_db)
    _refuse_if_protected(auth_db)
    keywords = folder / "keywords-e2e.json"
    _write_keywords(keywords)
    # full report part B: the backend of the e2e run keeps its PDFs here (MIR_PDF_DIR), never in data/pdfs
    pdf_dir = folder / PDF_FOLDER
    _refuse_if_protected(pdf_dir)
    pdf_dir.mkdir()
    engine = db.init_db(db.get_engine(f"sqlite:///{report_db.as_posix()}"))
    with Session(engine) as session:
        for row in _reports():
            session.add(db.Report(**row))
        session.commit()
        _seed_newsletter(session)
    reset_newsletter_use(str(report_db))
    run_id = db.new_run_id()
    db.log_activity("search_query", run_id=run_id, keyword_id="MT-08", source="tavily", result_count=5,
                    kept_count=3, reason="E2E 測試資料", engine=engine)
    db.log_activity("summarize", run_id=run_id, keyword_id="MT-08", source="example-research.com",
                    input_tokens=1200, output_tokens=300, cost_usd=0.021, reason="E2E 測試資料", engine=engine)
    db.log_activity("extract", run_id=run_id, source="paid-research.com",
                    error="E2E 測試資料：HTTP 404", engine=engine)
    engine.dispose()
    password = secrets.token_urlsafe(18)
    return {"dir": str(folder), "db": str(report_db), "auth_db": str(auth_db), "keywords": str(keywords),
            "pdf_dir": str(pdf_dir), "username": TEST_USER,
            "password": password, "password_hash": hash_password(password, n=2 ** 14), "pepper": new_pepper()}


def add_activity(path: str, error: str | None, reason: str | None) -> int:
    target = Path(path)
    _refuse_if_protected(target)
    if not target.is_file():
        raise SystemExit(f"找不到測試資料庫：{target}")
    engine = db.get_engine(f"sqlite:///{target.resolve().as_posix()}")
    row_id = db.log_activity("extract", source="e2e.example.com", reason=reason, error=error, engine=engine)
    engine.dispose()
    return row_id


# ---------------------------------------------------------------------------------------------------------------
# s20 upload fixtures and clean-up (web/e2e/upload.spec.ts)
# ---------------------------------------------------------------------------------------------------------------

UPLOAD_KINDS = ("pdf", "pptx", "docx", "xlsx")


# A different report per format: with the same text, the later uploads are (rightly) near duplicates of the first
# and the 挑選與歸類 list hides them (user 2026-12-05).
FIXTURE_TEXT = {
    "pdf": ["Industrial Ethernet switch shipments grew steadily across all regions during the survey period.",
            "The analyst expects managed switch demand to keep rising as factories connect more machines to plant networks.",
            "Respondents named reliability, cyber security and easy configuration as the three main buying reasons."],
    "pptx": ["Rugged edge computers are moving from pilot projects into regular production lines in many plants.",
             "Buyers compare fanless designs, wide temperature ranges and long product life before they choose a vendor.",
             "Integrators say remote management tools now decide more deals than raw processor speed does."],
    "docx": ["Utilities are replacing serial links in substations with time-sensitive networking over fibre.",
             "Engineering teams report that certification against grid standards is the slowest part of each rollout.",
             "Most operators plan to keep legacy protocol gateways in service for at least another hardware generation."],
    "xlsx": ["Railway operators listed onboard wireless backhaul as their largest connectivity budget item this year.",
             "Passenger information screens and video surveillance drive most of the new bandwidth on trains.",
             "Procurement officers ask for shock and vibration test reports together with every quotation they receive."],
}


def fixture_lines(kind: str, nonce: str) -> list[str]:
    """Plain ASCII sentences, about 450 characters, unique per kind and nonce (a repeated file is refused as a duplicate)
    and different in content per kind (not near duplicates of each other)."""
    return [
        f"E2E upload fixture {kind} {nonce}.",
        *FIXTURE_TEXT[kind],
        "This paragraph exists only so that the extracted text is clearly longer than two hundred characters.",
    ]


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(lines: list[str]) -> bytes:
    """A one-page PDF written by hand (Helvetica, one line of text per sentence) that pypdf can read."""
    content = "BT /F1 11 Tf 40 760 Td 16 TL " + " ".join(f"({_pdf_escape(line)}) Tj T*" for line in lines) + " ET"
    stream = content.encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 5 0 R /Resources << /Font << /F1 4 0 R >> >> >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def make_upload_fixtures(folder: str, nonce: str) -> dict[str, str]:
    """Write the four fixture files into <folder>/fixtures (folder must be a mir-e2e-* temp folder); return their paths."""
    base = Path(folder).resolve()
    _refuse_if_protected(base / "fixtures")
    if not nonce.replace("-", "").replace("_", "").isalnum():
        raise SystemExit("nonce 只能是英數字、- 和 _")
    target = base / "fixtures"
    target.mkdir(exist_ok=True)
    paths = {kind: target / f"e2e-{nonce}.{kind}" for kind in UPLOAD_KINDS}

    paths["pdf"].write_bytes(make_pdf(fixture_lines("pdf", nonce)))

    from pptx import Presentation
    from pptx.util import Inches
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    frame = slide.shapes.add_textbox(Inches(0.5), Inches(0.5), Inches(8), Inches(5)).text_frame
    frame.word_wrap = True
    for index, line in enumerate(fixture_lines("pptx", nonce)):
        (frame.paragraphs[0] if index == 0 else frame.add_paragraph()).text = line
    deck.save(paths["pptx"])

    from docx import Document
    document = Document()
    for line in fixture_lines("docx", nonce):
        document.add_paragraph(line)
    document.save(paths["docx"])

    from openpyxl import Workbook
    book = Workbook()
    sheet = book.active
    for line in fixture_lines("xlsx", nonce):
        sheet.append([line])
    book.save(paths["xlsx"])
    return {kind: str(path) for kind, path in paths.items()}


def max_activity_id(path: str) -> int:
    target = Path(path)
    _refuse_if_protected(target)
    con = sqlite3.connect(target, timeout=30)
    try:
        return int(con.execute("SELECT COALESCE(MAX(id), 0) FROM activity_log").fetchone()[0])
    finally:
        con.close()


def purge_uploads(path: str, after_activity: int) -> int:
    """Take away what upload.spec.ts added, so the other specs (and the second browser) see the seeded data again.
    On a database without the s20 columns there is nothing to take away. Returns the number of reports removed."""
    target = Path(path)
    _refuse_if_protected(target)
    con = sqlite3.connect(target, timeout=30)
    try:
        columns = [row[1] for row in con.execute("PRAGMA table_info(reports)")]
        ids = []
        if "source_type" in columns:
            ids = [row[0] for row in con.execute("SELECT id FROM reports WHERE source_type = 'upload'")]
        marks = ",".join("?" * len(ids))
        for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            if table == "reports" or not ids:
                continue
            if "report_id" in [row[1] for row in con.execute(f'PRAGMA table_info("{table}")')]:
                con.execute(f'DELETE FROM "{table}" WHERE report_id IN ({marks})', ids)
        if ids:
            con.execute(f"DELETE FROM reports WHERE id IN ({marks})", ids)
        con.execute("DELETE FROM activity_log WHERE id > ?", (after_activity,))
        con.commit()
        return len(ids)
    finally:
        con.close()


# ---------------------------------------------------------------------------------------------------------------
# Full report part A fixtures (web/e2e/full-report-a.spec.ts, docs/features/full_report.feature FR-07, FR-08, FR-11)
# ---------------------------------------------------------------------------------------------------------------
# The seed above has no content types. The spec adds five reports (ids from 101, all 高 so the default view shows them)
# before its tests and takes them away again after, so the counts and the order the other specs check never see them.
# Full Report: 101 (found 12/01) and 102 (12/03). News: 103 (12/05). Short Article: 104 (12/04). 105 has no type.
FULL_REPORT_ROWS = (
    (101, "E2E FR 101 完整報告甲", "full_report", datetime(2026, 12, 1, 9, 0)),
    (102, "E2E FR 102 完整報告乙", "full_report", datetime(2026, 12, 3, 9, 0)),
    (103, "E2E FR 103 新聞稿", "news", datetime(2026, 12, 5, 9, 0)),
    (104, "E2E FR 104 短篇文章", "short_article", datetime(2026, 12, 4, 9, 0)),
    (105, "E2E FR 105 還沒判斷類型", None, datetime(2026, 12, 2, 9, 0)),
)


def add_full_report_rows(path: str) -> int:
    target = Path(path)
    _refuse_if_protected(target)
    if not target.is_file():
        raise SystemExit(f"找不到測試資料庫：{target}")
    engine = db.get_engine(f"sqlite:///{target.resolve().as_posix()}")
    with Session(engine) as session, session.begin():
        for rid, title, kind, found in FULL_REPORT_ROWS:
            session.add(db.Report(
                id=rid, url=f"https://fr-example.com/e2e/{rid}", title=title, source_domain="fr-example.com",
                keyword_id="MT-08", topic_ids="MT-08", relevance_level="高", category="Competitors",
                primary_reader="PM", library="Public source", status="summarized", summary=f"{title} 的摘要。",
                summary_basis="full_text", summary_check="ok", extract_status="ok", filter_basis="full_text",
                published_at=date(2026, 11, 20), created_at=found, updated_at=found, content_type=kind))
    engine.dispose()
    return len(FULL_REPORT_ROWS)


def remove_full_report_rows(path: str, after_activity: int) -> int:
    """Take away the reports of add_full_report_rows, every row that points at them, and the activity rows newer
    than `after_activity`. Returns the number of reports removed."""
    return _remove_reports(path, [rid for rid, *_ in FULL_REPORT_ROWS], after_activity)


def _remove_reports(path: str, ids: list[int], after_activity: int) -> int:
    target = Path(path)
    _refuse_if_protected(target)
    con = sqlite3.connect(target, timeout=30)
    try:
        marks = ",".join("?" * len(ids))
        for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            if table != "reports" and "report_id" in [row[1] for row in con.execute(f'PRAGMA table_info("{table}")')]:
                con.execute(f'DELETE FROM "{table}" WHERE report_id IN ({marks})', ids)
        removed = con.execute(f"DELETE FROM reports WHERE id IN ({marks})", ids).rowcount
        con.execute("DELETE FROM activity_log WHERE id > ?", (after_activity,))
        con.commit()
        return removed
    finally:
        con.close()


# ---------------------------------------------------------------------------------------------------------------
# Full report part B fixtures (web/e2e/full-report-b.spec.ts, docs/features/full_report.feature FP-17, FP-18, FP-19,
# FP-23, FP-24)
# ---------------------------------------------------------------------------------------------------------------
# Two Full Reports, both 高 so the default view shows them. Like part A, the spec adds them before its tests and takes
# them away again after, so the counts and the order the other specs check never see them.
#   111: the PDF was downloaded and saved (three pages) and the summary was written from its whole text.
#   112: the download failed (HTTP 404); the summary was written from the web page.
PDF_FOLDER = "pdfs"
FP_PDF_ID, FP_FAILED_ID = 111, 112
FP_PDF_TITLE = "E2E FP 111 已存 PDF 的完整報告"
FP_FAILED_TITLE = "E2E FP 112 下載失敗的完整報告"
FP_PDF_URL = "https://fp-example.com/files/e2e-report-111.pdf"
FP_FAILED_PDF_URL = "https://fp-example.com/files/e2e-report-112.pdf"
FP_FAILED_ERROR = f"HTTP 404：{FP_FAILED_PDF_URL}"
FP_PDF_PAGES = [
    ["E2E full report 111, page one.",
     "Industrial Ethernet switch shipments grew 7.5% during the survey period.",
     "Managed switches made up most of the new orders from factory automation projects."],
    ["E2E full report 111, page two.",
     "Buyers named reliability, cyber security and easy configuration as their main reasons to buy.",
     "Integrators expect more plants to connect older machines to the plant network next year."],
    ["E2E full report 111, page three.",
     "This page exists so that the saved file has three pages and clearly more than two hundred characters of text."],
]


def make_pdf_pages(pages: list[list[str]]) -> bytes:
    """A PDF with one page per list of lines, written by hand like make_pdf (Helvetica; pypdf can read it)."""
    count = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(count))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, lines in enumerate(pages):
        content = "BT /F1 11 Tf 40 760 Td 16 TL " + " ".join(f"({_pdf_escape(line)}) Tj T*" for line in lines) + " ET"
        stream = content.encode("latin-1")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
                       f"/Resources << /Font << /F1 3 0 R >> >> >>".encode())
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def fp_pdf_bytes() -> bytes:
    return make_pdf_pages(FP_PDF_PAGES)


def _e2e_pdf_dir(db_path: Path, pdf_dir: str | None) -> Path:
    """The PDF folder of this e2e run: given, else MIR_PDF_DIR. Only the `pdfs` folder next to the test database (the
    one `create` made) is accepted, so a real data/pdfs can never be written to or deleted from."""
    raw = pdf_dir or os.environ.get("MIR_PDF_DIR", "")
    if not raw:
        raise SystemExit("沒有 PDF 資料夾：請給 --pdf-dir 或設定 MIR_PDF_DIR（create 印出的 pdf_dir）")
    folder = Path(raw).resolve()
    _refuse_if_protected(folder)
    if folder != (db_path.resolve().parent / PDF_FOLDER):
        raise SystemExit(f"拒絕執行：{folder} 不是這個測試資料庫旁邊的 {PDF_FOLDER} 資料夾")
    return folder


def add_full_report_b_rows(path: str, pdf_dir: str | None = None) -> dict:
    target = Path(path)
    _refuse_if_protected(target)
    if not target.is_file():
        raise SystemExit(f"找不到測試資料庫：{target}")
    folder = _e2e_pdf_dir(target, pdf_dir)
    data = fp_pdf_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    report_text = "\n".join(line for page in FP_PDF_PAGES for line in page)
    found = datetime(2026, 12, 8, 9, 0)
    common = dict(
        source_domain="fp-example.com", keyword_id="MT-08", topic_ids="MT-08", relevance_level="高",
        category="Market Trend", primary_reader="PM", library="Public source", status="summarized",
        summary_check="ok", extract_status="ok", filter_basis="full_text", published_at=date(2026, 11, 25),
        content_type="full_report")
    engine = db.get_engine(f"sqlite:///{target.resolve().as_posix()}")
    with Session(engine) as session, session.begin():
        session.add(db.Report(
            id=FP_PDF_ID, url=f"https://fp-example.com/e2e/{FP_PDF_ID}", title=FP_PDF_TITLE,
            summary="工業乙太網路交換器出貨量在調查期間成長 7.5%，買方最重視可靠度與資安。",
            summary_basis="report_pdf", extracted_text="Download the full report to read the survey results.",
            report_links=json.dumps([{"url": FP_PDF_URL, "text": "Download the report", "kind": "pdf"}]),
            report_access="free", access_evidence=f"下載成功：{FP_PDF_URL}", report_error=None,
            pdf_url=FP_PDF_URL, pdf_sha256=sha256, pdf_bytes=len(data), pdf_pages=len(FP_PDF_PAGES),
            pdf_source="download", pdf_fetched_at=found + timedelta(minutes=2),
            report_text=report_text, report_text_used_chars=len(report_text),
            created_at=found, updated_at=found, summarized_at=found + timedelta(minutes=5), **common))
        session.add(db.Report(
            id=FP_FAILED_ID, url=f"https://fp-example.com/e2e/{FP_FAILED_ID}", title=FP_FAILED_TITLE,
            summary="這份報告的網頁介紹提到工廠網路升級的需求持續增加。",
            summary_basis="full_text", extracted_text="工廠網路升級的需求持續增加。完整內容請下載報告。",
            report_links=json.dumps([{"url": FP_FAILED_PDF_URL, "text": "Download the report", "kind": "pdf"}]),
            report_access="failed", access_evidence="取得失敗：HTTP 404", report_error=FP_FAILED_ERROR,
            created_at=found - timedelta(hours=1), updated_at=found - timedelta(hours=1),
            summarized_at=found + timedelta(minutes=5), **common))
    engine.dispose()
    # after the rows: a database without the part B columns fails above and leaves no file behind
    folder.mkdir(exist_ok=True)
    (folder / f"{sha256}.pdf").write_bytes(data)
    return {"pdf_id": FP_PDF_ID, "failed_id": FP_FAILED_ID, "pdf_sha256": sha256, "pdf_bytes": len(data),
            "pdf_pages": len(FP_PDF_PAGES), "pdf_file": str(folder / f"{sha256}.pdf")}


def remove_full_report_b_rows(path: str, after_activity: int, pdf_dir: str | None = None) -> int:
    """Take away the two reports of add_full_report_b_rows, every row that points at them, the activity rows newer
    than `after_activity`, and the saved PDF. Returns the number of reports removed."""
    target = Path(path)
    _refuse_if_protected(target)
    folder = _e2e_pdf_dir(target, pdf_dir)
    removed = _remove_reports(path, [FP_PDF_ID, FP_FAILED_ID], after_activity)
    (folder / f"{hashlib.sha256(fp_pdf_bytes()).hexdigest()}.pdf").unlink(missing_ok=True)
    return removed


# ---------------------------------------------------------------------------------------------------------------
# Full report part C fixtures (web/e2e/full-report-c.spec.ts, docs/features/full_report.feature FG-02 to FG-12, FG-15)
# ---------------------------------------------------------------------------------------------------------------
# Three Full Reports that ask for personal data (access form_required) and have no PDF: they are "waiting for
# download". All 高, so the default view and the 待下載 count show them. Like parts A and B, the spec adds them before
# its tests and takes them away again after, so the counts and the order the other specs check never see them.
#   121: the form's fields were recognized (the spec uploads a PDF to this one).
#   122: the form is loaded by a script, no field was recognized (the spec tries a refused upload on this one).
#   123: fields recognized (the spec marks this one 不下載 and takes it back).
FG_FORM_FIELDS = ["First Name", "Last Name", "Work Email", "Company"]
FG_ROWS = (
    (121, "E2E FG 121 需填資料的完整報告甲", FG_FORM_FIELDS),
    (122, "E2E FG 122 需填資料的完整報告乙", []),
    (123, "E2E FG 123 需填資料的完整報告丙", FG_FORM_FIELDS[2:]),
)
FG_IDS = [rid for rid, *_ in FG_ROWS]
FG_EVIDENCE = "表單服務 HubSpot；按鈕「Get Your Copy Now」"


def fg_form_page(rid: int) -> str:
    return f"https://fg-example.com/reports/{rid}/get-your-copy"


def add_full_report_c_rows(path: str) -> dict:
    target = Path(path)
    _refuse_if_protected(target)
    if not target.is_file():
        raise SystemExit(f"找不到測試資料庫：{target}")
    found = datetime(2026, 12, 9, 9, 0)
    engine = db.get_engine(f"sqlite:///{target.resolve().as_posix()}")
    with Session(engine) as session, session.begin():
        for index, (rid, title, fields) in enumerate(FG_ROWS):
            when = found + timedelta(hours=index)
            session.add(db.Report(
                id=rid, url=f"https://fg-example.com/e2e/{rid}", title=title, source_domain="fg-example.com",
                publisher="FG Example Research", keyword_id="MT-08", topic_ids="MT-08", relevance_level="高",
                category="Market Trend", primary_reader="PM", library="Public source", status="summarized",
                summary=f"{title}：網頁介紹提到工廠網路升級的需求持續增加，完整內容要填表單才能下載。",
                summary_basis="full_text", summary_check="ok", extract_status="ok", filter_basis="full_text",
                extracted_text="工廠網路升級的需求持續增加。完整內容請填寫表單後下載。Get Your Copy Now",
                published_at=date(2026, 11, 28), created_at=when, updated_at=when,
                summarized_at=when + timedelta(minutes=5),
                content_type="full_report", report_access="form_required", access_evidence=FG_EVIDENCE,
                report_links="[]", form_page_url=fg_form_page(rid),
                form_fields=json.dumps({"signals": ["HubSpot"], "fields": fields, "cta": ["Get Your Copy Now"]},
                                       ensure_ascii=False)))
    engine.dispose()
    return {"ids": FG_IDS, "titles": {str(rid): title for rid, title, _ in FG_ROWS},
            "form_pages": {str(rid): fg_form_page(rid) for rid in FG_IDS},
            "form_fields": {str(rid): fields for rid, _, fields in FG_ROWS}}


def remove_full_report_c_rows(path: str, after_activity: int, pdf_dir: str | None = None) -> int:
    """Take away the three reports of add_full_report_c_rows, every row that points at them, the activity rows newer
    than `after_activity`, and the PDFs the spec uploaded to them. Returns the number of reports removed."""
    target = Path(path)
    _refuse_if_protected(target)
    folder = _e2e_pdf_dir(target, pdf_dir)
    hashes: list[str] = []
    con = sqlite3.connect(target, timeout=30)
    try:
        if "pdf_sha256" in [row[1] for row in con.execute("PRAGMA table_info(reports)")]:
            marks = ",".join("?" * len(FG_IDS))
            hashes = [row[0] for row in con.execute(
                f"SELECT pdf_sha256 FROM reports WHERE id IN ({marks}) AND pdf_sha256 IS NOT NULL", FG_IDS)]
    finally:
        con.close()
    removed = _remove_reports(path, FG_IDS, after_activity)
    for sha256 in hashes:
        # only a file name made of a sha256, inside the run's own pdfs folder
        if len(sha256) == 64 and all(c in "0123456789abcdef" for c in sha256):
            (folder / f"{sha256}.pdf").unlink(missing_ok=True)
    return removed


def cleanup(folder: str) -> None:
    path = Path(folder).resolve()
    if not path.name.startswith(PREFIX) or path.parent != _temp_base():
        raise SystemExit(f"拒絕刪除：{path} 不是 e2e 暫存資料夾")
    shutil.rmtree(path, ignore_errors=True)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="E2E test database (front end)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("create")
    add = sub.add_parser("add-activity")
    add.add_argument("--db", required=True)
    add.add_argument("--error")
    add.add_argument("--reason")
    clean = sub.add_parser("cleanup")
    clean.add_argument("--dir", required=True)
    fix = sub.add_parser("fixtures")
    fix.add_argument("--dir", required=True)
    fix.add_argument("--nonce", required=True)
    top = sub.add_parser("max-activity-id")
    top.add_argument("--db", required=True)
    reuse = sub.add_parser("reset-newsletter-use")
    reuse.add_argument("--db", required=True)
    purge = sub.add_parser("purge-uploads")
    purge.add_argument("--db", required=True)
    purge.add_argument("--after-activity", type=int, required=True)
    add_fr = sub.add_parser("add-full-report-rows")
    add_fr.add_argument("--db", required=True)
    remove_fr = sub.add_parser("remove-full-report-rows")
    remove_fr.add_argument("--db", required=True)
    remove_fr.add_argument("--after-activity", type=int, required=True)
    add_fp = sub.add_parser("add-full-report-b-rows")
    add_fp.add_argument("--db", required=True)
    add_fp.add_argument("--pdf-dir")
    remove_fp = sub.add_parser("remove-full-report-b-rows")
    remove_fp.add_argument("--db", required=True)
    remove_fp.add_argument("--pdf-dir")
    remove_fp.add_argument("--after-activity", type=int, required=True)
    add_fg = sub.add_parser("add-full-report-c-rows")
    add_fg.add_argument("--db", required=True)
    remove_fg = sub.add_parser("remove-full-report-c-rows")
    remove_fg.add_argument("--db", required=True)
    remove_fg.add_argument("--pdf-dir")
    remove_fg.add_argument("--after-activity", type=int, required=True)
    args = parser.parse_args()
    if args.command == "create":
        print(json.dumps(create(), ensure_ascii=False))
    elif args.command == "add-activity":
        print(add_activity(args.db, args.error, args.reason))
    elif args.command == "fixtures":
        print(json.dumps(make_upload_fixtures(args.dir, args.nonce)))
    elif args.command == "max-activity-id":
        print(max_activity_id(args.db))
    elif args.command == "reset-newsletter-use":
        reset_newsletter_use(args.db)
    elif args.command == "purge-uploads":
        print(purge_uploads(args.db, args.after_activity))
    elif args.command == "add-full-report-rows":
        print(add_full_report_rows(args.db))
    elif args.command == "remove-full-report-rows":
        print(remove_full_report_rows(args.db, args.after_activity))
    elif args.command == "add-full-report-b-rows":
        print(json.dumps(add_full_report_b_rows(args.db, args.pdf_dir), ensure_ascii=False))
    elif args.command == "remove-full-report-b-rows":
        print(remove_full_report_b_rows(args.db, args.after_activity, args.pdf_dir))
    elif args.command == "add-full-report-c-rows":
        print(json.dumps(add_full_report_c_rows(args.db), ensure_ascii=False))
    elif args.command == "remove-full-report-c-rows":
        print(remove_full_report_c_rows(args.db, args.after_activity, args.pdf_dir))
    else:
        cleanup(args.dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
