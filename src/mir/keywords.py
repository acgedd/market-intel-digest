"""Load the MIR keyword workbook.

Reads three sheets from data/MIR_報告關鍵字清單_v1.xlsx:
- 關鍵字清單   -> Topic (only rows where 啟用 = Y)
- 產品線錨點   -> ProductLine
- 排除與消歧   -> ExclusionRule

Columns are looked up by header name, not position, so column order in the
workbook can change. Any structural problem raises KeywordFileError with the
sheet and row number; nothing is skipped silently.

Run `python -m mir.keywords [path]` to print topic counts per priority.
"""

from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = PROJECT_ROOT / "data" / "MIR_報告關鍵字清單_v1.xlsx"

SHEET_TOPICS = "關鍵字清單"
SHEET_PRODUCT_LINES = "產品線錨點"
SHEET_EXCLUSIONS = "排除與消歧"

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


@dataclass
class KeywordConfig:
    topics: list[Topic]
    product_lines: list[ProductLine]
    exclusions: list[ExclusionRule]
    disabled_count: int = 0
    source: Path | None = field(default=None)

    def topics_by_priority(self, priority: str) -> list[Topic]:
        return [t for t in self.topics if t.priority == priority]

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
        disabled_count=disabled,
        source=path,
    )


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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
