"""Editable settings in config/*.toml (not hard-coded, so the client can change them).

- config/search.toml  -> SearchSettings  (excluded domains, Technology modifiers, fallback threshold)
- config/extract.toml -> ExtractSettings (User-Agent, restricted sites, politeness, limits)

Report terms are not here: they come from the keyword workbook (查詢組合規則 > 報告型態).
Invalid or missing settings raise SettingsError with the file and key name.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from mir.db import PROJECT_ROOT

SEARCH_SETTINGS_PATH = PROJECT_ROOT / "config" / "search.toml"
EXTRACT_SETTINGS_PATH = PROJECT_ROOT / "config" / "extract.toml"
MIN_POLITE_INTERVAL = 1.0  # seconds between requests to the same site; never lower


class SettingsError(ValueError):
    pass


def domain_matches(domain: str, domains: tuple[str, ...]) -> bool:
    """True if `domain` is one of `domains` or a subdomain of one."""
    domain = domain.lower().removeprefix("www.")
    return any(domain == d or domain.endswith("." + d) for d in domains)


@dataclass(frozen=True)
class SearchSettings:
    exclude_domains: tuple[str, ...]
    industrial_modifiers: tuple[str, ...]
    min_results_before_fallback: int

    def is_excluded(self, domain: str) -> bool:
        return domain_matches(domain, self.exclude_domains)


@dataclass(frozen=True)
class ExtractSettings:
    user_agent: str
    robots_agent: str             # name matched against "User-agent:" lines in robots.txt
    restricted_domains: tuple[str, ...]
    min_interval_seconds: float   # per site, between two requests
    timeout_seconds: float
    max_download_mb: float
    min_text_chars: int

    def is_restricted(self, domain: str) -> bool:
        return domain_matches(domain, self.restricted_domains)


# ---------- helpers ----------

def _read_toml(path: Path) -> dict:
    if not path.exists():
        raise SettingsError(f"找不到設定檔：{path}")
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"{path.name} 格式錯誤：{exc}") from exc


def _str_list(data: dict, key: str, path: Path, *, allow_empty: bool) -> tuple[str, ...]:
    value = data.get(key)
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise SettingsError(f"{path.name}：{key} 必須是文字清單")
    items = tuple(v.strip() for v in value if v.strip())
    if not items and not allow_empty:
        raise SettingsError(f"{path.name}：{key} 不能是空的")
    return items


def _domain_list(data: dict, key: str, path: Path) -> tuple[str, ...]:
    domains = _str_list(data, key, path, allow_empty=True)
    domains = tuple(dict.fromkeys(d.lower().removeprefix("www.") for d in domains))
    for d in domains:
        if "/" in d or " " in d or "." not in d:
            raise SettingsError(f"{path.name}：{key} 裡的「{d}」不是網域（例：linkedin.com）")
    return domains


def _int(data: dict, key: str, path: Path) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise SettingsError(f"{path.name}：{key} 必須是 0 以上的整數")
    return value


def _positive(data: dict, key: str, path: Path) -> float:
    value = data.get(key)
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise SettingsError(f"{path.name}：{key} 必須是大於 0 的數字")
    return float(value)


def _text(data: dict, key: str, path: Path) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{path.name}：{key} 不能是空的")
    return value.strip()


# ---------- loaders ----------

def load_search_settings(path: str | Path = SEARCH_SETTINGS_PATH) -> SearchSettings:
    path = Path(path)
    data = _read_toml(path)
    tech = data.get("technology")
    if not isinstance(tech, dict):
        raise SettingsError(f"{path.name}：缺少 [technology] 區段")
    return SearchSettings(
        exclude_domains=_domain_list(data, "exclude_domains", path),
        industrial_modifiers=_str_list(tech, "industrial_modifiers", path, allow_empty=False),
        min_results_before_fallback=_int(tech, "min_results_before_fallback", path),
    )


def load_extract_settings(path: str | Path = EXTRACT_SETTINGS_PATH) -> ExtractSettings:
    path = Path(path)
    data = _read_toml(path)
    agent = _text(data, "robots_agent", path)
    if " " in agent:
        raise SettingsError(f"{path.name}：robots_agent 不能有空白（例：MIR-Digest）")
    interval = _positive(data, "min_interval_seconds", path)
    if interval < MIN_POLITE_INTERVAL:
        raise SettingsError(f"{path.name}：min_interval_seconds 至少要 {MIN_POLITE_INTERVAL:g} 秒")
    return ExtractSettings(
        user_agent=_text(data, "user_agent", path),
        robots_agent=agent,
        restricted_domains=_domain_list(data, "restricted_domains", path),
        min_interval_seconds=interval,
        timeout_seconds=_positive(data, "timeout_seconds", path),
        max_download_mb=_positive(data, "max_download_mb", path),
        min_text_chars=_int(data, "min_text_chars", path),
    )
