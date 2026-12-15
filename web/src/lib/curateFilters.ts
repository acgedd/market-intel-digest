/**
 * Filters of the 挑選與歸類 page (/curate): the base filters (reportFilters.ts, unchanged; the old 「最近的報告」 page used only these)
 * plus `decision`, `library`, `contentType`, `access` and `download`. URL and API query reuse the base functions, so the shared
 * parts cannot drift apart. Values that do not look right are ignored.
 */

import type { MessageKey } from "./i18n";
import { DEFAULT_FILTERS, parseFilters, toApiQuery, toSearchParams, type ReportFilters } from "./reportFilters";
import type { ContentType, Decision, Library, ReportAccess } from "./types";

export const DECISIONS: readonly Decision[] = ["undecided", "adopted", "rejected"];
export const LIBRARIES: readonly Library[] = ["Public source", "Internal Insight"];
export const DECISION_LABELS: Record<Decision, string> = {
  undecided: "未決定",
  adopted: "已採用",
  rejected: "不採用",
};

/** Catalog keys for showing the decision filter values (the values themselves stay what the address and the API use). */
export const DECISION_LABEL_KEYS: Record<Decision, MessageKey> = {
  undecided: "curate.filter_decision_undecided",
  adopted: "curate.filter_decision_adopted",
  rejected: "curate.filter_decision_rejected",
};

/** The type filter values; "none" = reports the AI never judged (未判斷). */
export const CONTENT_TYPE_FILTERS: readonly (ContentType | "none")[] = ["full_report", "news", "short_article", "none"];
export const CONTENT_TYPES: readonly ContentType[] = ["full_report", "news", "short_article"];
/** In this order everywhere (filter bar, controls, labels). */
export const ACCESS_VALUES: readonly ReportAccess[] = ["free", "form_required", "paid", "failed", "unknown"];
/** The words of a type: the same in both languages. */
export const CONTENT_TYPE_LABELS: Record<string, string> = {
  full_report: "Full Report",
  news: "News",
  short_article: "Short Article",
};
export const ACCESS_LABEL_KEYS: Record<string, MessageKey> = {
  free: "access.free",
  form_required: "access.form_required",
  paid: "access.paid",
  failed: "access.failed",
  unknown: "access.unknown",
};

/** Full report B: what the summary was written from. */
export const SUMMARY_SOURCE_LABEL_KEYS: Record<string, MessageKey> = {
  report_pdf: "summary_source.report_pdf",
  web_intro: "summary_source.web_intro",
};

/** The filters only the curation page has. */
export interface CurateExtras {
  /** null = all. */
  decision: Decision | null;
  /** null = all. Matches the effective value (a manual choice wins). */
  library: Library | null;
  /** null = all. Matches the effective type; "none" = not judged. */
  contentType: ContentType | "none" | null;
  /** null = all. Matches the effective access (only a Full Report has one). */
  access: ReportAccess | null;
  /** Full report C. "pending" = only the reports waiting for the client to download their PDF (待下載); null = all. */
  download: "pending" | null;
}

export type CurateFilters = ReportFilters & CurateExtras;

export const DEFAULT_CURATE_FILTERS: CurateFilters = { ...DEFAULT_FILTERS, decision: null, library: null, contentType: null, access: null, download: null };

function oneOf<T extends string>(list: readonly T[], v: string | null): T | null {
  return v !== null && (list as readonly string[]).includes(v) ? (v as T) : null;
}

export function parseCurateFilters(sp: URLSearchParams): CurateFilters {
  return {
    ...parseFilters(sp),
    decision: oneOf(DECISIONS, sp.get("decision")),
    library: oneOf(LIBRARIES, sp.get("library")),
    contentType: oneOf(CONTENT_TYPE_FILTERS, sp.get("content_type")),
    access: oneOf(ACCESS_VALUES, sp.get("access")),
    download: sp.get("download") === "pending" ? "pending" : null,
  };
}

/** The page URL's query. Defaults are left out, so the plain /curate is the default view. */
export function toCurateSearchParams(f: CurateFilters): URLSearchParams {
  const sp = toSearchParams(f);
  if (f.decision) sp.set("decision", f.decision);
  if (f.library) sp.set("library", f.library);
  if (f.contentType) sp.set("content_type", f.contentType);
  if (f.access) sp.set("access", f.access);
  if (f.download) sp.set("download", f.download);
  return sp;
}

/** The query for GET /api/curation/reports (same names as /api/reports, plus decision and library). */
export function toCurateApiQuery(f: CurateFilters): string {
  const q = new URLSearchParams(toApiQuery(f));
  if (f.decision) q.set("decision", f.decision);
  if (f.library) q.set("library", f.library);
  if (f.contentType) q.set("content_type", f.contentType);
  if (f.access) q.set("access", f.access);
  if (f.download) q.set("download", f.download);
  return q.toString();
}

/** Any filter change goes back to page 1 (unless the change is the page itself). */
export function changeCurateFilters(f: CurateFilters, change: Partial<CurateFilters>): CurateFilters {
  return { ...f, ...change, page: change.page ?? 1 };
}
