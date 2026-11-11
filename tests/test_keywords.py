"""Tests for mir.keywords using a synthetic workbook (no real client data)."""

from pathlib import Path

import pytest
from openpyxl import Workbook

from mir import keywords
from mir.keywords import KeywordFileError, load_keyword_config

TOPIC_HEADER = list(keywords.TOPIC_COLUMNS)
PL_HEADER = list(keywords.PRODUCT_LINE_COLUMNS)
EX_HEADER = list(keywords.EXCLUSION_COLUMNS)


def topic_row(id_, priority="P1", enabled="Y", product_lines="SW; RT",
              kw_en="alpha | beta", kw_zh="甲 | 乙"):
    return [id_, "Market Trend", "Sub", f"Topic {id_}", f"主題 {id_}",
            kw_en, kw_zh, priority, product_lines, "業務; 產品經理", None, enabled]


DEFAULT_TOPICS = [
    topic_row("T-01", "P1"),
    topic_row("T-02", "P1"),
    topic_row("T-03", "P2"),
    topic_row("T-04", "P3"),
    topic_row("T-05", "P1", enabled="N"),
    topic_row("T-06", "P2", enabled=" y "),  # lowercase / spaces still count as Y
]
DEFAULT_PLS = [
    ["SW", "交換器", "Switch", "switch | managed switch", "交換器"],
    ["RT", "路由器", "Router", "router", "路由器"],
]
DEFAULT_EX = [
    ["消歧", "CRA", "only with Cyber Resilience Act"],
    ["排除", "recruitment; hiring; 徵才", "HR content"],
]


def make_workbook(path: Path, topics=None, pls=None, ex=None,
                  topic_header=None, skip_sheet=None) -> Path:
    wb = Workbook()
    wb.active.title = "說明"
    sheets = {
        keywords.SHEET_TOPICS: (topic_header or TOPIC_HEADER, DEFAULT_TOPICS if topics is None else topics),
        keywords.SHEET_PRODUCT_LINES: (PL_HEADER, DEFAULT_PLS if pls is None else pls),
        keywords.SHEET_EXCLUSIONS: (EX_HEADER, DEFAULT_EX if ex is None else ex),
    }
    for name, (header, rows) in sheets.items():
        if name == skip_sheet:
            continue
        ws = wb.create_sheet(name)
        ws.append(header)
        for r in rows:
            ws.append(r)
    wb.save(path)
    return path


@pytest.fixture
def xlsx(tmp_path):
    return make_workbook(tmp_path / "kw.xlsx")


def test_only_enabled_topics_loaded(xlsx):
    cfg = load_keyword_config(xlsx)
    ids = [t.id for t in cfg.topics]
    assert "T-05" not in ids
    assert "T-06" in ids
    assert cfg.disabled_count == 1


def test_priority_counts(xlsx):
    cfg = load_keyword_config(xlsx)
    assert cfg.priority_counts() == {"P1": 2, "P2": 2, "P3": 1}
    assert [t.id for t in cfg.topics_by_priority("P1")] == ["T-01", "T-02"]


def test_keyword_and_list_splitting(xlsx):
    t = load_keyword_config(xlsx).topics[0]
    assert t.keywords_en == ("alpha", "beta")
    assert t.keywords_zh == ("甲", "乙")
    assert t.product_lines == ("SW", "RT")
    assert t.readers == ("業務", "產品經理")


def test_product_lines_and_exclusions(xlsx):
    cfg = load_keyword_config(xlsx)
    assert [pl.code for pl in cfg.product_lines] == ["SW", "RT"]
    assert cfg.product_lines[0].anchors_en == ("switch", "managed switch")
    assert cfg.exclusions[1].terms == ("recruitment", "hiring", "徵才")
    assert cfg.exclusions[0].kind == "消歧"


def test_column_order_does_not_matter(tmp_path):
    header = list(reversed(TOPIC_HEADER))
    rows = [list(reversed(topic_row("T-01")))]
    cfg = load_keyword_config(make_workbook(tmp_path / "k.xlsx", topics=rows, topic_header=header))
    assert cfg.topics[0].id == "T-01"
    assert cfg.topics[0].priority == "P1"


def test_blank_rows_ignored(tmp_path):
    rows = [topic_row("T-01"), [None] * 12, topic_row("T-02")]
    cfg = load_keyword_config(make_workbook(tmp_path / "k.xlsx", topics=rows))
    assert len(cfg.topics) == 2


@pytest.mark.parametrize("bad_rows, message", [
    ([topic_row("T-01"), topic_row("T-01")], "重複"),
    ([topic_row(None)], "ID 是空的"),
    ([topic_row("T-01", priority="P9")], "優先級"),
    ([topic_row("T-01", enabled="maybe")], "啟用"),
    ([topic_row("T-01", kw_en=None, kw_zh=None)], "沒有任何關鍵字"),
    ([topic_row("T-01", product_lines="SW; XX")], "XX"),
])
def test_bad_topic_rows_raise(tmp_path, bad_rows, message):
    path = make_workbook(tmp_path / "k.xlsx", topics=bad_rows)
    with pytest.raises(KeywordFileError, match=message):
        load_keyword_config(path)


def test_disabled_bad_row_still_skipped(tmp_path):
    # A disabled row with a bad priority should not block loading.
    rows = [topic_row("T-01"), topic_row("T-02", priority="??", enabled="N")]
    cfg = load_keyword_config(make_workbook(tmp_path / "k.xlsx", topics=rows))
    assert [t.id for t in cfg.topics] == ["T-01"]


def test_missing_sheet_raises(tmp_path):
    path = make_workbook(tmp_path / "k.xlsx", skip_sheet=keywords.SHEET_EXCLUSIONS)
    with pytest.raises(KeywordFileError, match="找不到工作表"):
        load_keyword_config(path)


def test_missing_column_raises(tmp_path):
    header = [h for h in TOPIC_HEADER if h != "優先級"]
    path = make_workbook(tmp_path / "k.xlsx", topics=[], topic_header=header)
    with pytest.raises(KeywordFileError, match="缺少欄位"):
        load_keyword_config(path)


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_keyword_config(tmp_path / "nope.xlsx")


def test_main_prints_counts(xlsx, capsys):
    assert keywords.main([str(xlsx)]) == 0
    out = capsys.readouterr().out
    assert "P1: 2" in out and "P2: 2" in out and "P3: 1" in out


def test_main_reports_error(tmp_path, capsys):
    assert keywords.main([str(tmp_path / "nope.xlsx")]) == 1
    assert "錯誤" in capsys.readouterr().err


@pytest.mark.skipif(not keywords.DEFAULT_PATH.exists(), reason="real keyword file not present")
def test_real_file_loads():
    cfg = load_keyword_config()
    assert len(cfg.topics) > 0
    assert sum(cfg.priority_counts().values()) == len(cfg.topics)
