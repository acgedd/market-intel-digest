"""Tests for mir.settings (config/search.toml)."""

import pytest

from mir.prompts import PROMPT_DIR
from mir.settings import (EXTRACT_SETTINGS_PATH, FILTER_SETTINGS_PATH, SEARCH_SETTINGS_PATH,
                          SUMMARIZE_SETTINGS_PATH, SettingsError, load_extract_settings,
                          load_filter_settings, load_search_settings, load_summarize_settings)

VALID = """
exclude_domains = ["LinkedIn.com", "www.youtube.com", "linkedin.com"]
[technology]
industrial_modifiers = ["industrial", "OT"]
min_results_before_fallback = 3
"""


def write(tmp_path, text):
    p = tmp_path / "search.toml"
    p.write_text(text, encoding="utf-8")
    return p


def test_valid_file(tmp_path):
    s = load_search_settings(write(tmp_path, VALID))
    assert s.exclude_domains == ("linkedin.com", "youtube.com")  # lowercased, www. removed, deduped
    assert s.industrial_modifiers == ("industrial", "OT")
    assert s.min_results_before_fallback == 3


@pytest.mark.parametrize("domain, excluded", [
    ("linkedin.com", True),
    ("tw.linkedin.com", True),
    ("www.youtube.com", True),
    ("notlinkedin.com", False),
    ("linkedin.com.evil.net", False),
])
def test_is_excluded(tmp_path, domain, excluded):
    assert load_search_settings(write(tmp_path, VALID)).is_excluded(domain) is excluded


@pytest.mark.parametrize("text, message", [
    ("exclude_domains = []\n", "technology"),
    (VALID.replace('["LinkedIn.com", "www.youtube.com", "linkedin.com"]', '"linkedin.com"'), "文字清單"),
    (VALID.replace('"LinkedIn.com"', '"linkedin.com/in/x"'), "不是網域"),
    (VALID.replace('["industrial", "OT"]', "[]"), "不能是空的"),
    (VALID.replace("= 3", "= -1"), "min_results"),
    (VALID.replace("= 3", '= "3"'), "min_results"),
    ("exclude_domains = [", "格式錯誤"),
])
def test_invalid_files(tmp_path, text, message):
    with pytest.raises(SettingsError, match=message):
        load_search_settings(write(tmp_path, text))


def test_missing_file(tmp_path):
    with pytest.raises(SettingsError, match="找不到"):
        load_search_settings(tmp_path / "nope.toml")


def test_project_config_is_valid():
    s = load_search_settings(SEARCH_SETTINGS_PATH)
    assert "linkedin.com" in s.exclude_domains
    assert len(s.exclude_domains) == 8
    assert s.min_results_before_fallback == 3

    assert not hasattr(s, "report_terms")  # report terms now come from the keyword workbook


# ---------- extract.toml ----------

EXTRACT_VALID = """
user_agent = "MIR-Digest/0.1 (test)"
robots_agent = "MIR-Digest"
restricted_domains = ["GII.tw", "www.factmr.com"]
min_interval_seconds = 1.5
timeout_seconds = 20
max_download_mb = 30
min_text_chars = 200
max_pdf_pages = 300
pdf_parse_timeout_seconds = 60
pdf_max_decompressed_mb = 50
"""


def write_extract(tmp_path, text):
    p = tmp_path / "extract.toml"
    p.write_text(text, encoding="utf-8")
    return p


def test_extract_valid(tmp_path):
    s = load_extract_settings(write_extract(tmp_path, EXTRACT_VALID))
    assert s.restricted_domains == ("gii.tw", "factmr.com")
    assert s.is_restricted("cn.gii.tw") and not s.is_restricted("notgii.tw")
    assert s.min_interval_seconds == 1.5 and s.min_text_chars == 200


@pytest.mark.parametrize("old, new, message", [
    ("min_interval_seconds = 1.5", "min_interval_seconds = 0.5", "至少要 1 秒"),
    ('user_agent = "MIR-Digest/0.1 (test)"', 'user_agent = ""', "user_agent"),
    ('robots_agent = "MIR-Digest"', 'robots_agent = "MIR Digest"', "空白"),
    ("timeout_seconds = 20", "timeout_seconds = 0", "timeout_seconds"),
    ("min_text_chars = 200", "min_text_chars = -1", "min_text_chars"),
    ("max_pdf_pages = 300", "max_pdf_pages = 0", "max_pdf_pages"),
    ("max_pdf_pages = 300", "", "max_pdf_pages"),
    ("pdf_parse_timeout_seconds = 60", "pdf_parse_timeout_seconds = 0", "pdf_parse_timeout_seconds"),
    ("pdf_max_decompressed_mb = 50", "pdf_max_decompressed_mb = -1", "pdf_max_decompressed_mb"),
])
def test_extract_invalid(tmp_path, old, new, message):
    with pytest.raises(SettingsError, match=message):
        load_extract_settings(write_extract(tmp_path, EXTRACT_VALID.replace(old, new)))


def test_project_extract_config_is_valid():
    s = load_extract_settings(EXTRACT_SETTINGS_PATH)
    assert s.min_interval_seconds >= 1
    assert "MIR-Digest" in s.user_agent
    assert s.is_restricted("cn.gii.tw") and s.is_restricted("dataintelo.com")


FILTER_VALID = """
max_input_chars = 8000
max_output_tokens = 600
max_cost_usd_per_run = 1.0
prompt_version = "filter_v1"
"""


def write_filter(tmp_path, text):
    p = tmp_path / "filter.toml"
    p.write_text(text, encoding="utf-8")
    return p


def test_filter_valid(tmp_path):
    s = load_filter_settings(write_filter(tmp_path, FILTER_VALID))
    assert s.max_input_chars == 8000 and s.max_cost_usd_per_run == 1.0
    assert s.prompt_version == "filter_v1"


@pytest.mark.parametrize("old, new, message", [
    ("max_input_chars = 8000", "max_input_chars = 100", "至少要 500"),
    ("max_input_chars = 8000", "", "max_input_chars"),
    ("max_output_tokens = 600", "max_output_tokens = -5", "max_output_tokens"),
    ("max_cost_usd_per_run = 1.0", "max_cost_usd_per_run = -1", "max_cost_usd_per_run"),
    ("max_cost_usd_per_run = 1.0", "", "max_cost_usd_per_run"),
    ('prompt_version = "filter_v1"', 'prompt_version = "../secret"', "prompt_version"),
])
def test_filter_invalid(tmp_path, old, new, message):
    with pytest.raises(SettingsError, match=message):
        load_filter_settings(write_filter(tmp_path, FILTER_VALID.replace(old, new)))


def test_project_filter_config_is_valid():
    s = load_filter_settings(FILTER_SETTINGS_PATH)
    assert s.max_input_chars == 8000
    assert s.max_cost_usd_per_run <= 1.0
    assert (PROMPT_DIR / f"{s.prompt_version}.md").exists()
    assert (PROMPT_DIR / f"{s.prompt_version}_input.md").exists()


def test_project_summarize_config_is_valid():
    s = load_summarize_settings(SUMMARIZE_SETTINGS_PATH)
    assert s.max_input_chars == 30000 and s.relevance_levels == ("高", "中")
    assert s.library == "Public source"
    assert s.subfolder_by_category["Key Competitor"] == "Competitors"
    assert s.subfolder_by_category["Industry Event"] == "Exhibition"       # client Q3, 2026-11-22
    assert "Industry Event" not in s.subfolder_notes
    assert (PROMPT_DIR / f"{s.prompt_version}.md").exists()
    assert (PROMPT_DIR / f"{s.prompt_version}_input.md").exists()
    assert (PROMPT_DIR / f"{s.prompt_version}_retry.md").exists()


def test_project_extra_competitors_are_the_14_approved():
    s = load_summarize_settings(SUMMARIZE_SETTINGS_PATH)
    assert len(s.extra_competitors) == 14
    assert "2026-11-22" in s.extra_competitors_source
    ids = [c.id for c in s.extra_competitors]
    assert len(set(ids)) == 14 and not any(i.startswith("CP-") for i in ids)   # no clash with workbook IDs
    assert all(c.label and c.aliases for c in s.extra_competitors)


@pytest.mark.parametrize("extra, message", [
    ('[[extra_competitors]]\nid = "CX-01"\nlabel = "A"\naliases = ["Alpha"]\n'
     '[[extra_competitors]]\nid = "CX-01"\nlabel = "B"\naliases = ["Beta"]\n', "重複"),
    ('[[extra_competitors]]\nid = "CX-01"\nlabel = "A"\naliases = []\n', "不能是空的"),
    ('[[extra_competitors]]\nid = "CX-01"\nlabel = "A"\naliases = ["X"]\n', "太短"),
])
def test_extra_competitors_invalid(tmp_path, extra, message):
    text = SUMMARIZE_SETTINGS_PATH.read_text(encoding="utf-8")
    text = text.split("[[extra_competitors]]")[0] + "\n" + extra
    p = tmp_path / "summarize.toml"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(SettingsError, match=message):
        load_summarize_settings(p)


@pytest.mark.parametrize("old, new, message", [
    ('"Technology" = "Technology"', '"Technology" = "Tech"', "子資料夾只能是"),
    ('effort = "medium"', 'effort = "max"', "effort"),
    ('relevance_levels = ["高", "中"]', 'relevance_levels = ["很高"]', "relevance_levels"),
    ("max_input_chars = 30000", "max_input_chars = 10", "至少要 1000"),
])
def test_summarize_invalid(tmp_path, old, new, message):
    text = SUMMARIZE_SETTINGS_PATH.read_text(encoding="utf-8")
    assert old in text
    p = tmp_path / "summarize.toml"
    p.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(SettingsError, match=message):
        load_summarize_settings(p)
