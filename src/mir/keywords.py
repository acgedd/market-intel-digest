"""Load the MIR keyword workbook.

Reads three sheets from data/MIR_報告關鍵字清單_v1.xlsx:
- 關鍵字清單   -> Topic (only rows where 啟用 = Y)
- 產品線錨點   -> ProductLine
- 排除與消歧   -> ExclusionRule

Columns are looked up by header name, not position, so column order in the
workbook can change. Any structural problem raises KeywordFileError with the
sheet and row number; nothing is skipped silently.

The server never gets the workbook. The bundle script turns it into data/keywords.json (enabled topics,
product line anchors, exclusion rules and query rules; no notes, no disabled topics). `MIR_KEYWORDS` points
the pipeline at that file: see load_pipeline_keywords().

Run `python -m mir.keywords [path]` to print topic counts per priority.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = PROJECT_ROOT / "data" / "MIR_報告關鍵字清單_v1.xlsx"
KEYWORDS_JSON_ENV = "MIR_KEYWORDS"          # path of data/keywords.json (the server has no workbook)
KEYWORDS_JSON_VERSION = 1

SHEET_TOPICS = "關鍵字清單"
SHEET_PRODUCT_LINES = "產品線錨點"
SHEET_EXCLUSIONS = "排除與消歧"
SHEET_QUERY_RULES = "查詢組合規則"

VALID_PRIORITIES = ("P1", "P2", "P3")

# Header names in the workbook -> attribute names in code.
TOPIC_COLUMNS = {
    "ID": "id",
    "主分類": "category",
    "SharePoint 子分類": "subcategory",
    "主題 (EN)": "topic_en",
    "主題 (繁中)": "topic_zh",
    "英文關鍵字 / 同義詞": "keywords_en",
    "中文關鍵字 / 同義詞": "keywords_zh",
    "優先級": "priority",
    "相關產品線": "product_lines",
    "參考讀者": "readers",
    "備註": "note",
    "啟用": "enabled",
}
PRODUCT_LINE_COLUMNS = {
    "代碼": "code",
    "產品線 (繁中)": "name_zh",
    "Product Line (EN)": "name_en",
    "英文錨點關鍵字": "anchors_en",
    "中文錨點關鍵字": "anchors_zh",
}
EXCLUSION_COLUMNS = {
    "類型": "kind",
    "詞彙 / 項目": "terms",
    "處理規則": "rule",
}
QUERY_RULE_COLUMNS = {
    "範圍": "scope",
    "建議規則": "rule",
}

# Topic category (關鍵字清單.主分類) -> query rule scope (查詢組合規則.範圍)
CATEGORY_TO_SCOPE = {
    "Key Competitor": "競品動態",
    "Industry Event": "產業展會",
    "Market Trend": "市場趨勢",
    "Technology": "技術",
}
SCOPE_DATE = "日期"
SCOPE_REPORT_TYPE = "報告型態"
DEFAULT_DATE_WINDOW_MONTHS = 12

_CJK = re.compile(r"[㐀-鿿]")


def is_chinese(text: str) -> bool:
    return bool(_CJK.search(text))


class KeywordFileError(ValueError):
    """The keyword workbook is missing a sheet, a column, or has a bad row."""


@dataclass(frozen=True)
class Topic:
    id: str
    category: str
    subcategory: str
    topic_en: str
    topic_zh: str
    keywords_en: tuple[str, ...]
    keywords_zh: tuple[str, ...]
    priority: str
    product_lines: tuple[str, ...]
    readers: tuple[str, ...]
    note: str


@dataclass(frozen=True)
class ProductLine:
    code: str
    name_zh: str
    name_en: str
    anchors_en: tuple[str, ...]
    anchors_zh: tuple[str, ...]


@dataclass(frozen=True)
class ExclusionRule:
    kind: str  # 消歧 (disambiguation), 排除 (exclude), 提示 (hint)
    terms: tuple[str, ...]
    rule: str


@dataclass(frozen=True)
class QueryRule:
    scope: str
    rule: str

    @property
    def modifiers(self) -> tuple[str, ...]:
        """Terms inside the first (...) of the rule, split on |."""
        m = re.search(r"\(([^()]*)\)", self.rule)
        return _split(m.group(1), "|") if m else ()

    @property
    def listed_terms(self) -> tuple[str, ...]:
        """Terms written as a list sentence, e.g. "優先保留：A、B、C；其餘...".

        Uses (...) if present; otherwise the text after the first colon up to
        the first semicolon, split on 、 , ， or |.
        """
        if self.modifiers:
            return self.modifiers
        text = re.split(r"[：:]", self.rule, maxsplit=1)[-1]
        text = re.split(r"[；;。]", text, maxsplit=1)[0]
        return tuple(dict.fromkeys(
            t.strip().removesuffix("等").strip()
            for t in re.split(r"[、,，|]", text) if t.strip()
        ))


@dataclass
class KeywordConfig:
    topics: list[Topic]
    product_lines: list[ProductLine]
    exclusions: list[ExclusionRule]
    query_rules: list[QueryRule] = field(default_factory=list)
    disabled_count: int = 0
    source: Path | None = field(default=None)

    def topics_by_priority(self, priority: str) -> list[Topic]:
        return [t for t in self.topics if t.priority == priority]

    def rule_for(self, scope: str) -> QueryRule | None:
        return next((r for r in self.query_rules if r.scope == scope), None)

    def modifiers_for(self, topic: Topic) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """(English modifiers, Chinese modifiers) for the topic's category."""
        scope = CATEGORY_TO_SCOPE.get(topic.category)
        rule = self.rule_for(scope) if scope else None
        if rule is None:
            return (), ()
        mods = rule.modifiers
        return (tuple(m for m in mods if not is_chinese(m)),
                tuple(m for m in mods if is_chinese(m)))

    def report_terms(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """(English, Chinese) report-type terms from the 報告型態 rule; empty if missing."""
        rule = self.rule_for(SCOPE_REPORT_TYPE)
        terms = rule.listed_terms if rule else ()
        return (tuple(t for t in terms if not is_chinese(t)),
                tuple(t for t in terms if is_chinese(t)))

    def date_window_months(self) -> int:
        """From the 日期 rule ("過去 12 個月"); falls back to 12."""
        rule = self.rule_for(SCOPE_DATE)
        m = re.search(r"(\d+)\s*個月", rule.rule) if rule else None
        return int(m.group(1)) if m else DEFAULT_DATE_WINDOW_MONTHS

    def priority_counts(self) -> dict[str, int]:
        counts = Counter(t.priority for t in self.topics)
        return {p: counts.get(p, 0) for p in VALID_PRIORITIES}


# ---------- helpers ----------

def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _split(value: Any, sep: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in _text(value).split(sep) if part.strip())


def _read_sheet(wb, sheet_name: str, columns: dict[str, str]) -> list[tuple[int, dict[str, Any]]]:
    """Return (excel_row_number, {attr: value}) for every non-blank data row."""
    if sheet_name not in wb.sheetnames:
        raise KeywordFileError(f"找不到工作表「{sheet_name}」。現有工作表：{wb.sheetnames}")
    rows = wb[sheet_name].iter_rows(values_only=True)
    try:
        header = [_text(h) for h in next(rows)]
    except StopIteration:
        raise KeywordFileError(f"工作表「{sheet_name}」是空的") from None

    missing = [name for name in columns if name not in header]
    if missing:
        raise KeywordFileError(f"工作表「{sheet_name}」缺少欄位：{missing}")
    index = {attr: header.index(name) for name, attr in columns.items()}

    result = []
    for row_no, row in enumerate(rows, start=2):
        if all(_text(v) == "" for v in row):
            continue  # fully blank row
        values = {attr: (row[i] if i < len(row) else None) for attr, i in index.items()}
        result.append((row_no, values))
    return result


# ---------- sheet parsers ----------

def _parse_topics(wb) -> tuple[list[Topic], int]:
    topics: list[Topic] = []
    seen_ids: set[str] = set()
    disabled = 0
    for row_no, v in _read_sheet(wb, SHEET_TOPICS, TOPIC_COLUMNS):
        where = f"「{SHEET_TOPICS}」第 {row_no} 列"
        topic_id = _text(v["id"])
        if not topic_id:
            raise KeywordFileError(f"{where}：ID 是空的")
        if topic_id in seen_ids:
            raise KeywordFileError(f"{where}：ID {topic_id} 重複")
        seen_ids.add(topic_id)

        enabled = _text(v["enabled"]).upper()
        if enabled not in ("Y", "N", ""):
            raise KeywordFileError(f"{where}：啟用欄位必須是 Y 或 N，目前是「{v['enabled']}」")
        if enabled != "Y":
            disabled += 1
            continue

        priority = _text(v["priority"]).upper()
        if priority not in VALID_PRIORITIES:
            raise KeywordFileError(f"{where}（{topic_id}）：優先級必須是 P1/P2/P3，目前是「{v['priority']}」")

        keywords_en = _split(v["keywords_en"], "|")
        keywords_zh = _split(v["keywords_zh"], "|")
        if not keywords_en and not keywords_zh:
            raise KeywordFileError(f"{where}（{topic_id}）：沒有任何關鍵字")

        topics.append(Topic(
            id=topic_id,
            category=_text(v["category"]),
            subcategory=_text(v["subcategory"]),
            topic_en=_text(v["topic_en"]),
            topic_zh=_text(v["topic_zh"]),
            keywords_en=keywords_en,
            keywords_zh=keywords_zh,
            priority=priority,
            product_lines=_split(v["product_lines"], ";"),
            readers=_split(v["readers"], ";"),
            note=_text(v["note"]),
        ))
    return topics, disabled


def _parse_product_lines(wb) -> list[ProductLine]:
    lines: list[ProductLine] = []
    seen: set[str] = set()
    for row_no, v in _read_sheet(wb, SHEET_PRODUCT_LINES, PRODUCT_LINE_COLUMNS):
        code = _text(v["code"]).upper()
        if not code:
            raise KeywordFileError(f"「{SHEET_PRODUCT_LINES}」第 {row_no} 列：代碼是空的")
        if code in seen:
            raise KeywordFileError(f"「{SHEET_PRODUCT_LINES}」第 {row_no} 列：代碼 {code} 重複")
        seen.add(code)
        lines.append(ProductLine(
            code=code,
            name_zh=_text(v["name_zh"]),
            name_en=_text(v["name_en"]),
            anchors_en=_split(v["anchors_en"], "|"),
            anchors_zh=_split(v["anchors_zh"], "|"),
        ))
    return lines


def _parse_exclusions(wb) -> list[ExclusionRule]:
    rules: list[ExclusionRule] = []
    for row_no, v in _read_sheet(wb, SHEET_EXCLUSIONS, EXCLUSION_COLUMNS):
        kind = _text(v["kind"])
        terms = _split(v["terms"], ";")
        if not kind or not terms:
            raise KeywordFileError(f"「{SHEET_EXCLUSIONS}」第 {row_no} 列：類型或詞彙是空的")
        rules.append(ExclusionRule(kind=kind, terms=terms, rule=_text(v["rule"])))
    return rules


def _parse_query_rules(wb) -> list[QueryRule]:
    rules: list[QueryRule] = []
    for row_no, v in _read_sheet(wb, SHEET_QUERY_RULES, QUERY_RULE_COLUMNS):
        scope, rule = _text(v["scope"]), _text(v["rule"])
        if not scope or not rule:
            raise KeywordFileError(f"「{SHEET_QUERY_RULES}」第 {row_no} 列：範圍或規則是空的")
        rules.append(QueryRule(scope=scope, rule=rule))
    for scope in CATEGORY_TO_SCOPE.values():
        if not any(r.scope == scope for r in rules):
            raise KeywordFileError(f"「{SHEET_QUERY_RULES}」缺少範圍「{scope}」")
    return rules


# ---------- public API ----------

def load_keyword_config(path: str | Path = DEFAULT_PATH) -> KeywordConfig:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"找不到關鍵字清單：{path}")
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        topics, disabled = _parse_topics(wb)
        product_lines = _parse_product_lines(wb)
        exclusions = _parse_exclusions(wb)
        query_rules = _parse_query_rules(wb)
    finally:
        wb.close()

    known_codes = {pl.code for pl in product_lines}
    for t in topics:
        unknown = [c for c in t.product_lines if c not in known_codes]
        if unknown:
            raise KeywordFileError(f"主題 {t.id} 的相關產品線 {unknown} 不在「{SHEET_PRODUCT_LINES}」裡")

    return KeywordConfig(
        topics=topics,
        product_lines=product_lines,
        exclusions=exclusions,
        query_rules=query_rules,
        disabled_count=disabled,
        source=path,
    )


# ---------- JSON form (the file the server reads) ----------

TOPIC_JSON_FIELDS = ("id", "category", "subcategory", "topic_en", "topic_zh", "keywords_en", "keywords_zh",
                     "priority", "product_lines", "readers", "note")
TOPIC_JSON_LISTS = ("keywords_en", "keywords_zh", "product_lines", "readers")
PRODUCT_LINE_JSON_FIELDS = ("code", "name_zh", "name_en", "anchors_en", "anchors_zh")
EXCLUSION_JSON_FIELDS = ("kind", "terms", "rule")
QUERY_RULE_JSON_FIELDS = ("scope", "rule")
JSON_SECTIONS = ("topics", "product_lines", "exclusions", "query_rules")


def keyword_config_to_dict(config: KeywordConfig) -> dict:
    """The JSON form of `config`. Notes are never written (note is always ""); `source` is not written."""
    return {
        "version": KEYWORDS_JSON_VERSION,
        "topics": [{
            "id": t.id, "category": t.category, "subcategory": t.subcategory,
            "topic_en": t.topic_en, "topic_zh": t.topic_zh,
            "keywords_en": list(t.keywords_en), "keywords_zh": list(t.keywords_zh),
            "priority": t.priority, "product_lines": list(t.product_lines), "readers": list(t.readers),
            "note": "",
        } for t in config.topics],
        "product_lines": [{
            "code": p.code, "name_zh": p.name_zh, "name_en": p.name_en,
            "anchors_en": list(p.anchors_en), "anchors_zh": list(p.anchors_zh),
        } for p in config.product_lines],
        "exclusions": [{"kind": e.kind, "terms": list(e.terms), "rule": e.rule} for e in config.exclusions],
        "query_rules": [{"scope": r.scope, "rule": r.rule} for r in config.query_rules],
        "disabled_count": config.disabled_count,
    }


def _json_rows(data: dict, section: str) -> list:
    rows = data[section]
    if not isinstance(rows, list):
        raise KeywordFileError(f"「{section}」要是清單")
    return rows


def _json_row(row: Any, section: str, number: int, fields: tuple[str, ...],
              lists: tuple[str, ...] = ()) -> dict:
    """Check one row: exactly the expected fields, text where text is expected, lists of text where lists are.
    Messages name the section and the row number, never the content."""
    where = f"「{section}」第 {number} 筆"
    if not isinstance(row, dict) or set(row) != set(fields):
        raise KeywordFileError(f"{where}：欄位要剛好是 {'、'.join(fields)}")
    for name in fields:
        value = row[name]
        if name in lists:
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise KeywordFileError(f"{where}：{name} 要是文字清單")
        elif not isinstance(value, str):
            raise KeywordFileError(f"{where}：{name} 要是文字")
    return row


def keyword_config_from_dict(data: dict) -> KeywordConfig:
    """Build a KeywordConfig from the JSON form. A wrong shape raises KeywordFileError; the message names
    the section and row, and never quotes what the file holds."""
    if not isinstance(data, dict):
        raise KeywordFileError("內容要是物件")
    if data.get("version") != KEYWORDS_JSON_VERSION:
        raise KeywordFileError(f"version 要是 {KEYWORDS_JSON_VERSION}")
    for section in JSON_SECTIONS:
        if section not in data:
            raise KeywordFileError(f"缺少「{section}」")
    disabled = data.get("disabled_count", 0)
    if not isinstance(disabled, int) or isinstance(disabled, bool) or disabled < 0:
        raise KeywordFileError("disabled_count 要是 0 以上的整數")

    lines: list[ProductLine] = []
    for number, raw in enumerate(_json_rows(data, "product_lines"), 1):
        row = _json_row(raw, "product_lines", number, PRODUCT_LINE_JSON_FIELDS, ("anchors_en", "anchors_zh"))
        if not row["code"].strip():
            raise KeywordFileError(f"「product_lines」第 {number} 筆：code 是空的")
        lines.append(ProductLine(code=row["code"], name_zh=row["name_zh"], name_en=row["name_en"],
                                 anchors_en=tuple(row["anchors_en"]), anchors_zh=tuple(row["anchors_zh"])))
    codes = [p.code for p in lines]
    if len(set(codes)) != len(codes):
        raise KeywordFileError("「product_lines」有重複的 code")

    topics: list[Topic] = []
    seen: set[str] = set()
    for number, raw in enumerate(_json_rows(data, "topics"), 1):
        row = _json_row(raw, "topics", number, TOPIC_JSON_FIELDS, TOPIC_JSON_LISTS)
        where = f"「topics」第 {number} 筆"
        if not row["id"].strip():
            raise KeywordFileError(f"{where}：id 是空的")
        if row["id"] in seen:
            raise KeywordFileError(f"{where}：id 重複")
        seen.add(row["id"])
        if row["priority"] not in VALID_PRIORITIES:
            raise KeywordFileError(f"{where}：priority 必須是 P1/P2/P3")
        if not row["keywords_en"] and not row["keywords_zh"]:
            raise KeywordFileError(f"{where}：沒有任何關鍵字")
        if any(code not in codes for code in row["product_lines"]):
            raise KeywordFileError(f"{where}：product_lines 有不在「product_lines」裡的 code")
        topics.append(Topic(
            id=row["id"], category=row["category"], subcategory=row["subcategory"],
            topic_en=row["topic_en"], topic_zh=row["topic_zh"],
            keywords_en=tuple(row["keywords_en"]), keywords_zh=tuple(row["keywords_zh"]),
            priority=row["priority"], product_lines=tuple(row["product_lines"]),
            readers=tuple(row["readers"]), note=row["note"]))
    if not topics:
        raise KeywordFileError("「topics」至少要有一個主題")

    exclusions: list[ExclusionRule] = []
    for number, raw in enumerate(_json_rows(data, "exclusions"), 1):
        row = _json_row(raw, "exclusions", number, EXCLUSION_JSON_FIELDS, ("terms",))
        if not row["kind"].strip() or not row["terms"]:
            raise KeywordFileError(f"「exclusions」第 {number} 筆：kind 或 terms 是空的")
        exclusions.append(ExclusionRule(kind=row["kind"], terms=tuple(row["terms"]), rule=row["rule"]))

    rules: list[QueryRule] = []
    for number, raw in enumerate(_json_rows(data, "query_rules"), 1):
        row = _json_row(raw, "query_rules", number, QUERY_RULE_JSON_FIELDS)
        if not row["scope"].strip() or not row["rule"].strip():
            raise KeywordFileError(f"「query_rules」第 {number} 筆：scope 或 rule 是空的")
        rules.append(QueryRule(scope=row["scope"], rule=row["rule"]))
    if any(not any(r.scope == scope for r in rules) for scope in CATEGORY_TO_SCOPE.values()):
        raise KeywordFileError("「query_rules」缺少某個主分類要用的範圍")

    return KeywordConfig(topics=topics, product_lines=lines, exclusions=exclusions, query_rules=rules,
                         disabled_count=disabled)


def parse_keyword_json(data: bytes) -> KeywordConfig:
    """KeywordConfig from the content of a keywords.json. Messages never quote the content."""
    try:
        raw = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise KeywordFileError("不是 UTF-8 的 JSON") from None
    return keyword_config_from_dict(raw)


def write_keyword_json(config: KeywordConfig, path: Path) -> None:
    """Write `config` as the server's keywords.json, then read it back and compare. If anything is wrong
    the file is removed and KeywordFileError is raised: a file that would not load is never left behind."""
    if not config.topics:
        raise KeywordFileError("沒有任何啟用的主題")
    path = Path(path)
    data = (json.dumps(keyword_config_to_dict(config), ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    try:
        back = load_keyword_json(path)
        same = (back.topics == [replace(t, note="") for t in config.topics]
                and back.product_lines == config.product_lines and back.exclusions == config.exclusions
                and back.query_rules == config.query_rules)
        if not same:
            raise KeywordFileError("寫出後讀回來的內容和原本不一樣")
    except KeywordFileError:
        path.unlink(missing_ok=True)
        raise


def load_keyword_json(path: str | Path) -> KeywordConfig:
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise KeywordFileError(f"讀不到關鍵字 JSON（{type(exc).__name__}）：{path}") from exc
    try:
        config = parse_keyword_json(data)
    except KeywordFileError as exc:
        raise KeywordFileError(f"關鍵字 JSON 不能用：{exc}：{path}") from None
    config.source = path
    return config


def load_pipeline_keywords() -> KeywordConfig:
    """What the pipeline reads: the JSON named by MIR_KEYWORDS when it is set (the server), else the
    workbook at DEFAULT_PATH (the user's PC). "~" and relative paths work like MIR_TOPIC_NAMES: a relative
    path is relative to the project root, not the current folder. A wrong file raises, it is never skipped."""
    raw = (os.environ.get(KEYWORDS_JSON_ENV) or "").strip()
    if raw:
        path = Path(raw).expanduser()
        return load_keyword_json(path if path.is_absolute() else PROJECT_ROOT / path)
    return load_keyword_config(DEFAULT_PATH)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows console defaults to cp950
        sys.stderr.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    path = Path(argv[0]) if argv else DEFAULT_PATH
    try:
        config = load_keyword_config(path)
    except (FileNotFoundError, KeywordFileError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1

    print(f"來源：{config.source.name}")
    print(f"啟用主題：{len(config.topics)}（停用 {config.disabled_count}）")
    for priority, count in config.priority_counts().items():
        print(f"  {priority}: {count}")
    print(f"產品線錨點：{len(config.product_lines)}")
    print(f"排除與消歧規則：{len(config.exclusions)}")
    print(f"查詢組合規則：{len(config.query_rules)}（日期範圍 {config.date_window_months()} 個月）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
