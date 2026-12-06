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
  budgetExceeded: "budget.monthly_exceeded",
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
] as const;

/**
 * One activity code the frontend tests use (the backend picks its own codes for real rows, see
 * tests/test_i18n_activity.py). Params: found, kept (numbers). The English text must show both numbers.
 */
export const ACTIVITY_SAMPLE = { code: "activity.search_done", params: { found: 12, kept: 5 } } as const;
