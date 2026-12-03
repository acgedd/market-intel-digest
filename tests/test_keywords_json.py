"""Tests for the keyword JSON the server reads (data/keywords.json, MIR_KEYWORDS).

The keyword workbook never goes to the server (user decisions, 2026-11-28 and 2026-12-03). The bundle script
turns it into this file: enabled topics, product line anchors, exclusion rules and query rules, without notes
and without disabled topics. Workbooks here are generated in tmp_path; nothing real is read.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from mir import db, keywords
from mir.keywords import (
    ExclusionRule,
    KeywordConfig,
    KeywordFileError,
    ProductLine,
    QueryRule,
    Topic,
    keyword_config_from_dict,
    keyword_config_to_dict,
    load_keyword_config,
    load_keyword_json,
    load_pipeline_keywords,
    write_keyword_json,
)
from tests.test_deploy_bundle import bundle_tools, good_entries, make_tar
from tests.test_keywords import DEFAULT_EX, DEFAULT_PLS, DEFAULT_QR, make_workbook, topic_row

NOTE_TEXT = "INTERNAL-NOTE-do-not-ship"
OFF_ID = "T-OFF-99"


def small_config() -> KeywordConfig:
    """A valid config built by hand: one topic per category scope is not needed, one is enough."""
    return KeywordConfig(
        topics=[Topic(id="MT-01", category="Market Trend", subcategory="Sub", topic_en="Trend",
                      topic_zh="趨勢", keywords_en=("alpha", "beta"), keywords_zh=("甲",), priority="P1",
                      product_lines=("SW",), readers=("業務", "研發"), note="")],
        product_lines=[ProductLine("SW", "交換器", "Switch", ("switch",), ("交換器",))],
        exclusions=[ExclusionRule("排除", ("hiring", "徵才"), "HR content")],
        query_rules=[QueryRule("競品動態", "[競品名稱] + (new product | launch)"),
                     QueryRule("產業展會", "[展會名稱] + (exhibitor | recap)"),
                     QueryRule("市場趨勢", "[趨勢關鍵字] + (market report | forecast)"),
                     QueryRule("技術", "[技術關鍵字] + (industrial | OT)"),
                     QueryRule("日期", "預設只收錄過去 12 個月內發布")])


def workbook_with_notes(tmp_path: Path) -> Path:
    """Topics that have a note, and one disabled topic."""
    rows = [topic_row("T-01"), topic_row("T-02", "P2"), topic_row(OFF_ID, "P3", enabled="N")]
    for row in rows:
        row[10] = NOTE_TEXT if row[0] != OFF_ID else NOTE_TEXT + "-off"       # the 備註 column
    return make_workbook(tmp_path / "kw.xlsx", topics=rows)


def as_shipped(config: KeywordConfig) -> list[Topic]:
    return [replace(t, note="") for t in config.topics]


# ---------- the JSON form ----------

def test_round_trip_equal(tmp_path):
    original = load_keyword_config(workbook_with_notes(tmp_path))
    back = keyword_config_from_dict(keyword_config_to_dict(original))
    assert back.topics == as_shipped(original)
    assert back.product_lines == original.product_lines
    assert back.exclusions == original.exclusions
    assert back.query_rules == original.query_rules
    assert all(t.note == "" for t in back.topics) and original.topics[0].note == NOTE_TEXT
    assert back.source is None and "source" not in keyword_config_to_dict(original)
    # the file route gives the same
    out = tmp_path / "out" / "keywords.json"
    write_keyword_json(original, out)
    from_file = load_keyword_json(out)
    assert from_file.topics == back.topics and from_file.query_rules == original.query_rules
    assert from_file.source == out


def test_json_has_no_note_and_no_disabled_topics(tmp_path):
    original = load_keyword_config(workbook_with_notes(tmp_path))
    assert original.disabled_count == 1
    out = tmp_path / "keywords.json"
    write_keyword_json(original, out)
    text = out.read_text(encoding="utf-8")
    assert NOTE_TEXT not in text and OFF_ID not in text
    data = json.loads(text)
    assert [t["id"] for t in data["topics"]] == ["T-01", "T-02"]
    assert all(t["note"] == "" for t in data["topics"])
    assert data["version"] == 1
    assert set(data) == {"version", "topics", "product_lines", "exclusions", "query_rules", "disabled_count"}


def test_the_derived_values_still_work_after_the_round_trip(tmp_path):
    original = load_keyword_config(make_workbook(tmp_path / "k.xlsx", qr=DEFAULT_QR, pls=DEFAULT_PLS, ex=DEFAULT_EX))
    out = tmp_path / "keywords.json"
    write_keyword_json(original, out)
    back = load_keyword_json(out)
    assert back.date_window_months() == original.date_window_months() == 18
    assert back.report_terms() == original.report_terms()
    assert back.priority_counts() == original.priority_counts()
    assert back.modifiers_for(back.topics[0]) == original.modifiers_for(original.topics[0])


def test_writing_an_empty_config_fails_and_leaves_no_file(tmp_path):
    out = tmp_path / "keywords.json"
    with pytest.raises(KeywordFileError, match="沒有任何啟用的主題"):
        write_keyword_json(replace(small_config(), topics=[]), out)
    assert not out.exists()


def test_a_file_that_does_not_read_back_the_same_is_removed(tmp_path, monkeypatch):
    out = tmp_path / "keywords.json"
    real = keywords.load_keyword_json

    def changed(path):
        config = real(path)
        config.topics[0] = replace(config.topics[0], topic_zh="別的")
        return config
    monkeypatch.setattr(keywords, "load_keyword_json", changed)
    with pytest.raises(KeywordFileError, match="不一樣"):
        write_keyword_json(small_config(), out)
    assert not out.exists()


# ---------- a wrong file raises without quoting what it holds ----------

SECRET = "SECRET-CONTENT-123"


def good_data() -> dict:
    return keyword_config_to_dict(small_config())


def broken(change) -> bytes:
    data = good_data()
    change(data)
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


BAD_FILES = {
    "missing topics key": broken(lambda d: d.pop("topics")),
    "missing product_lines key": broken(lambda d: d.pop("product_lines")),
    "topic missing a field": broken(lambda d: d["topics"][0].pop("keywords_en")),
    "topic with an extra field": broken(lambda d: d["topics"][0].update({SECRET: "x"})),
    "topic field of the wrong type": broken(lambda d: d["topics"][0].update({"topic_en": 5})),
    "list field with a number": broken(lambda d: d["topics"][0].update({"readers": [SECRET, 3]})),
    "topics not a list": broken(lambda d: d.update({"topics": {SECRET: 1}})),
    "no topics": broken(lambda d: d.update({"topics": []})),
    "wrong version": broken(lambda d: d.update({"version": 2})),
    "bad priority": broken(lambda d: d["topics"][0].update({"priority": SECRET})),
    "unknown product line": broken(lambda d: d["topics"][0].update({"product_lines": [SECRET]})),
    "no keywords": broken(lambda d: d["topics"][0].update({"keywords_en": [], "keywords_zh": []})),
    "duplicate id": broken(lambda d: d["topics"].append(dict(d["topics"][0]))),
    "empty id": broken(lambda d: d["topics"][0].update({"id": " "})),
    "query rule scope missing": broken(lambda d: d.update({"query_rules": d["query_rules"][1:]})),
    "exclusion without terms": broken(lambda d: d["exclusions"][0].update({"terms": []})),
    "disabled_count wrong": broken(lambda d: d.update({"disabled_count": -1})),
    "not an object": json.dumps([SECRET]).encode("utf-8"),
    "not json": SECRET.encode("utf-8") + b" {",
    "not utf-8": b"\xff\xfe\x00" + SECRET.encode("utf-8"),
}


@pytest.mark.parametrize("label", sorted(BAD_FILES))
def test_bad_json_raises_without_quoting(label, tmp_path):
    data = BAD_FILES[label]
    with pytest.raises(KeywordFileError) as caught:
        keywords.parse_keyword_json(data)
    assert SECRET not in str(caught.value)
    path = tmp_path / "keywords.json"
    path.write_bytes(data)
    with pytest.raises(KeywordFileError) as caught:
        load_keyword_json(path)
    assert SECRET not in str(caught.value) and str(path) in str(caught.value)


def test_a_missing_file_raises_keyword_file_error(tmp_path):
    with pytest.raises(KeywordFileError, match="讀不到"):
        load_keyword_json(tmp_path / "nope.json")


def test_a_bom_in_front_is_accepted(tmp_path):
    path = tmp_path / "keywords.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(good_data()).encode("utf-8"))
    assert [t.id for t in load_keyword_json(path).topics] == ["MT-01"]


# ---------- which file the pipeline reads ----------

def test_load_pipeline_keywords_prefers_env(tmp_path, monkeypatch):
    excel = make_workbook(tmp_path / "kw.xlsx")
    json_path = tmp_path / "from-json.json"
    write_keyword_json(small_config(), json_path)
    monkeypatch.setattr(keywords, "DEFAULT_PATH", excel)

    monkeypatch.delenv("MIR_KEYWORDS", raising=False)
    from_excel = load_pipeline_keywords()
    assert [t.id for t in from_excel.topics][:2] == ["T-01", "T-02"] and from_excel.source == excel

    monkeypatch.setenv("MIR_KEYWORDS", str(json_path))
    from_json = load_pipeline_keywords()
    assert [t.id for t in from_json.topics] == ["MT-01"] and from_json.source == json_path

    monkeypatch.setenv("MIR_KEYWORDS", "   ")                      # blank = not set
    assert load_pipeline_keywords().source == excel


def test_env_path_expands_home_and_relative_paths(tmp_path, monkeypatch):
    (tmp_path / "mir" / "data").mkdir(parents=True)
    write_keyword_json(small_config(), tmp_path / "mir" / "data" / "keywords.json")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("MIR_KEYWORDS", "~/mir/data/keywords.json")           # as in .env.server.example
    assert load_pipeline_keywords().source == tmp_path / "mir" / "data" / "keywords.json"

    monkeypatch.setattr(keywords, "PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("MIR_KEYWORDS", "mir/data/keywords.json")             # relative: from the project root
    assert load_pipeline_keywords().source == tmp_path / "mir" / "data" / "keywords.json"


def test_a_wrong_file_named_by_env_is_not_replaced_by_the_workbook(tmp_path, monkeypatch):
    excel = make_workbook(tmp_path / "kw.xlsx")
    monkeypatch.setattr(keywords, "DEFAULT_PATH", excel)
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"not json")
    monkeypatch.setenv("MIR_KEYWORDS", str(bad))
    with pytest.raises(KeywordFileError):
        load_pipeline_keywords()
    monkeypatch.setenv("MIR_KEYWORDS", str(tmp_path / "missing.json"))
    with pytest.raises(KeywordFileError):
        load_pipeline_keywords()


def test_the_pipeline_reads_keywords_through_load_pipeline_keywords(tmp_path, monkeypatch):
    from mir.pipeline import run_pipeline
    from tests.test_pipeline import SEARCH_SETTINGS, FakeLLM, FakeTavily, fake_fetcher

    json_path = tmp_path / "keywords.json"
    write_keyword_json(small_config(), json_path)
    monkeypatch.setenv("MIR_KEYWORDS", str(json_path))
    engine = db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'p.db').as_posix()}"))
    summary = run_pipeline(["MT-01"], engine=engine, config=None, search_settings=SEARCH_SETTINGS,
                           search_client=FakeTavily([{"results": []}]), llm_client=FakeLLM([], []),
                           fetcher=fake_fetcher({}))
    first = summary.steps[0]
    assert first.name == "讀關鍵字" and first.error is None and first.count == 1
    assert "MT-01 趨勢" in first.detail


# ---------- the bundle script ----------

def test_make_keywords_json_in_bundle(tmp_path):
    workbook = workbook_with_notes(tmp_path)
    out = tmp_path / "files" / "data" / "keywords.json"
    assert bundle_tools.make_keywords_json(workbook, out) == 2
    config = load_keyword_json(out)
    assert [t.id for t in config.topics] == ["T-01", "T-02"]
    assert NOTE_TEXT not in out.read_text(encoding="utf-8")


def test_the_command_line_writes_the_file_or_fails_loudly(tmp_path, capsys):
    workbook = workbook_with_notes(tmp_path)
    out = tmp_path / "keywords.json"
    assert bundle_tools.main(["keywords-json", str(workbook), str(out)]) == 0
    assert "2 個啟用主題" in capsys.readouterr().out and out.is_file()
    out.unlink()
    assert bundle_tools.main(["keywords-json", str(tmp_path / "nope.xlsx"), str(out)]) == 1
    broken_book = tmp_path / "broken.xlsx"
    broken_book.write_bytes(b"not a workbook")
    assert bundle_tools.main(["keywords-json", str(broken_book), str(out)]) == 1
    assert "失敗" in capsys.readouterr().err and not out.exists()


def test_a_workbook_without_enabled_topics_makes_no_file(tmp_path, capsys):
    workbook = make_workbook(tmp_path / "off.xlsx", topics=[topic_row("T-01", enabled="N")])
    out = tmp_path / "keywords.json"
    assert bundle_tools.main(["keywords-json", str(workbook), str(out)]) == 1
    assert "沒有任何啟用的主題" in capsys.readouterr().err and not out.exists()


def test_check_bundle_requires_a_valid_keywords_json(tmp_path):
    assert bundle_tools.check_bundle(make_tar(tmp_path / "good.tar.gz", good_entries())).problems == []

    entries = good_entries()
    del entries["data/keywords.json"]
    problems = bundle_tools.check_bundle(make_tar(tmp_path / "missing.tar.gz", entries)).problems
    assert any("缺少檔案：data/keywords.json" in p for p in problems), problems

    entries = good_entries() | {"data/keywords.json": (b"{" + SECRET.encode(), 0o644)}
    problems = bundle_tools.check_bundle(make_tar(tmp_path / "bad.tar.gz", entries)).problems
    assert any(p.startswith("data/keywords.json：") for p in problems), problems
    assert not any(SECRET in p for p in problems)


def test_check_bundle_refuses_a_keywords_json_that_carries_notes(tmp_path):
    data = good_data()
    data["topics"][0]["note"] = NOTE_TEXT
    entries = good_entries() | {"data/keywords.json": (json.dumps(data).encode("utf-8"), 0o644)}
    problems = bundle_tools.check_bundle(make_tar(tmp_path / "noted.tar.gz", entries)).problems
    assert any("備註不能進打包檔" in p for p in problems), problems
    assert not any(NOTE_TEXT in p for p in problems)


def test_check_bundle_accepts_the_generated_file(tmp_path):
    out = tmp_path / "keywords.json"
    bundle_tools.make_keywords_json(workbook_with_notes(tmp_path), out)
    entries = good_entries() | {"data/keywords.json": (out.read_bytes(), 0o644)}
    assert bundle_tools.check_bundle(make_tar(tmp_path / "ok.tar.gz", entries)).problems == []


def test_the_bundle_script_makes_the_keyword_json():
    text = (Path(__file__).resolve().parents[1] / "scripts" / "make_deploy_bundle.ps1").read_text(encoding="utf-8-sig")
    assert "'keywords-json', $KeywordsPath" in text and "files\\data\\keywords.json" in text


def test_the_server_env_example_names_the_keyword_file():
    text = (Path(__file__).resolve().parents[1] / "deploy" / ".env.server.example").read_text(encoding="utf-8")
    assert "\nMIR_KEYWORDS=~/mir/data/keywords.json\n" in text and "\nMIR_SCHEDULER=false\n" in text
    assert "No Claude or Tavily key belongs here" not in text and "set_server_ai_key.py" in text
