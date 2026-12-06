/**
 * Helpers for the i18n tests (docs/features/i18n.feature L-xx).
 *
 * The data in these fixtures is ASCII on purpose (titles, summaries, topic names, reasons): then "no Chinese
 * character anywhere on the page" really means "no Chinese in the UI". The only Chinese left in the fixtures are the
 * values the system itself fixes and the UI must translate (relevance 高/中/低, readers 業務/研發/PM/主管) and the
 * Chinese `detail` / `reason` texts the backend still sends next to its codes.
 */
import { screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import type { ActivityRow, NewsletterState, SettingsState } from "../lib/types";
import { CJK, LANG_KEY, type Lang } from "./i18nContract";
import { FakeEventSource, row } from "./fakeEventSource";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "./fakeFetch";
import { renderApp } from "./renderApp";
import { OPTIONS, curation, curationItem, curationPage, detail, listItem } from "./samples";

export { CJK };

export function storeLang(lang: Lang | null | string): void {
  if (lang === null) localStorage.removeItem(LANG_KEY);
  else localStorage.setItem(LANG_KEY, lang);
}

/** Everything a person can read on the page: visible text plus the text attributes a screen reader or hover shows. */
export function uiText(root: ParentNode = document.body): string {
  let text = (root as HTMLElement).textContent ?? "";
  // Two things on the page are not the app's interface text and are left out of the "no Chinese" check:
  // 1. the test probe of renderApp (data-testid="where") prints the raw address, which may hold 低 or 研發 on purpose;
  // 2. the language option named 「中文」: by contract its name is the same in both languages (i18n_plan.md 3.4).
  const skipped = [
    ...Array.from(root.querySelectorAll('[data-testid="where"]')),
    ...Array.from(root.querySelectorAll('[role="radio"]')).filter((el) => (el.textContent ?? "").trim() === "中文"),
  ];
  for (const el of skipped) text = text.replace(el.textContent ?? "", "");
  const parts: string[] = [text];
  for (const el of Array.from(root.querySelectorAll("[aria-label],[title],[placeholder],[alt]"))) {
    if (skipped.some((s) => s.contains(el))) continue;
    for (const attr of ["aria-label", "title", "placeholder", "alt"]) {
      const v = el.getAttribute(attr);
      if (v === "中文" && (el as HTMLElement).getAttribute("role") === "radio") continue;
      if (v) parts.push(v);
    }
  }
  for (const input of Array.from(root.querySelectorAll("input[type=submit],input[type=button]"))) {
    parts.push((input as HTMLInputElement).value);
  }
  return parts.join("\n");
}

/** The first line of `text` that has a CJK character (for a readable failure message), or null. */
export function firstCjkLine(text: string): string | null {
  const line = text.split("\n").find((l) => CJK.test(l));
  if (line === undefined) return null;
  const at = line.search(CJK);
  return `...${line.slice(Math.max(0, at - 40), at + 40)}...`;     // the text around the first Chinese character
}

export function quiet(): void {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
}

/** An activity row as the new backend sends it (reason_code and reason_params are new; the old reason stays). */
export function codedRow(id: number, change: Partial<ActivityRow> & { reason_code?: string | null; reason_params?: Record<string, unknown> | null } = {}): ActivityRow {
  return { ...row(id, { reason: null }), reason_code: null, reason_params: null, ...change } as unknown as ActivityRow;
}

// ---------- fixtures (ASCII data) ----------

export const REPORT_TITLE = "Industrial Ethernet Switch Market Report";

const READERS = [
  { reader: "業務", score: 1, reason: "Reason sales" },
  { reader: "研發", score: 3, reason: "Reason research" },
  { reader: "PM", score: 2, reason: "Reason pm" },
  { reader: "主管", score: 1, reason: "Reason executive" },
];

const ascii = {
  report_type: "Research report",
  summary_preview: "Preview of the summary",
  source_domain: "example.com",
};

/** Curate page items: every status label, both relevance colours, an unfiltered report, an internal-only one. */
export function curateItems() {
  return [
    curationItem(1, { ...ascii, title: "Report one", relevance_level: "高", primary_reader: "PM", readers: READERS, needs_review: true, snippet_only: true }),
    curationItem(2, { ...ascii, title: "Report two", relevance_level: "中", primary_reader: "研發", readers: READERS, duplicate_of: 1, content_insufficient: true, summary_pending: true, newsletter_eligible: true }),
    curationItem(3, { ...ascii, title: "Report three", relevance_level: "低", primary_reader: "主管", readers: READERS, status: "excluded" }),
    curationItem(4, { ...ascii, title: "Report four", relevance_level: null, primary_reader: "業務", readers: READERS }),
    curationItem(5, {
      ...ascii,
      title: "Report five",
      relevance_level: "高",
      readers: READERS,
      curation: curation(5, { internal_only: true, decision: "adopted", library: { value: "Internal Insight", auto: "Internal Insight", user: null } }),
    }),
    curationItem(6, {
      ...ascii,
      title: "Report six",
      relevance_level: "中",
      readers: [],
      curation: curation(6, { category: { value: "Technology", auto: "Competitors", user: "Technology" } }),
    }),
  ];
}

export const FILTER_OPTIONS = {
  ...OPTIONS,
  topics: [
    { id: "MT-08", name_zh: "Industrial switch market" },
    { id: "CP-02", name_zh: null },
  ],
};

export function detailFixture(omittedCode: string | null = "omitted.see_source") {
  const base = detail(1, {
    ...ascii,
    title: REPORT_TITLE,
    publisher: "Example Research",
    summary: "The market reached 12.5 billion dollars, growing 8.2% a year.",
    key_points: ["Point one", "Point two"],
    key_numbers: [{ type: "Market size", value: "12.5 billion", quote: "market reached 12.5 billion dollars" }],
    readers: READERS,
    primary_reader: "研發",
    relevance_reason: "Direct research report",
    needs_review: true,
    snippet_only: true,
    summary_check: "needs_review",
    summary_check_note: null,
    category_note: null,
    english: null,
    english_available: true,
  });
  // All three rows are written out in ASCII: the base sample's evidence has Chinese source sentences (that is data, but it
  // would make the "no Chinese in the English interface" check meaningless). Only omitted_reason is Chinese, on purpose:
  // it is the backend's old text that the code replaces.
  const summaryText = "The market reached 12.5 billion dollars, growing 8.2% a year.";
  const row = { cited_by_ai: false, ai_quote: null, source_sentence: null, found: false, omitted: false, omitted_reason: null, omitted_code: null };
  return {
    ...base,
    number_evidence: [
      { ...row, number: "12.5", cited_by_ai: true, ai_quote: "market reached 12.5 billion dollars", source_sentence: "The market reached 12.5 billion dollars.", found: true, places: [{ field: "Summary", text: summaryText }] },
      { ...row, number: "8.2%", places: [{ field: "Summary", text: summaryText }] },
      {
        ...row,
        number: "99",
        found: true,
        omitted: true,
        omitted_reason: "對照省略：請看原文連結",
        omitted_code: omittedCode,
        places: [{ field: "Summary", text: "99 units" }],
      },
    ],
  };
}

export function settingsFixture(over: Partial<SettingsState> = {}): SettingsState {
  return {
    schedule: { enabled: true, weekday: 0, hour: 3, minute: 0, timezone: "Asia/Taipei" },
    limits: { monthly_ai_budget_usd: 10, max_searches_per_run: 150, max_cost_usd_per_run: 3 },
    topics: [
      { id: "MT-01", name_zh: "Switches", priority: "P1", enabled: true },
      { id: "TE-01", name_zh: "Edge computing", priority: "P2", enabled: false },
    ],
    topics_error: null,
    budget: { month_spent_usd: 1.23, monthly_limit_usd: 10, exceeded: false },
    scheduler_active: true,
    has_search_key: true,
    has_ai_key: true,
    next_run_at: "2026-12-06T19:00:00Z",
    running: false,
    runs: [
      { id: 3, trigger: "schedule", status: "ok", run_id: "abc123def456", started_at: "2026-12-06T19:00:05Z", finished_at: "2026-12-06T19:20:00Z", message: "12 added" },
      { id: 2, trigger: "manual", status: "error", run_id: null, started_at: "2026-12-05T19:00:05Z", finished_at: "2026-12-05T19:01:00Z", message: "failed" },
      { id: 1, trigger: "schedule", status: "interrupted", run_id: null, started_at: "2026-12-04T19:00:05Z", finished_at: null, message: null },
    ],
    updated_at: "2026-12-03T03:04:05.123Z",
    ...over,
  };
}

const NEWS_KEYS = ["sales", "rd", "pm", "ceo"] as const;
const NEWS_READER = { sales: "業務", rd: "研發", pm: "PM", ceo: "主管" } as const;

export function newsletterFixture(excluded: NewsletterState["excluded"] = []): NewsletterState {
  return {
    issue_date: "2026-12-01",
    adopted_total: 5,
    readers: NEWS_KEYS.map((key, i) => ({
      key,
      reader: NEWS_READER[key],
      title: key.toUpperCase(),
      planned: [{ id: i + 1, title: `Planned report ${key}`, score: 3 }],
      draft:
        key === "rd"
          ? {
              markdown: "# RD newsletter (2026-12-01)\n\n## Highlights\n\n- Point\n\n[link](https://example.com/1)\n",
              edited: false,
              check: "needs_review" as const,
              check_note: "check note",
              generated_at: "2026-12-01T01:00:00Z",
              updated_at: "2026-12-01T01:00:00.123Z",
              stale: true,
            }
          : null,
    })),
    excluded,
  };
}

export function allRoutes(extra: Record<string, FakeHandler> = {}): Record<string, FakeHandler> {
  return {
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/health": () => json(200, { ok: true }),
    "GET /api/activity/runs": () =>
      json(200, [{ run_id: "abc123", started_at: "2026-11-26T13:00:00Z", ended_at: "2026-11-26T13:05:00Z", rows: 3, errors: 1, cost_usd: 0.5 }]),
    "GET /api/activity": () => json(200, { items: [], page: 1, page_size: 100, total: 0 }),
    "GET /api/settings": () => json(200, settingsFixture()),
    "GET /api/uploads": () =>
      json(200, {
        items: [
          { id: 1, title: "Purchased report", uploaded_at: "2026-12-05T03:04:05Z", upload_status: "done", upload_error: null },
          { id: 2, title: "Second report", uploaded_at: "2026-12-05T03:05:05Z", upload_status: "processing", upload_error: null },
          { id: 3, title: "Third report", uploaded_at: "2026-12-05T03:06:05Z", upload_status: "failed", upload_error: "Encrypted file" },
        ],
      }),
    "GET /api/reports/filters": () => json(200, FILTER_OPTIONS),
    "GET /api/curation/reports": () => json(200, curationPage(curateItems(), 6, 1)),
    "GET /api/reports/1": () => json(200, detailFixture()),
    "GET /api/reports/1/curation": () => json(200, { curation: curation(1), history: [] }),
    "GET /api/newsletter": () => json(200, newsletterFixture()),
    ...extra,
  };
}

export function stubStream(): void {
  FakeEventSource.reset();
  vi.stubGlobal("EventSource", FakeEventSource);
}

/** Install every page's routes, store the language, open `path` and wait until `ready` is on screen. */
export async function openPage(path: string, lang: Lang, ready: () => Promise<unknown> | unknown, extra: Record<string, FakeHandler> = {}): Promise<FakeCall[]> {
  const calls = installFetch(allRoutes(extra));
  storeLang(lang);
  renderApp(path);
  await waitFor(async () => {
    await ready();
  });
  return calls;
}

export const sidebar = () => screen.getByRole("navigation");

export { listItem, curationPage, ME, json, installFetch, row };
