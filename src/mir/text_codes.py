"""Codes for the fixed Chinese texts the backend stores or computes (i18n, docs/features/i18n.feature L-08).

The stored text is never changed. These functions read a stored text and say which sentence it is:
(code, params) when the whole text is one of the program's own sentences, (None, None) for anything else (an old
text, an AI sentence, a mix of several problems). The dashboard then shows the Chinese text as it is.
Params are flat; numbers and ids as in the text. Nothing from outside (a quote, an OS message) goes into params
unless the code's sentence itself contains it (ai_reason, hits).
"""

from __future__ import annotations

import re

Coded = tuple[str | None, dict | None]
NONE: Coded = (None, None)

_DUP_BOTH = re.compile(r"標題相似 (\d+\.\d+)、內容重疊 (\d+\.\d+)")
_DUP_OVERLAP = re.compile(r"內容重疊 (\d+\.\d+)")
_TOO_OLD = re.compile(r"發布超過 (\d+) 個月")
_TOO_OLD_EVENT = re.compile(r"發布超過 (\d+) 個月（展會保留當屆與前一屆）")
_AI_IRRELEVANT = re.compile(r"AI 判定無關：(.*)", re.S)
_BANNED_LEFT = re.compile(r"重寫後仍有禁用句：(.*)", re.S)
_START_FAILED = re.compile(r"無法啟動蒐集程序：.*", re.S)
_WRONG_IDS = re.compile(r"報告編號應該是 ([^，]*)，回答的是 (.*)", re.S)
_READERS_MISMATCH = re.compile(r"讀者應該是 ([^，]*)，回答的是 (.*)", re.S)
_TOO_LONG = re.compile(r"英文摘要 (\d+) 字，超過 (\d+) 字")


def duplicate_reason_code(text: str | None) -> Coded:
    if not text:
        return NONE
    if (m := _DUP_BOTH.fullmatch(text)):
        return "quality.duplicate.title_and_overlap", {"title_similarity": m.group(1), "overlap": m.group(2)}
    if (m := _DUP_OVERLAP.fullmatch(text)):
        return "quality.duplicate.overlap", {"overlap": m.group(1)}
    if text == "同一組近似重複":
        return "quality.duplicate.same_group", {}
    return NONE


def status_reason_code(text: str | None) -> Coded:
    if not text:
        return NONE
    if (m := _TOO_OLD.fullmatch(text)):
        return "status.too_old", {"months": int(m.group(1))}
    if (m := _TOO_OLD_EVENT.fullmatch(text)):
        return "status.too_old_event", {"months": int(m.group(1))}
    if text == "社群網站，依設定排除":
        return "status.excluded_domain", {}
    if (m := _AI_IRRELEVANT.fullmatch(text)):
        return "status.ai_irrelevant", {"ai_reason": m.group(1)}
    return NONE


def reader_reason_flag_code(text: str | None) -> Coded:
    if text and (m := _BANNED_LEFT.fullmatch(text)):
        return "reader_reason.banned_left", {"hits": m.group(1)}
    return NONE


def run_message_code(text: str | None) -> Coded:
    """scheduled_runs.message: only the start failure has a code (the OS text stays in the message)."""
    if text and _START_FAILED.fullmatch(text):
        return "run.start_failed", {}
    return NONE


def newsletter_note_code(note: str | None) -> Coded:
    """Newsletter check_note: a note that is exactly one fixed sentence gets its code; several problems at once
    (joined with ；) or any other sentence get none."""
    if note and (m := _WRONG_IDS.fullmatch(note)) and "；" not in note:
        return "newsletter.check.wrong_ids", {"expected": m.group(1), "got": m.group(2)}
    return NONE


def english_note_code(note: str | None) -> Coded:
    if not note or "；" in note:
        return NONE
    if (m := _READERS_MISMATCH.fullmatch(note)):
        return "english.check.readers_mismatch", {"wanted": m.group(1), "got": m.group(2)}
    if (m := _TOO_LONG.fullmatch(note)):
        return "english.check.too_long", {"words": int(m.group(1)), "max": int(m.group(2))}
    return NONE
