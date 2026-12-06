/**
 * Report list filters <-> the page URL <-> the API query.
 * The URL holds every filter, so reload, back and bookmarks keep them (plan 1.2).
 * Values that do not look right are ignored (never sent to the backend).
 */

import type { MessageKey } from "./i18n";

export const RELEVANCE_LEVELS = ["高", "中", "低", "無關"] as const;
export type RelevanceLevel = (typeof RELEVANCE_LEVELS)[number];
/** Decision 1 (2026-11-26): no relevance in the URL means 高 and 中. */
export const DEFAULT_RELEVANCE: RelevanceLevel[] = ["高", "中"];
export const READERS = ["業務", "研發", "PM", "主管"] as const;
export type ReaderName = (typeof READERS)[number];
export const CATEGORIES = ["Market Trend", "Competitors", "Technology", "Exhibition"] as const;
export type CategoryName = (typeof CATEGORIES)[number];
export const PAGE_SIZE = 20;
export const MAX_PAGE = 100000;

const TOPIC = /^[A-Za-z]{1,4}-\d{1,3}$/;
const DOMAIN = /^[A-Za-z0-9.-]{1,253}$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;

export interface ReportFilters {
  topic: string | null;
  source: string | null;
  /** "any" = no relevance filter (also reports not filtered yet). */
  relevance: RelevanceLevel[] | "any";
  reader: ReaderName | null;
  category: CategoryName | null;
  from: string | null;
  to: string | null;
  dateField: "published" | "found";
  summarized: "yes" | "no" | null;
  hidden: boolean;
  page: number;
}

export const DEFAULT_FILTERS: ReportFilters = {
  topic: null,
  source: null,
  relevance: DEFAULT_RELEVANCE,
  reader: null,
  category: null,
  from: null,
  to: null,
  dateField: "published",
  summarized: null,
  hidden: false,
  page: 1,
};

export function isValidTopic(v: string): boolean {
  return TOPIC.test(v);
}

export function isValidDomain(v: string): boolean {
  return DOMAIN.test(v);
}

export function validDate(v: string | null): string | null {
  if (!v || !DATE.test(v)) return null;
  const d = new Date(`${v}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === v ? v : null;
}

function oneOf<T extends string>(list: readonly T[], v: string | null): T | null {
  return v !== null && (list as readonly string[]).includes(v) ? (v as T) : null;
}

function inOrder(levels: Iterable<string>): RelevanceLevel[] {
  const set = new Set(levels);
  return RELEVANCE_LEVELS.filter((l) => set.has(l));
}

function sameLevels(a: RelevanceLevel[], b: RelevanceLevel[]): boolean {
  return a.length === b.length && a.every((l, i) => l === b[i]);
}

export function parseFilters(sp: URLSearchParams): ReportFilters {
  const raw = sp.getAll("relevance");
  let relevance: ReportFilters["relevance"] = DEFAULT_RELEVANCE;
  if (raw.includes("any")) relevance = "any";
  else if (raw.length) {
    const levels = inOrder(raw);
    relevance = levels.length ? levels : DEFAULT_RELEVANCE;
  }
  const topic = sp.get("topic");
  const source = sp.get("source");
  const pageText = sp.get("page") ?? "";
  const page = /^\d{1,6}$/.test(pageText) ? Number(pageText) : 1;
  return {
    topic: topic && isValidTopic(topic) ? topic : null,
    source: source && isValidDomain(source) ? source : null,
    relevance,
    reader: oneOf(READERS, sp.get("reader")),
    category: oneOf(CATEGORIES, sp.get("category")),
    from: validDate(sp.get("from")),
    to: validDate(sp.get("to")),
    dateField: sp.get("date_field") === "found" ? "found" : "published",
    summarized: oneOf(["yes", "no"] as const, sp.get("summarized")),
    hidden: sp.get("hidden") === "1",
    page: page >= 1 && page <= MAX_PAGE ? page : 1,
  };
}

/** The page URL's query. Defaults are left out, so the plain /reports is the default view. */
export function toSearchParams(f: ReportFilters): URLSearchParams {
  const sp = new URLSearchParams();
  if (f.topic) sp.set("topic", f.topic);
  if (f.source) sp.set("source", f.source);
  if (f.relevance === "any") sp.set("relevance", "any");
  else if (!sameLevels(f.relevance, DEFAULT_RELEVANCE)) for (const l of f.relevance) sp.append("relevance", l);
  if (f.reader) sp.set("reader", f.reader);
  if (f.category) sp.set("category", f.category);
  if (f.from) sp.set("from", f.from);
  if (f.to) sp.set("to", f.to);
  if (f.dateField === "found") sp.set("date_field", "found");
  if (f.summarized) sp.set("summarized", f.summarized);
  if (f.hidden) sp.set("hidden", "1");
  if (f.page > 1) sp.set("page", String(f.page));
  return sp;
}

/** The query for GET /api/reports. */
export function toApiQuery(f: ReportFilters): string {
  const q = new URLSearchParams();
  if (f.topic) q.set("topic", f.topic);
  if (f.source) q.set("source", f.source);
  if (f.relevance !== "any") for (const l of f.relevance) q.append("relevance", l);
  if (f.reader) q.set("primary_reader", f.reader);
  if (f.category) q.set("category", f.category);
  if (f.from) q.set("date_from", f.from);
  if (f.to) q.set("date_to", f.to);
  if (f.dateField === "found") q.set("date_field", "found");
  if (f.summarized) q.set("summarized", f.summarized === "yes" ? "true" : "false");
  if (f.hidden) q.set("include_hidden", "true");
  q.set("page", String(f.page));
  q.set("page_size", String(PAGE_SIZE));
  return q.toString();
}

/** Any filter change goes back to page 1 (unless the change is the page itself). */
export function changeFilters(f: ReportFilters, change: Partial<ReportFilters>): ReportFilters {
  return { ...f, ...change, page: change.page ?? 1 };
}

/** Tick or untick one level. Nothing ticked means no relevance filter ("any"). */
export function toggleRelevance(current: ReportFilters["relevance"], level: RelevanceLevel): ReportFilters["relevance"] {
  const set = new Set<string>(current === "any" ? [] : current);
  if (set.has(level)) set.delete(level);
  else set.add(level);
  const levels = inOrder(set);
  return levels.length ? levels : "any";
}

// ---------- display of the fixed values (i18n D6): the data and the address keep 高 / 業務 ..., only the shown text changes ----------

const RELEVANCE_KEY: Record<string, MessageKey> = {
  高: "relevance.high",
  中: "relevance.medium",
  低: "relevance.low",
  無關: "relevance.none",
};
const READER_KEY: Record<string, MessageKey> = {
  業務: "reader.sales",
  研發: "reader.rd",
  PM: "reader.pm",
  主管: "reader.exec",
};

/** The catalog key that names a relevance value (null level = not screened yet). An unknown value gives null: show it as it is. */
export function relevanceKey(level: string | null): MessageKey | null {
  if (level === null) return "relevance.unscreened";
  return RELEVANCE_KEY[level] ?? null;
}

/** The catalog key that names a reader value. An unknown value gives null. */
export function readerKey(reader: string): MessageKey | null {
  return READER_KEY[reader] ?? null;
}

/** Which colour group a relevance value has: only 高 and 中 are tinted (sage, sand). */
export function relevanceTier(level: string | null): "high" | "mid" | "other" {
  return level === "高" ? "high" : level === "中" ? "mid" : "other";
}

export function isLowRelevance(level: string | null): boolean {
  return level === "低";
}
