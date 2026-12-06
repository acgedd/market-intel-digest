"""A list of warning texts with a parallel list of codes (i18n).

`add(code, **params)` appends the Chinese text (the one the page showed before codes) and, at the same index of
`codes`, {"code", "params"}. Responses send `list(w)` as `warnings` and `w.codes` as `warning_codes`.
"""

from __future__ import annotations

TEXTS = {
    "warning.field_unreadable": "{field} 格式錯誤，無法讀取",
    "warning.field_not_list": "{field} 不是清單，無法讀取",
    "warning.items_unreadable": "{field} 有無法讀取的項目，沒有顯示",
    "warning.no_source_link": "#{report_id} 沒有可用的原文連結（網址不是 http/https）",
    "warning.log_failed": "已儲存，但動態紀錄寫入失敗",
}


def warning(code: str, **params) -> tuple[str, dict]:
    """(text, {"code", "params"}) of one warning."""
    return TEXTS[code].format(**params), {"code": code, "params": params}


class WarningList(list):
    def __init__(self) -> None:
        super().__init__()
        self.codes: list[dict] = []

    def add(self, code: str, **params) -> None:
        text, entry = warning(code, **params)
        self.append(text)
        self.codes.append(entry)
