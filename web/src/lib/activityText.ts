/**
 * The reason text of one live-activity row (i18n_plan.md 3.2, feature L-07).
 *
 * The backend sends `reason_code` + `reason_params` next to the old `reason`. The text comes from `backendText`: in
 * Chinese the stored `reason` as it always was, in English the catalog entry of the code (the numbers come from the
 * params). A row without a code (older rows) or with a code the catalog does not know shows its stored `reason`.
 */
import { backendText, cleanParams, getLang, has, translate, type Lang, type MessageKey, type Params } from "./i18n";
import { relevanceKey } from "./reportFilters";
import type { ActivityRow } from "./types";

/** Fixed values inside params (a relevance, a pipeline step, a reason to skip) are shown in the language chosen. */
function displayValue(name: string, value: string | number, lang: Lang): string | number {
  if (typeof value !== "string") return value;
  let key: MessageKey | null = null;
  if (name === "relevance") key = relevanceKey(value);
  else if (name === "step" && has(`activity.pipeline_name.${value}`)) key = `activity.pipeline_name.${value}` as MessageKey;
  else if (name === "why" && has(`activity.skip_why.${value}`)) key = `activity.skip_why.${value}` as MessageKey;
  return key ? translate(key, undefined, lang) : value;
}

/** The catalog code of a row. The summary step has two shapes (the sample was empty or not): the second one has its own text. */
function codeOf(code: string, raw: ActivityRow["reason_params"]): string {
  // (a boolean in params is dropped by cleanParams, so the raw object is asked)
  return code === "activity.pipeline_step.summary" && raw?.sample_empty === true ? "activity.pipeline_step.summary_empty" : code;
}

export function activityReason(row: Pick<ActivityRow, "reason" | "reason_code" | "reason_params">, lang: Lang = getLang()): string | null {
  const params = cleanParams(row.reason_params);
  const shown: Params = Object.fromEntries(Object.entries(params).map(([name, value]) => [name, displayValue(name, value, lang)]));
  const code = typeof row.reason_code === "string" ? codeOf(row.reason_code, row.reason_params) : row.reason_code;
  const own = typeof row.reason === "string" && row.reason.trim() !== "";
  if (typeof code === "string" && has(code) && !(lang === "zh-Hant" && own)) {
    // a known code whose numbers did not arrive: the sentence is still shown, a dash stands for each number that is missing
    const missing = [...translate(code, undefined, lang).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).filter((name) => !(name in shown));
    return translate(code, { ...shown, ...Object.fromEntries(missing.map((name) => [name, "\u2014"])) }, lang);
  }
  return backendText(code, shown, row.reason, lang);
}
