import { DEFAULT_CURATE_FILTERS, toCurateApiQuery, type CurateFilters } from "./curateFilters";
import { taipeiMonday } from "./week";

/**
 * The numbers under the page title: 待挑選 (not decided yet), 本週新增 (found since this Monday),
 * 已採用 (adopted: what the newsletters pick from, UC-14) and 待下載 (full reports that ask for personal data and
 * still wait for the client to download their PDF).
 */
export type CountKind = "undecided" | "thisWeek" | "adopted" | "download";

/**
 * The filters a count stands for: the defaults (高 and 中, nothing else) plus the one condition of the count.
 * 已採用 counts every relevance level: a newsletter picks from every adopted report, so the number must match it.
 */
export function countFilters(kind: CountKind, now: Date): CurateFilters {
  if (kind === "undecided") return { ...DEFAULT_CURATE_FILTERS, decision: "undecided" };
  if (kind === "adopted") return { ...DEFAULT_CURATE_FILTERS, relevance: "any", decision: "adopted" };
  if (kind === "download") return { ...DEFAULT_CURATE_FILTERS, download: "pending" };
  return { ...DEFAULT_CURATE_FILTERS, dateField: "found", from: taipeiMonday(now) };
}

/** The list query of those filters, one report per page: only the `total` of the answer is read. */
export function countApiQuery(kind: CountKind, now: Date): string {
  const q = new URLSearchParams(toCurateApiQuery(countFilters(kind, now)));
  q.set("page_size", "1");
  return q.toString();
}
