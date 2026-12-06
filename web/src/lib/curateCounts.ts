import { DEFAULT_CURATE_FILTERS, toCurateApiQuery, type CurateFilters } from "./curateFilters";
import { taipeiMonday } from "./week";

/** The two numbers under the page title: 待挑選 (not decided yet) and 本週新增 (found since this Monday). */
export type CountKind = "undecided" | "thisWeek";

/** The filters a count stands for: the defaults (高 and 中, nothing else) plus the one condition of the count. */
export function countFilters(kind: CountKind, now: Date): CurateFilters {
  if (kind === "undecided") return { ...DEFAULT_CURATE_FILTERS, decision: "undecided" };
  return { ...DEFAULT_CURATE_FILTERS, dateField: "found", from: taipeiMonday(now) };
}

/** The list query of those filters, one report per page: only the `total` of the answer is read. */
export function countApiQuery(kind: CountKind, now: Date): string {
  const q = new URLSearchParams(toCurateApiQuery(countFilters(kind, now)));
  q.set("page_size", "1");
  return q.toString();
}
