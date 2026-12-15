/** Shapes of the backend (s16) responses. Times are ISO 8601 UTC ("...Z"); date-only fields are YYYY-MM-DD. */

export interface Me {
  username: string;
  expires_at: string;
}

export type ContentType = "full_report" | "news" | "short_article";
/** Full report B: what the saved summary was written from (the saved PDF, or only the web page of a Full Report). */
export type SummarySource = "report_pdf" | "web_intro";
export type ReportAccess = "free" | "form_required" | "paid" | "failed" | "unknown";

export interface ReportListItem {
  id: number;
  /** "upload" for an internally purchased report added on the upload page; absent or other for collected ones. */
  source_type?: string | null;
  license_scope?: string | null;
  sharepoint_url?: string | null;
  title: string | null;
  url: string;
  source_domain: string | null;
  published_at: string | null;
  found_at: string | null;
  keyword_id: string | null;
  topic_ids: string[];
  relevance_level: string | null;
  report_type: string | null;
  /** Full report A: the effective type (the client's choice, else the AI's) and, for a Full Report only, how it can be obtained. */
  content_type?: ContentType | null;
  report_access?: ReportAccess | null;
  primary_reader: string | null;
  library: string | null;
  category: string | null;
  subcategory: string | null;
  summary_preview: string | null;
  snippet_only: boolean;
  needs_review: boolean;
  summary_pending: boolean;
  duplicate_of: number | null;
  content_insufficient: boolean;
  status: string;
  newsletter_eligible: boolean;
  /** Full report B. Older backends do not send them. */
  has_pdf?: boolean;
  summary_source?: SummarySource | null;
  /**
   * Full report C. `download_pending`: a Full Report that asks for personal data and waits for the client to download
   * its PDF; `skip_download`: the client marked it 不下載; `report_upload_status`: the PDF the client uploaded last.
   */
  download_pending?: boolean;
  skip_download?: boolean;
  report_upload_status?: ReportUploadStatus | null;
}

export type ReportUploadStatus = "processing" | "done" | "failed";

export interface ReportPage {
  items: ReportListItem[];
  page: number;
  page_size: number;
  total: number;
}

export interface FilterOptions {
  topics: { id: string; name_zh: string | null }[];
  sources: { domain: string; count: number }[];
  categories: string[];
  readers: string[];
  relevance_levels: string[];
  warning: string | null;
}

/** A code and its params, as the backend sends them next to a text (`warning_codes` is a list of these). */
export interface CodedText {
  code: string;
  params: Record<string, unknown>;
}

export interface NumberEvidence {
  number: string;
  cited_by_ai: boolean;
  ai_quote: string | null;
  source_sentence: string | null;
  found: boolean;
  /** Some original text of this row was left out to stay within the per-report limit. */
  omitted: boolean;
  omitted_reason: string | null;
  /** Catalog code of `omitted_reason` (omitted.see_source, ...). Older backends do not send it. */
  omitted_code?: string | null;
  /** `field_code` / `field_params`: catalog code of the field label (field.summary, field.key_point, field.reader_reason). Optional. */
  places: { field: string; text: string; field_code?: string | null; field_params?: Record<string, unknown> | null }[];
}

export interface ReaderScore {
  reader?: string;
  score?: number;
  reason?: string;
}

export interface ReportDetail extends ReportListItem {
  publisher: string | null;
  summary: string | null;
  key_points: unknown[];
  key_numbers: unknown[];
  cited_numbers: unknown[];
  readers: ReaderScore[];
  reader_reason_flag: string | null;
  relevance_reason: string | null;
  filter_basis: string | null;
  summary_basis: string | null;
  summary_check: string | null;
  summary_check_note: string | null;
  /** Catalog code and params of the fixed sentence of the note (quality.note.*). Older backends do not send them. */
  summary_check_note_code?: string | null;
  summary_check_note_params?: Record<string, unknown> | null;
  category_note: string | null;
  duplicate_reason: string | null;
  date_status: string | null;
  extract_status: string | null;
  extract_error: string | null;
  final_url: string | null;
  status_reason: string | null;
  summarized_at: string | null;
  summary_prompt_version: string | null;
  filter_prompt_version: string | null;
  number_evidence: NumberEvidence[];
  /** The saved English version (written on demand), or null. */
  english: EnglishVersion | null;
  /** The report has a Chinese summary, so an English version can be asked for. */
  english_available: boolean;
  warnings: string[];
  /** Parallel to `warnings` (same length). Older backends do not send it. */
  warning_codes?: CodedText[] | null;
  duplicate_reason_code?: string | null;
  duplicate_reason_params?: Record<string, unknown> | null;
  status_reason_code?: string | null;
  status_reason_params?: Record<string, unknown> | null;
  reader_reason_flag_code?: string | null;
  reader_reason_flag_params?: Record<string, unknown> | null;
  /** Full report B: the saved PDF, why the access has its value, and why the full report was not got or read. */
  pdf_pages?: number | null;
  pdf_bytes?: number | null;
  pdf_source?: string | null;
  pdf_url?: string | null;
  access_evidence?: string | null;
  report_error?: string | null;
  /** The summary was written from the first `report_text_used_chars` characters only. */
  report_text_cut?: boolean;
  report_text_used_chars?: number | null;
  /** Full report C: the page with the form, what it asks for, why the last uploaded PDF failed, and whether the saved PDF was uploaded by the client. */
  form_page_url?: string | null;
  form_fields?: string[] | null;
  form_signals?: string[] | null;
  report_upload_error?: string | null;
  registration_obtained?: boolean;
}

export interface EnglishVersion {
  summary: string;
  key_points: string[];
  readers: { reader: string | null; reason: string | null }[];
  check: string | null;
  check_note: string | null;
  check_note_code?: string | null;
  check_note_params?: Record<string, unknown> | null;
  generated_at: string | null;
  prompt_version: string | null;
}

export interface EnglishWriteResult {
  english: EnglishVersion | null;
  generated: boolean;
  cost_usd: number;
  warnings: string[];
}

export interface ActivityRow {
  id: number;
  created_at: string | null;
  run_id: string | null;
  step: string;
  keyword_id: string | null;
  source: string | null;
  result_count: number | null;
  kept_count: number | null;
  reason: string | null;
  /** i18n: a dotted code for `reason` and its display values; absent or null on rows from before the migration. */
  reason_code?: string | null;
  reason_params?: Record<string, unknown> | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cache_read_tokens: number | null;
  cache_write_tokens: number | null;
  cost_usd: number | null;
  status: string;
  error: string | null;
}

export interface ActivityPage {
  items: ActivityRow[];
  page: number;
  page_size: number;
  total: number;
}

export interface RunSummary {
  run_id: string;
  started_at: string | null;
  ended_at: string | null;
  rows: number;
  errors: number;
  cost_usd: number | null;
}

// ---------- s21 挑選與歸類 (GET /api/curation/reports, PUT decision/classification, GET /api/reports/{id}/curation) ----------

export type Decision = "adopted" | "rejected" | "undecided";
export type Library = "Public source" | "Internal Insight";

/** A field that has an automatic value and an optional manual one. `value` is what counts (manual first). */
export interface CuratedField<T extends string = string> {
  value: T | null;
  auto: T | null;
  user: T | null;
}

/** The same object in every curation response. */
export interface Curation {
  report_id: number;
  decision: Decision;
  decided_by: string | null;
  decided_at: string | null;
  library: CuratedField<Library>;
  category: CuratedField;
  /** Full report A. `value` is null when the report was never judged. */
  content_type: CuratedField;
  /** `value` exists only while the effective type is Full Report (then at least "unknown"). `user` is kept even when it is not. */
  report_access: CuratedField;
  /** Full report C: the client marked the report 不下載. Older backends do not send it (= not set). */
  skip_download?: boolean;
  /** Shown only; it cannot be changed. */
  subcategory_auto: string | null;
  /** Internal-only reports are always Internal Insight and cannot be Public source. */
  internal_only: boolean;
  updated_at: string | null;
}

export interface CurationReader {
  reader: string | null;
  score: number | null;
  reason: string | null;
}

/** The ordinary list item (library and category stay the automatic values) plus what the curation page needs. */
export interface CurationListItem extends ReportListItem {
  readers: CurationReader[];
  curation: Curation;
  /** Used in a newsletter (date = the Taiwan date of the last generate, YYYY-MM-DD), whatever the week; null = not used. */
  newsletter_used?: { date: string } | null;
  warnings: string[];
  /** Parallel to `warnings`. Older backends do not send it. */
  warning_codes?: CodedText[] | null;
}

export interface CurationPage {
  items: CurationListItem[];
  page: number;
  page_size: number;
  total: number;
  /** All adopted reports (what the export contains), whatever the filters are. */
  adopted_total: number;
}

/** PUT /api/reports/{id}/decision and /classification. */
export interface CurationWriteResult {
  curation: Curation;
  changed: boolean;
  /** The change is saved but something small failed (for example the activity log). */
  warnings: string[];
}

export interface CurationHistoryRow {
  field: string;
  old_value: string | null;
  new_value: string | null;
  changed_by: string;
  changed_at: string;
}

/** GET /api/reports/{id}/curation: newest change first, at most 100. */
export interface ReportCuration {
  curation: Curation;
  history: CurationHistoryRow[];
}

// ---- s22 newsletter (GET /api/newsletter, PUT /api/newsletter/{key}[/generate]) ----

/** Reader keys used in the URL, in the order the API returns them. */
export type NewsletterReaderKey = "sales" | "rd" | "pm" | "ceo";

export interface PlannedReport {
  id: number;
  title: string;
  score: number;
}

export interface NewsletterDraft {
  markdown: string;
  /** markdown differs from what the AI wrote. */
  edited: boolean;
  check: "ok" | "needs_review";
  check_note: string | null;
  check_note_code?: string | null;
  check_note_params?: Record<string, unknown> | null;
  generated_at: string;
  /** With milliseconds; sent back on save to detect a change made elsewhere. */
  updated_at: string;
  /** The adopted reports changed since this draft was made. */
  stale: boolean;
}

export interface ReaderState {
  key: NewsletterReaderKey;
  reader: string;
  title: string;
  planned: PlannedReport[];
  draft: NewsletterDraft | null;
}

/** An adopted report that is not in any newsletter; `reader` is only set for "over the per-newsletter limit". */
export interface ExcludedReport {
  id: number;
  title: string;
  reason: string;
  reader: string | null;
  /** Catalog code of `reason` (newsletter.excluded.*) and its params. Older backends do not send them. */
  code?: string | null;
  params?: Record<string, unknown> | null;
}

export interface NewsletterState {
  issue_date: string;
  adopted_total: number;
  readers: ReaderState[];
  excluded: ExcludedReport[];
}

/** PUT /api/newsletter/{key}/generate. */
export interface NewsletterGenerateResult {
  reader: ReaderState;
  warnings: string[];
  warning_codes?: CodedText[] | null;
}

/** PUT /api/newsletter/{key}. */
export interface NewsletterSaveResult {
  reader: ReaderState;
}

/** GET /api/settings (and the body of a successful PUT /api/settings). */
export interface SettingsSchedule {
  enabled: boolean;
  /** 0 = Monday ... 6 = Sunday */
  weekday: number;
  hour: number;
  minute: number;
  timezone: string;
}

export interface SettingsLimits {
  monthly_ai_budget_usd: number;
  max_searches_per_run: number;
  max_cost_usd_per_run: number;
}

export interface SettingsTopic {
  id: string;
  name_zh: string;
  priority: string;
  enabled: boolean;
}

export interface SettingsBudget {
  month_spent_usd: number;
  monthly_limit_usd: number;
  exceeded: boolean;
}

export interface SettingsRun {
  id: number;
  trigger: string;
  status: string;
  run_id: string | null;
  started_at: string | null;
  finished_at: string | null;
  message: string | null;
  /** i18n: a code for `message` and its display values (optional: older servers do not send them). */
  message_code?: string | null;
  message_params?: Record<string, unknown> | null;
}

export interface SettingsState {
  schedule: SettingsSchedule;
  limits: SettingsLimits;
  topics: SettingsTopic[];
  topics_error: string | null;
  /** i18n: a code for `topics_error` and its display values (optional). */
  topics_error_code?: string | null;
  topics_error_params?: Record<string, unknown> | null;
  budget: SettingsBudget;
  scheduler_active: boolean;
  has_search_key: boolean;
  has_ai_key: boolean;
  next_run_at: string | null;
  running: boolean;
  runs: SettingsRun[];
  /** Sent back on save; null while nothing has been saved yet. */
  updated_at: string | null;
}

/** PUT /api/settings body (schedule without timezone). */
export interface SettingsSaveBody {
  schedule: { enabled: boolean; weekday: number; hour: number; minute: number };
  limits: SettingsLimits;
  topics: Record<string, boolean>;
  updated_at: string | null;
}

/** PUT /api/settings/run-now: 202. */
export interface SettingsRunNowResult {
  run: SettingsRun;
}
