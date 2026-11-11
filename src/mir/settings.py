"""Editable settings in config/*.toml (not hard-coded, so the client can change them).

Invalid or missing settings raise SettingsError with the file and key name.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from mir.db import PROJECT_ROOT

SEARCH_SETTINGS_PATH = PROJECT_ROOT / "config" / "search.toml"


class SettingsError(ValueError):
    pass


@dataclass(frozen=True)
class SearchSettings:
    exclude_domains: tuple[str, ...]
    industrial_modifiers: tuple[str, ...]
    report_terms: tuple[str, ...]
    min_results_before_fallback: int

    def is_excluded(self, domain: str) -> bool:
        domain = domain.lower().removeprefix("www.")
        return any(domain == d or domain.endswith("." + d) for d in self.exclude_domains)


def _str_list(data: dict, key: str, path: Path, *, allow_empty: bool) -> tuple[str, ...]:
    value = data.get(key)
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise SettingsError(f"{path.name}：{key} 必須是文字清單")
    items = tuple(v.strip() for v in value if v.strip())
    if not items and not allow_empty:
        raise SettingsError(f"{path.name}：{key} 不能是空的")
    return items


def load_search_settings(path: str | Path = SEARCH_SETTINGS_PATH) -> SearchSettings:
    path = Path(path)
    if not path.exists():
        raise SettingsError(f"找不到設定檔：{path}")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"{path.name} 格式錯誤：{exc}") from exc

    tech = data.get("technology")
    if not isinstance(tech, dict):
        raise SettingsError(f"{path.name}：缺少 [technology] 區段")

    domains = _str_list(data, "exclude_domains", path, allow_empty=True)
    domains = tuple(dict.fromkeys(d.lower().removeprefix("www.") for d in domains))
    for d in domains:
        if "/" in d or " " in d or "." not in d:
            raise SettingsError(f"{path.name}：exclude_domains 裡的「{d}」不是網域（例：linkedin.com）")

    min_results = tech.get("min_results_before_fallback")
    if not isinstance(min_results, int) or isinstance(min_results, bool) or min_results < 0:
        raise SettingsError(f"{path.name}：min_results_before_fallback 必須是 0 以上的整數")

    return SearchSettings(
        exclude_domains=domains,
        industrial_modifiers=_str_list(tech, "industrial_modifiers", path, allow_empty=False),
        report_terms=_str_list(tech, "report_terms", path, allow_empty=True),
        min_results_before_fallback=min_results,
    )
