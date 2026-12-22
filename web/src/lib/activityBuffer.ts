import type { ActivityRow } from "./types";

/** Decision 5 (2026-11-26): the live page keeps at most 500 rows; older ones via 「載入更早的紀錄」. */
export const MAX_ROWS = 500;

/** Cost to add up for a row: only real AI calls (the source is the model name). The total rows of a step and of the
 *  whole run repeat those costs, so adding them too would count the same money again (same rule as mir.budget). */
export function aiCallCost(row: ActivityRow): number {
  return row.source?.startsWith("claude-") ? (row.cost_usd ?? 0) : 0;
}

function newestFirst(rows: Iterable<ActivityRow>): ActivityRow[] {
  const byId = new Map<number, ActivityRow>();
  for (const row of rows) byId.set(row.id, row);
  return [...byId.values()].sort((a, b) => b.id - a.id);
}

/** New live rows: each id once, newest first, then the oldest are dropped beyond MAX_ROWS. */
export function addNewer(rows: ActivityRow[], incoming: ActivityRow[]): ActivityRow[] {
  return newestFirst([...rows, ...incoming]).slice(0, MAX_ROWS);
}

/** Rows loaded with 「載入更早的紀錄」: added at the bottom, not cut (the next live row trims again). */
export function addOlder(rows: ActivityRow[], older: ActivityRow[]): ActivityRow[] {
  return newestFirst([...rows, ...older]);
}
