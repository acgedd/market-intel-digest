"""Tests for mir.settings (config/search.toml)."""

import pytest

from mir.settings import SEARCH_SETTINGS_PATH, SettingsError, load_search_settings

VALID = """
exclude_domains = ["LinkedIn.com", "www.youtube.com", "linkedin.com"]
[technology]
industrial_modifiers = ["industrial", "OT"]
report_terms = ["white paper"]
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
    assert s.report_terms == ("white paper",)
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
