/**
 * i18n QA contract (docs/features/i18n.feature, docs/planning/i18n_plan.md 3.4). Written by the QA worker.
 *
 * i18n_plan.md 3.4 fixes the shape of the interface but not the NAMES of the backend codes. The names below are the
 * ones the tests use. They are one agreed list for backend and frontend workers: tests/i18n_codes.py has the same
 * table for pytest, and tests/test_i18n_api.py::test_ts_and_python_code_tables_are_identical keeps the two equal.
 * If a name has to change, change it in BOTH files (and tell the QA worker); do not change a test to fit code.
 *
 * Only these are "fixed by the plan": auth.bad_credentials (plan 3.2) and the three omitted.* values (plan 3.4).
 */

export const LANG_KEY = "mir.lang";
export type Lang = "zh-Hant" | "en";

/** Any CJK character, CJK punctuation or full-width form: nothing of this may be left in the English UI. */
export const CJK = /[⺀-〿぀-ヿ㐀-鿿豈-﫿＀-￯]/;

/** What the backend sends for an error: `detail` is the old Chinese text, `code` and `params` are new. */
export const ERROR_CODES = {
  wrongPassword: "auth.bad_credentials",
  notLoggedIn: "auth.not_logged_in",
  badOrigin: "request.bad_origin",
  missingCsrf: "request.missing_csrf",
  notJson: "request.json_only",
  invalid: "request.invalid",
  reportNotFound: "report.not_found",
  budgetExceeded: "budget.monthly_exceeded", // params { spent_usd, limit_usd }, both strings
  dailyExceeded: "budget.daily_exceeded", // newsletter / English-version 24 h cap; same params
  runAlreadyRunning: "settings.run_already_running",
} as const;

export const OMITTED_CODES = ["omitted.see_source", "omitted.see_sharepoint", "omitted.internal_no_public"] as const;

/** newsletter.Excluded: the reason text the backend still sends, the new code and its params. */
export const EXCLUDED_CASES = [
  { code: "newsletter.excluded.not_summarized", reason: "還沒有摘要", params: {} },
  { code: "newsletter.excluded.low_relevance", reason: "相關度不是高或中", params: {} },
  { code: "newsletter.excluded.insufficient", reason: "內容不足", params: {} },
  { code: "newsletter.excluded.needs_review", reason: "摘要需人工確認", params: {} },
  { code: "newsletter.excluded.no_reader", reason: "沒有讀者給 2 分以上", params: {} },
  { code: "newsletter.excluded.duplicate", reason: "近似重複（和 #7 重複）", params: { kept_id: 7 } },
  { code: "newsletter.excluded.over_cap", reason: "超過每份 8 篇上限", params: { cap: 8 } },
  { code: "newsletter.excluded.used", reason: "已用於 12/08 電子報", params: { date: "2026-12-08" } },
] as const;

/**
 * One activity code the frontend tests use (the backend picks its own codes for real rows, see
 * tests/test_i18n_activity.py). Params: found, kept (numbers). The English text must show both numbers.
 */
export const ACTIVITY_SAMPLE = { code: "activity.search_done", params: { found: 12, kept: 5 } } as const;

/**
 * Texts the backend computes and the page shows (L-08). Shape: every `warnings` list has a parallel `warning_codes`
 * list of { code, params }; a `check_note` has `check_note_code` / `check_note_params`; settings `topics_error` has
 * `topics_error_code`; settings `runs[].message` has `message_code` / `message_params`.
 */
export const WARNING_CODES = {
  "warning.field_unreadable": "{field} 格式錯誤，無法讀取",
  "warning.field_not_list": "{field} 不是清單，無法讀取",
  "warning.items_unreadable": "{field} 有無法讀取的項目，沒有顯示",
  "warning.no_source_link": "#{report_id} 沒有可用的原文連結（網址不是 http/https）",
} as const;

export const NOTE_CODES = {
  "newsletter.check.wrong_ids": "報告編號應該是 {expected}，回答的是 {got}",
  "english.check.readers_mismatch": "讀者應該是 {wanted}，回答的是 {got}",
  "english.check.too_long": "英文摘要 {words} 字，超過 {max} 字",
} as const;

/** Report detail: duplicate_reason / status_reason / reader_reason_flag each get <name>_code and <name>_params. */
export const REASON_CODES = {
  "quality.duplicate.title_and_overlap": "標題相似 {title_similarity}、內容重疊 {overlap}",
  "quality.duplicate.overlap": "內容重疊 {overlap}",
  "quality.duplicate.same_group": "同一組近似重複",
  "status.too_old": "發布超過 {months} 個月",
  "status.too_old_event": "發布超過 {months} 個月（展會保留當屆與前一屆）",
  "status.excluded_domain": "社群網站，依設定排除",
  "status.ai_irrelevant": "AI 判定無關：{ai_reason}",
  "reader_reason.banned_left": "重寫後仍有禁用句：{hits}",
} as const;

export const TOPICS_ERROR_CODE = "settings.topics_unreadable";
export const RUN_MESSAGE_CODES = { "run.start_failed": "無法啟動蒐集程序：{message}" } as const;
