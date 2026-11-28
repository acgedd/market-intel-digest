"""A keyword workbook in which every cell that may be free text holds a marker string.

Used by tests/test_topic_names.py and scripts/verify_deploy_bundle.py to prove that only the topic ID and
the Chinese topic name leave the workbook. The marker must be upper case (product line codes are
upper-cased by the loader). Priority and 啟用 cannot hold it: the loader only accepts P1/P2/P3 and Y/N.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook

from mir import keywords


def make_marker_workbook(path: Path, marker: str, topics: dict[str, str]) -> Path:
    """`topics` is {topic ID: Chinese name} of the enabled topics. One disabled topic is added, with the
    marker as its ID and name: neither may appear in anything that is shipped."""
    assert marker == marker.upper()

    def topic_row(topic_id: str, name_zh: str, enabled: str) -> list[str]:
        values = {"id": topic_id, "category": marker, "subcategory": marker, "topic_en": marker,
                  "topic_zh": name_zh, "keywords_en": f"{marker} one | {marker} two", "keywords_zh": marker,
                  "priority": "P1", "product_lines": marker, "readers": marker, "note": marker,
                  "enabled": enabled}
        return [values[attr] for attr in keywords.TOPIC_COLUMNS.values()] + [marker]

    scopes = [*keywords.CATEGORY_TO_SCOPE.values(), marker]
    sheets = {
        keywords.SHEET_TOPICS: (
            [*keywords.TOPIC_COLUMNS, marker],               # one column the loader does not know
            [topic_row(topic_id, name, "Y") for topic_id, name in topics.items()]
            + [topic_row(f"{marker}-ID", f"{marker} 停用主題", "N")]),
        keywords.SHEET_PRODUCT_LINES: (list(keywords.PRODUCT_LINE_COLUMNS), [[marker] * 5]),
        keywords.SHEET_EXCLUSIONS: (list(keywords.EXCLUSION_COLUMNS), [[marker] * 3]),
        keywords.SHEET_QUERY_RULES: (list(keywords.QUERY_RULE_COLUMNS),
                                     [[scope, f"{marker} + ({marker})"] for scope in scopes]),
    }
    workbook = Workbook()
    workbook.active.title = "說明"
    workbook.active.append([marker])
    for name, (header, rows) in sheets.items():
        sheet = workbook.create_sheet(name)
        sheet.append(header)
        for row in rows:
            sheet.append(row)
    workbook.save(path)
    return path
