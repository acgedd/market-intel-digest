"""The topic name file: topic ID and Chinese name, nothing else.

The keyword workbook never goes to the server. The bundle script writes this file from it
(data/topic_names.json) and the API reads it when MIR_TOPIC_NAMES is set. Format (UTF-8 JSON):

  [{"id": "MT-08", "name_zh": "..."}, ...]

A wrong file raises TopicNamesError: nothing is skipped silently. Standard library only.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

FIELDS = ("id", "name_zh")


class TopicNamesError(ValueError):
    pass


def parse_topic_names(data: bytes) -> dict[str, str]:
    """{topic ID: Chinese name} from the file's content. Messages never quote the content."""
    try:
        entries = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise TopicNamesError("不是 UTF-8 的 JSON") from None
    if not isinstance(entries, list) or not entries:
        raise TopicNamesError("內容要是清單，而且至少有一個主題")
    names: dict[str, str] = {}
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict) or set(entry) != set(FIELDS):
            raise TopicNamesError(f"第 {number} 筆要剛好有 {'、'.join(FIELDS)} 兩個欄位")
        if not all(isinstance(entry[key], str) and entry[key].strip() for key in FIELDS):
            raise TopicNamesError(f"第 {number} 筆的 id 和 name_zh 要是不空白的文字")
        if entry["id"] in names:
            raise TopicNamesError(f"第 {number} 筆的 id 重複")
        names[entry["id"]] = entry["name_zh"]
    return names


def load_topic_names(path: Path) -> dict[str, str]:
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise TopicNamesError(f"讀不到檔案（{type(exc).__name__}）") from exc
    return parse_topic_names(data)


def write_topic_names(names: Mapping[str, str], path: Path) -> None:
    """Write `names` ({topic ID: Chinese name}). Nothing is written if the result would not load."""
    if not names:
        raise TopicNamesError("沒有任何啟用的主題")
    without = [topic_id for topic_id, name in names.items() if not name.strip()]
    if without:
        raise TopicNamesError(f"這些主題沒有中文名稱：{'、'.join(without)}")
    entries = [{"id": topic_id, "name_zh": name} for topic_id, name in names.items()]
    data = (json.dumps(entries, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    parse_topic_names(data)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
