"""Editable settings in config/*.toml (not hard-coded, so the client can change them).

- config/search.toml  -> SearchSettings  (excluded domains, Technology modifiers, fallback threshold)
- config/extract.toml -> ExtractSettings (User-Agent, restricted sites, politeness, limits)
- config/filter.toml  -> FilterSettings  (AI input length cap, cost cap, prompt version)
- config/summarize.toml -> SummarizeSettings (input cap, cost cap, SharePoint category mapping, full report limits)
- config/fullreport.toml -> FullReportSettings (download link words, form signals, connections per report)
- config/newsletter.toml -> NewsletterSettings (prompts per reader, reports per newsletter, cost cap)
- config/schedule.toml -> ScheduleSettings (weekly schedule defaults, monthly AI budget, per-run limits)

Report terms are not here: they come from the keyword workbook (查詢組合規則 > 報告型態).
Invalid or missing settings raise SettingsError with the file and key name.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mir.db import INTERNAL_LIBRARY, PROJECT_ROOT

SEARCH_SETTINGS_PATH = PROJECT_ROOT / "config" / "search.toml"
EXTRACT_SETTINGS_PATH = PROJECT_ROOT / "config" / "extract.toml"
FILTER_SETTINGS_PATH = PROJECT_ROOT / "config" / "filter.toml"
SUMMARIZE_SETTINGS_PATH = PROJECT_ROOT / "config" / "summarize.toml"
QUALITY_SETTINGS_PATH = PROJECT_ROOT / "config" / "quality.toml"
FULLREPORT_SETTINGS_PATH = PROJECT_ROOT / "config" / "fullreport.toml"
NEWSLETTER_SETTINGS_PATH = PROJECT_ROOT / "config" / "newsletter.toml"
NEWSLETTER_READERS = ("業務", "研發", "PM", "主管")
SHAREPOINT_SUBFOLDERS = ("Market Trend", "Competitors", "Technology", "Exhibition")
LIBRARIES = ("Public source", INTERNAL_LIBRARY)   # SharePoint document libraries (top folder level)
EFFORT_LEVELS = ("low", "medium", "high")
MIN_POLITE_INTERVAL = 1.0  # seconds between requests to the same site; never lower


class SettingsError(ValueError):
    pass


def domain_matches(domain: str, domains: tuple[str, ...]) -> bool:
    """True if `domain` is one of `domains` or a subdomain of one. "example.com." (the same host, written with the
    dot of the DNS root) counts as "example.com"."""
    domain = domain.lower().rstrip(".").removeprefix("www.")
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
    # PDF safety limits (a malicious PDF can expand to gigabytes when decompressed)
    max_pdf_pages: int = 300
    pdf_parse_timeout_seconds: float = 60.0
    pdf_max_decompressed_mb: float = 50.0  # per compressed stream inside the PDF
    pdf_max_memory_mb: float = 1024.0      # address-space limit of the PDF child process (Linux only)
    max_download_seconds: float = 120.0    # one fetch as a whole (timeout_seconds is for each wait in between)

    def is_restricted(self, domain: str) -> bool:
        return domain_matches(domain, self.restricted_domains)


@dataclass(frozen=True)
class FilterSettings:
    max_input_chars: int          # only this much of the full text is sent to Haiku
    max_output_tokens: int
    max_cost_usd_per_run: float   # the run stops once this much has been spent
    prompt_version: str           # prompt file name in src/mir/prompts/, e.g. filter_v1


@dataclass(frozen=True)
class ExtraCompetitor:
    """A competitor added in config (not a search topic in the keyword workbook)."""
    id: str                      # e.g. CX-01; must not clash with workbook topic IDs
    label: str                   # shown as the sub category, e.g. 鳳凰通訊 Phoenix Contact
    aliases: tuple[str, ...]     # names matched in the title / first summary sentence


@dataclass(frozen=True)
class SummarizeSettings:
    max_input_chars: int
    max_output_tokens: int
    effort: str
    max_cost_usd_per_run: float
    prompt_version: str
    relevance_levels: tuple[str, ...]
    library: str
    subfolder_by_category: dict[str, str]   # workbook topic category -> SharePoint sub folder
    subfolder_notes: dict[str, str]         # workbook topic category -> note (e.g. 待確認 Q3)
    banned_reason_phrases: tuple[str, ...] = ()   # vague phrases not allowed in reader reasons (v3)
    extra_competitors: tuple[ExtraCompetitor, ...] = ()   # competitors added in config (Q4)
    extra_competitors_source: str = ""                    # who approved them and when
    # [full_report]: a summary written from the text of a saved PDF (full report B)
    max_report_chars: int = 300000            # only the first N characters of the PDF text are sent to the AI
    max_cost_usd_per_report: float = 0.5      # estimated input cost above this: the PDF is not read
    chars_per_token: float = 2.5              # for that estimate
    max_full_text_upgrades_per_run: int = 3   # summaries written again from a PDF that arrived after them
    max_full_text_tries: int = 2              # tries of one such rewrite before it is left alone
    identity_prompt_version: str = "report_identity_v1"   # the question whether a downloaded PDF is the report
    max_identity_checks_per_run: int = 40     # ... asked before the summaries of a run over everything that waits


# Is a downloaded PDF the report? Its words are compared with the words of the report's title (title_match.py).
# These defaults hold for a config/fullreport.toml without the key; the project's file lists the same words.
TITLE_STOP_WORDS = (       # say nothing about the subject: never compared
    "the", "and", "for", "with", "from", "new", "how", "why", "what", "your", "our", "its", "into", "are",
    "report", "reports", "white", "paper", "papers", "whitepaper", "whitepapers", "ebook", "book", "pdf",
    "download", "free", "full", "read", "報告", "白皮書", "電子書", "下載", "免費", "完整")
TITLE_GENERIC_WORDS = (    # stand in many titles: they count, but never alone (years are treated the same way)
    "state", "global", "world", "annual", "market", "markets", "industry", "industries", "technology",
    "technologies", "trend", "trends", "outlook", "survey", "study", "research", "analysis", "insight", "insights",
    "guide", "overview", "edition", "future", "year", "全球", "台灣", "市場", "產業", "趨勢", "年度", "展望", "調查",
    "研究", "分析", "指南", "最新", "發布")
OTHER_DOCUMENT_WORDS = (   # a file or link named like this is another document (unless the title has the word too)
    "terms", "general conditions", "conditions of sale", "privacy", "cookie", "cookies", "gdpr", "imprint", "eula",
    "license agreement", "code of conduct", "datasheet", "data sheet", "brochure", "catalog", "catalogue",
    "order form", "solution brief", "product brief", "executive summary", "infographic", "press release",
    "fact sheet", "platform overview", "product overview", "solution overview", "buyers guide", "buyer's guide",
    "selection guide", "solution guide", "previous edition", "agenda", "sample", "flyer", "press kit", "presskit", "case study", "table of contents",
    "條款", "隱私", "型錄", "樣本", "試閱", "目錄", "使用手冊", "產品手冊", "解決方案", "摘要版", "懶人包")
IGNORED_LINK_HOSTS = (     # share and follow buttons: never the way to a report (subdomains included)
    "facebook.com", "x.com", "twitter.com", "linkedin.com", "instagram.com", "youtube.com", "youtu.be",
    "pinterest.com", "reddit.com", "t.me", "wa.me", "line.me", "social-plugins.line.me", "threads.net", "tiktok.com")
TRACKER_MARKERS = ("munchkin", "pardot", "eloqua")     # markers of form_signals that only say who counts the visitors


@dataclass(frozen=True)
class FullReportSettings:
    """config/fullreport.toml: how the full-report step looks for a free PDF (fullreport.py, extract.py)."""
    max_connections_per_report: int               # page and file requests made for one report
    link_words: tuple[str, ...]                   # lower case; a link or button with one is a download candidate
    form_signals: dict[str, tuple[str, ...]]      # form service name -> markers looked for in the HTML (lower case)
    relevance_levels: tuple[str, ...]
    min_pdf_text_chars: int                       # a PDF with less text than this is not kept
    max_pdf_text_chars: int = 3_000_000           # ... nor one with more
    max_retries: int = 2                          # further tries after a failure that may go away by itself
    max_reports_per_run: int = 40                 # for one run of the pipeline (the command line has --limit)
    min_title_match_words: int = 2                # words of the title a PDF must have to be taken for the report
    title_stop_words: tuple[str, ...] = TITLE_STOP_WORDS           # lower case, like the next two
    title_generic_words: tuple[str, ...] = TITLE_GENERIC_WORDS
    other_document_words: tuple[str, ...] = OTHER_DOCUMENT_WORDS
    min_title_match_share: float = 0.6            # ... and this share of the title's subject words
    ignored_link_hosts: tuple[str, ...] = IGNORED_LINK_HOSTS
    tracker_markers: tuple[str, ...] = TRACKER_MARKERS


@dataclass(frozen=True)
class QualitySettings:
    title_similarity: float          # 0-1
    title_content_min: float         # 0-1, text overlap needed together with a similar title
    content_containment: float       # 0-1, share of one text found in the other
    reseller_domains: tuple[str, ...]
    reprint_domains: tuple[str, ...]
    insufficient_snippet_chars: int

    def is_reseller(self, domain: str | None) -> bool:
        return bool(domain) and domain_matches(domain, self.reseller_domains)

    def is_reprint(self, domain: str | None) -> bool:
        return bool(domain) and domain_matches(domain, self.reprint_domains)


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


def _pdf_pages(data: dict, path: Path) -> int:
    pages = _int(data, "max_pdf_pages", path)
    if pages < 1:
        raise SettingsError(f"{path.name}：max_pdf_pages 至少要 1")
    return pages


def _whole_number(data: dict, key: str, minimum: int, path: Path) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise SettingsError(f"{path.name}：{key} 必須是 {minimum} 以上的整數")
    return value


def _relevance_levels(data: dict, path: Path) -> tuple[str, ...]:
    levels = _str_list(data, "relevance_levels", path, allow_empty=False)
    bad = [x for x in levels if x not in ("高", "中", "低")]
    if bad:
        raise SettingsError(f"{path.name}：relevance_levels 只能是 高 / 中 / 低，不能是 {', '.join(bad)}")
    return levels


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
        max_pdf_pages=_pdf_pages(data, path),
        pdf_parse_timeout_seconds=_positive(data, "pdf_parse_timeout_seconds", path),
        pdf_max_decompressed_mb=_positive(data, "pdf_max_decompressed_mb", path),
        pdf_max_memory_mb=(_positive(data, "pdf_max_memory_mb", path)
                           if "pdf_max_memory_mb" in data else 1024.0),
        max_download_seconds=(_positive(data, "max_download_seconds", path)
                              if "max_download_seconds" in data else ExtractSettings.max_download_seconds),
    )


def load_filter_settings(path: str | Path = FILTER_SETTINGS_PATH) -> FilterSettings:
    path = Path(path)
    data = _read_toml(path)
    max_chars = _int(data, "max_input_chars", path)
    if max_chars < 500:
        raise SettingsError(f"{path.name}：max_input_chars 至少要 500")
    max_out = _int(data, "max_output_tokens", path)
    if max_out < 100:
        raise SettingsError(f"{path.name}：max_output_tokens 至少要 100")
    version = _text(data, "prompt_version", path)
    if not version.replace("_", "").isalnum():
        raise SettingsError(f"{path.name}：prompt_version 只能用英數字和底線（例：filter_v1）")
    return FilterSettings(
        max_input_chars=max_chars,
        max_output_tokens=max_out,
        max_cost_usd_per_run=_positive(data, "max_cost_usd_per_run", path),
        prompt_version=version,
    )


def _prompt_version(data: dict, path: Path) -> str:
    version = _text(data, "prompt_version", path)
    if not version.replace("_", "").isalnum():
        raise SettingsError(f"{path.name}：prompt_version 只能用英數字和底線（例：summarize_v1）")
    return version


def _str_table(data: dict, key: str, path: Path) -> dict[str, str]:
    table = data.get(key, {})
    if not isinstance(table, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.strip()
                                              for k, v in table.items()):
        raise SettingsError(f"{path.name}：[{key}] 每一行都要是「\"名稱\" = \"文字\"」")
    return {k.strip(): v.strip() for k, v in table.items()}


def _extra_competitors(data: dict, path: Path) -> tuple[ExtraCompetitor, ...]:
    items = data.get("extra_competitors", [])
    if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
        raise SettingsError(f"{path.name}：[[extra_competitors]] 每一筆都要有 id、label、aliases")
    out, seen = [], set()
    for x in items:
        cid, label = _text(x, "id", path), _text(x, "label", path)
        if cid in seen:
            raise SettingsError(f"{path.name}：extra_competitors 的 id「{cid}」重複")
        seen.add(cid)
        aliases = _str_list(x, "aliases", path, allow_empty=False)
        short = [a for a in aliases if len(a) < 2]
        if short:
            raise SettingsError(f"{path.name}：{cid} 的別名太短（至少 2 個字）：{', '.join(short)}")
        out.append(ExtraCompetitor(cid, label, aliases))
    return tuple(out)


def load_summarize_settings(path: str | Path = SUMMARIZE_SETTINGS_PATH) -> SummarizeSettings:
    path = Path(path)
    data = _read_toml(path)
    max_chars = _int(data, "max_input_chars", path)
    if max_chars < 1000:
        raise SettingsError(f"{path.name}：max_input_chars 至少要 1000")
    max_out = _int(data, "max_output_tokens", path)
    if max_out < 1000:
        raise SettingsError(f"{path.name}：max_output_tokens 至少要 1000")
    effort = _text(data, "effort", path)
    if effort not in EFFORT_LEVELS:
        raise SettingsError(f"{path.name}：effort 只能是 {' / '.join(EFFORT_LEVELS)}")
    levels = _relevance_levels(data, path)
    mapping = _str_table(data, "subfolder_by_category", path)
    if not mapping:
        raise SettingsError(f"{path.name}：缺少 [subfolder_by_category]")
    wrong = [v for v in mapping.values() if v not in SHAREPOINT_SUBFOLDERS]
    if wrong:
        raise SettingsError(f"{path.name}：子資料夾只能是 {' / '.join(SHAREPOINT_SUBFOLDERS)}，"
                            f"不能是 {', '.join(wrong)}")
    return SummarizeSettings(
        max_input_chars=max_chars,
        max_output_tokens=max_out,
        effort=effort,
        max_cost_usd_per_run=_positive(data, "max_cost_usd_per_run", path),
        prompt_version=_prompt_version(data, path),
        relevance_levels=levels,
        library=_text(data, "library", path),
        subfolder_by_category=mapping,
        subfolder_notes=_str_table(data, "subfolder_notes", path),
        banned_reason_phrases=_str_list(data, "banned_reason_phrases", path, allow_empty=False),
        extra_competitors=_extra_competitors(data, path),
        extra_competitors_source=str(data.get("extra_competitors_source", "")).strip(),
        **_full_report_limits(data, path),
    )


def _full_report_limits(data: dict, path: Path) -> dict:
    """The [full_report] table of config/summarize.toml. A key that is not there keeps its default."""
    table = data.get("full_report", {})
    if not isinstance(table, dict):
        raise SettingsError(f"{path.name}：[full_report] 必須是一個區段")
    limits: dict = {}
    if "max_report_chars" in table:
        limits["max_report_chars"] = _whole_number(table, "max_report_chars", 1, path)
    for key, minimum in (("max_full_text_upgrades_per_run", 0), ("max_full_text_tries", 1),
                         ("max_identity_checks_per_run", 0)):
        if key in table:
            limits[key] = _whole_number(table, key, minimum, path)
    if "identity_prompt_version" in table:
        limits["identity_prompt_version"] = _prompt_version({"prompt_version": table["identity_prompt_version"]}, path)
    for key in ("max_cost_usd_per_report", "chars_per_token"):
        if key in table:
            limits[key] = _positive(table, key, path)
    return limits


def load_fullreport_settings(path: str | Path = FULLREPORT_SETTINGS_PATH) -> FullReportSettings:
    path = Path(path)
    data = _read_toml(path)
    table = data.get("form_signals")
    if not isinstance(table, dict):
        raise SettingsError(f"{path.name}：缺少 [form_signals] 區段")
    signals = {}
    for name, markers in table.items():
        if not isinstance(markers, list) or not all(isinstance(m, str) for m in markers):
            raise SettingsError(f"{path.name}：[form_signals] 的「{name}」必須是文字清單")
        signals[name.strip()] = tuple(m.strip().lower() for m in markers if m.strip())
    return FullReportSettings(
        max_connections_per_report=_whole_number(data, "max_connections_per_report", 1, path),
        link_words=tuple(w.lower() for w in _str_list(data, "link_words", path, allow_empty=False)),
        form_signals=signals,
        relevance_levels=_relevance_levels(data, path),
        min_pdf_text_chars=_whole_number(data, "min_pdf_text_chars", 1, path),
        **_newer_fullreport_keys(data, path),
    )


def _newer_fullreport_keys(data: dict, path: Path) -> dict:
    """Keys added to config/fullreport.toml later. One that is not there keeps its default, so an older file loads."""
    minimums = {"max_pdf_text_chars": 1, "max_retries": 0, "max_reports_per_run": 1, "min_title_match_words": 1}
    found: dict = {key: _whole_number(data, key, minimum, path) for key, minimum in minimums.items() if key in data}
    for key in ("title_stop_words", "title_generic_words", "other_document_words", "tracker_markers"):
        if key in data:
            found[key] = tuple(word.lower() for word in _str_list(data, key, path, allow_empty=True))
    if "ignored_link_hosts" in data:
        found["ignored_link_hosts"] = _domain_list(data, "ignored_link_hosts", path)
    if "min_title_match_share" in data:
        found["min_title_match_share"] = _positive(data, "min_title_match_share", path)
        if found["min_title_match_share"] > 1:
            raise SettingsError(f"{path.name}：min_title_match_share 不能大於 1")
    return found


def _ratio(data: dict, key: str, path: Path) -> float:
    value = _positive(data, key, path)
    if value > 1:
        raise SettingsError(f"{path.name}：{key} 必須介於 0 到 1")
    return value


def load_quality_settings(path: str | Path = QUALITY_SETTINGS_PATH) -> QualitySettings:
    path = Path(path)
    data = _read_toml(path)
    return QualitySettings(
        title_similarity=_ratio(data, "title_similarity", path),
        title_content_min=_ratio(data, "title_content_min", path),
        content_containment=_ratio(data, "content_containment", path),
        reseller_domains=_domain_list(data, "reseller_domains", path),
        reprint_domains=_domain_list(data, "reprint_domains", path),
        insufficient_snippet_chars=_int(data, "insufficient_snippet_chars", path),
    )


# ---------- English version of a summary (summarize_en.py) ----------

@dataclass(frozen=True)
class EnglishSettings:
    prompt_version: str          # summarize_en_v1 -> summarize_en_v1.md, _input.md, _retry.md
    effort: str
    max_output_tokens: int
    max_cost_usd_per_day: float  # all English versions together, over the last 24 hours


def load_english_settings(path: str | Path = SUMMARIZE_SETTINGS_PATH) -> EnglishSettings:
    """The [english] table of config/summarize.toml."""
    path = Path(path)
    data = _read_toml(path).get("english")
    if not isinstance(data, dict):
        raise SettingsError(f"{path.name}：缺少 [english]")
    effort = _text(data, "effort", path)
    if effort not in EFFORT_LEVELS:
        raise SettingsError(f"{path.name}：[english] effort 只能是 {' / '.join(EFFORT_LEVELS)}")
    max_out = _int(data, "max_output_tokens", path)
    if max_out < 1000:
        raise SettingsError(f"{path.name}：[english] max_output_tokens 至少要 1000")
    return EnglishSettings(prompt_version=_prompt_version(data, path), effort=effort,
                           max_output_tokens=max_out,
                           max_cost_usd_per_day=_positive(data, "max_cost_usd_per_day", path))


# ---------- newsletter (newsletter.py, s22) ----------

@dataclass(frozen=True)
class NewsletterSettings:
    prompts: dict[str, str]          # reader (業務 / 研發 / PM / 主管) -> system prompt file name
    input_prompt: str                # shared input template file name
    retry_prompt: str                # rewrite prompt file name
    effort: str
    max_output_tokens: int
    max_reports_per_reader: int
    max_cost_usd_per_day: float      # all newsletters together, over the last 24 hours
    highlights_min: int
    highlights_max: int
    why_target_chars: int            # length the prompt asks the AI for
    summary_target_chars: int
    why_max_chars: int               # length the check allows before a rewrite / 需人工確認
    summary_max_chars: int


def _file_name(value: object, label: str, path: Path) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{path.name}：{label} 不能是空的")
    value = value.strip()
    if not value.replace("_", "").isalnum() or not value.isascii():
        raise SettingsError(f"{path.name}：{label} 只能用英數字和底線（例：newsletter_rd_v1）")
    return value


def _at_least(data: dict, key: str, minimum: int, path: Path) -> int:
    value = _int(data, key, path)
    if value < minimum:
        raise SettingsError(f"{path.name}：{key} 至少要 {minimum}")
    return value


def load_newsletter_settings(path: str | Path = NEWSLETTER_SETTINGS_PATH) -> NewsletterSettings:
    path = Path(path)
    data = _read_toml(path)
    table = data.get("prompts")
    if not isinstance(table, dict):
        raise SettingsError(f"{path.name}：缺少 [prompts]")
    unknown = [k for k in table if k not in NEWSLETTER_READERS]
    if unknown:
        raise SettingsError(f"{path.name}：[prompts] 裡的「{unknown[0]}」不是讀者（{'、'.join(NEWSLETTER_READERS)}）")
    prompts = {}
    for reader in NEWSLETTER_READERS:
        if reader not in table:
            raise SettingsError(f"{path.name}：[prompts] 缺少「{reader}」")
        prompts[reader] = _file_name(table[reader], f"[prompts] {reader}", path)
    effort = _text(data, "effort", path)
    if effort not in EFFORT_LEVELS:
        raise SettingsError(f"{path.name}：effort 只能是 {' / '.join(EFFORT_LEVELS)}")
    highlights_min = _at_least(data, "highlights_min", 1, path)
    highlights_max = _at_least(data, "highlights_max", 1, path)
    if highlights_min > highlights_max:
        raise SettingsError(f"{path.name}：highlights_min 不能大於 highlights_max")
    lengths = {key: _at_least(data, key, 1, path) for key in (
        "why_target_chars", "summary_target_chars", "why_max_chars", "summary_max_chars")}
    for name in ("why", "summary"):
        if lengths[f"{name}_target_chars"] > lengths[f"{name}_max_chars"]:
            raise SettingsError(f"{path.name}：{name}_target_chars 不能大於 {name}_max_chars")
    return NewsletterSettings(
        prompts=prompts,
        input_prompt=_file_name(data.get("input_prompt"), "input_prompt", path),
        retry_prompt=_file_name(data.get("retry_prompt"), "retry_prompt", path),
        effort=effort,
        max_output_tokens=_at_least(data, "max_output_tokens", 1000, path),
        max_reports_per_reader=_at_least(data, "max_reports_per_reader", 1, path),
        max_cost_usd_per_day=_positive(data, "max_cost_usd_per_day", path),
        highlights_min=highlights_min,
        highlights_max=highlights_max,
        why_target_chars=lengths["why_target_chars"],
        summary_target_chars=lengths["summary_target_chars"],
        why_max_chars=lengths["why_max_chars"],
        summary_max_chars=lengths["summary_max_chars"],
    )


# ---------- schedule and monthly AI budget (s23) ----------

SCHEDULE_SETTINGS_PATH = PROJECT_ROOT / "config" / "schedule.toml"
PRIORITIES = ("P1", "P2", "P3")


@dataclass(frozen=True)
class ScheduleSettings:
    timezone: str                       # schedule times are read in this zone, e.g. Asia/Taipei
    enabled: bool                       # default for the settings page; the page can override it
    weekday: int                        # 0 = Monday ... 6 = Sunday
    hour: int
    minute: int
    monthly_ai_budget_usd: float        # all AI calls together, from the 1st of the month (Taiwan time)
    max_searches_per_run: int           # Tavily searches in one scheduled run
    max_cost_usd_per_run: float         # AI cost in one scheduled run
    default_enabled_priorities: tuple[str, ...]   # topics of these priorities are on until the page says otherwise
    max_extract_retries: int            # retries after the first failed fetch (retryable failures only)
    check_interval_seconds: int         # how often the server looks at the clock


def _bool(data: dict, key: str, path: Path) -> bool:
    value = data.get(key)
    if not isinstance(value, bool):
        raise SettingsError(f"{path.name}：{key} 必須是 true 或 false")
    return value


def _in_range(data: dict, key: str, low: int, high: int, path: Path) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise SettingsError(f"{path.name}：{key} 必須是 {low} 到 {high} 的整數")
    return value


def _non_negative(data: dict, key: str, path: Path) -> float:
    value = data.get(key)
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
        raise SettingsError(f"{path.name}：{key} 必須是 0 以上的數字")
    return float(value)


def load_schedule_settings(path: str | Path = SCHEDULE_SETTINGS_PATH) -> ScheduleSettings:
    path = Path(path)
    data = _read_toml(path)
    timezone = _text(data, "timezone", path)
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise SettingsError(f"{path.name}：timezone 的「{timezone}」不是時區名稱（例：Asia/Taipei）") from exc
    priorities = _str_list(data, "default_enabled_priorities", path, allow_empty=True)
    unknown = [p for p in priorities if p not in PRIORITIES]
    if unknown:
        raise SettingsError(f"{path.name}：default_enabled_priorities 裡的「{unknown[0]}」不是優先級"
                            f"（{'、'.join(PRIORITIES)}）")
    return ScheduleSettings(
        timezone=timezone,
        enabled=_bool(data, "enabled", path),
        weekday=_in_range(data, "weekday", 0, 6, path),
        hour=_in_range(data, "hour", 0, 23, path),
        minute=_in_range(data, "minute", 0, 59, path),
        monthly_ai_budget_usd=_non_negative(data, "monthly_ai_budget_usd", path),
        max_searches_per_run=_at_least(data, "max_searches_per_run", 1, path),
        max_cost_usd_per_run=_positive(data, "max_cost_usd_per_run", path),
        default_enabled_priorities=priorities,
        max_extract_retries=_int(data, "max_extract_retries", path),
        check_interval_seconds=_at_least(data, "check_interval_seconds", 1, path),
    )
