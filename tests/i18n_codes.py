"""i18n QA contract, Python side. Same table as web/src/test/i18nContract.ts (a test keeps them equal).

docs/planning/i18n_plan.md 3.4 fixes the shape (`code`, `params`, `omitted_code`, `reason_code`, `reason_params`) but not the
names of the codes. These are the names the tests use; backend and frontend workers follow this one list.
Fixed by the plan itself: auth.bad_credentials, omitted.see_source, omitted.see_sharepoint, omitted.internal_no_public.
"""

from __future__ import annotations

import re

ERROR_CODES = {
    "wrongPassword": "auth.bad_credentials",
    "notLoggedIn": "auth.not_logged_in",
    "badOrigin": "request.bad_origin",
    "missingCsrf": "request.missing_csrf",
    "notJson": "request.json_only",
    "invalid": "request.invalid",
    "reportNotFound": "report.not_found",
    "budgetExceeded": "budget.monthly_exceeded",      # params {spent_usd, limit_usd}, both strings
    "dailyExceeded": "budget.daily_exceeded",         # newsletter / English-version 24 h cap; same params
    "runAlreadyRunning": "settings.run_already_running",
}

OMITTED_CODES = ("omitted.see_source", "omitted.see_sharepoint", "omitted.internal_no_public")

EXCLUDED_CASES = {
    "newsletter.excluded.not_summarized": "還沒有摘要",
    "newsletter.excluded.low_relevance": "相關度不是高或中",
    "newsletter.excluded.insufficient": "內容不足",
    "newsletter.excluded.needs_review": "摘要需人工確認",
    "newsletter.excluded.no_reader": "沒有讀者給 2 分以上",
    "newsletter.excluded.duplicate": "近似重複（和 #7 重複）",
    "newsletter.excluded.over_cap": "超過每份 8 篇上限",
    "newsletter.excluded.used": "已用於 12/08 電子報",      # params {date: "2026-12-08"}; reader null (newsletter_used.feature)
}

# Texts the backend computes and the page shows (docs/features/i18n.feature L-08). Chinese = the current backend text.
# Shape (QA contract, i18n_plan.md 3.4 names no fields): every `warnings` list has a parallel `warning_codes` list of
# {"code", "params"} of the same length; a `check_note` has `check_note_code` / `check_note_params` next to it;
# settings `topics_error` has `topics_error_code` (and optional `topics_error_params`); settings `runs[].message`
# has `message_code` / `message_params`. Params are flat; numbers and ids as given, ids lists as strings.
WARNING_CODES = {
    "warning.field_unreadable": "{field} 格式錯誤，無法讀取",             # params {field}
    "warning.field_not_list": "{field} 不是清單，無法讀取",               # params {field}
    "warning.items_unreadable": "{field} 有無法讀取的項目，沒有顯示",     # params {field}
    "warning.no_source_link": "#{report_id} 沒有可用的原文連結（網址不是 http/https）",   # params {report_id}
}

NOTE_CODES = {
    "newsletter.check.wrong_ids": "報告編號應該是 {expected}，回答的是 {got}",       # params {expected, got} (strings)
    "english.check.readers_mismatch": "讀者應該是 {wanted}，回答的是 {got}",         # params {wanted, got} (strings)
    "english.check.too_long": "英文摘要 {words} 字，超過 {max} 字",                  # params {words, max}
}

# Report detail: duplicate_reason, status_reason and reader_reason_flag each get <name>_code and <name>_params next to the
# old text (the old text is still sent). The backend maps today's stored text to the code. Params: months is an int,
# similarity numbers are the two-decimal strings as written in the text, the rest are strings.
REASON_CODES = {
    "quality.duplicate.title_and_overlap": "標題相似 {title_similarity}、內容重疊 {overlap}",
    "quality.duplicate.overlap": "內容重疊 {overlap}",
    "quality.duplicate.same_group": "同一組近似重複",
    "status.too_old": "發布超過 {months} 個月",
    "status.too_old_event": "發布超過 {months} 個月（展會保留當屆與前一屆）",
    "status.excluded_domain": "社群網站，依設定排除",
    "status.ai_irrelevant": "AI 判定無關：{ai_reason}",
    "reader_reason.banned_left": "重寫後仍有禁用句：{hits}",
}

TOPICS_ERROR_CODE = "settings.topics_unreadable"       # params optional ({} or none)
RUN_MESSAGE_CODES = {"run.start_failed": "無法啟動蒐集程序：{message}"}   # no params: the OS message stays in `message`

# A code is lower-case words joined by dots, or (the s20 upload errors, which already had codes before i18n) one word.
CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
