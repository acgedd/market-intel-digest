import { translate, type MessageKey } from "./i18n";
import { zh } from "./i18n/zh";

/** The catalog key of the name of each activity_log step. A step that is not listed is shown with its own name. */
export const STEP_KEYS: Record<string, MessageKey> = {
  search: "step.search",
  search_query: "step.search_query",
  search_run: "step.search_run",
  search_fallback: "step.search_fallback",
  exclude_existing: "step.exclude_existing",
  extract: "step.extract",
  extract_run: "step.extract_run",
  date_check: "step.date_check",
  date_check_run: "step.date_check_run",
  filter: "step.filter",
  filter_run: "step.filter_run",
  filter_result: "step.filter_result",
  filter_reset: "step.filter_reset",
  summarize: "step.summarize",
  summarize_run: "step.summarize_run",
  summarize_result: "step.summarize_result",
  summarize_reset: "step.summarize_reset",
  quality: "step.quality",
  quality_run: "step.quality_run",
  fullreport: "step.fullreport",
  fullreport_run: "step.fullreport_run",
  report_identity: "step.report_identity",
  report_identity_result: "step.report_identity_result",
  pipeline_step: "step.pipeline_step",
  pipeline_run: "step.pipeline_run",
  review_file: "step.review_file",
  manual_spotcheck_file: "step.manual_spotcheck_file",
  ev_inventory_file: "step.ev_inventory_file",
  llm_ping: "step.llm_ping",
  auth: "step.auth",
  summarize_en: "step.summarize_en",
  summarize_en_result: "step.summarize_en_result",
  curate_decision: "step.curate_decision",
  curate_classify: "step.curate_classify",
  export: "step.export",
  newsletter_return: "step.newsletter_return",
  db_migrate: "step.db_migrate",
  api_error: "step.api_error",
  dev_fake: "step.dev_fake",
};

/** The Chinese names, taken from the catalog (kept for the tests that compare the Chinese names). */
export const STEP_NAMES: Record<string, string> = Object.fromEntries(Object.entries(STEP_KEYS).map(([step, key]) => [step, zh[key]]));

/** The name of a step in the current language (or the one `t` makes). An unknown step is shown with its own name. */
export function stepName(step: string, t: (key: MessageKey) => string = (key) => translate(key)): string {
  const key = STEP_KEYS[step];
  return key ? t(key) : step;
}
