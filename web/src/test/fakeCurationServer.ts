import { ME, json, type FakeHandler } from "./fakeFetch";
import { OPTIONS } from "./samples";
import type { Curation, CurationListItem, CurationPage, Decision, Library } from "../lib/types";

/**
 * A small stateful fake of the 挑選與歸類 backend for the CuratePage tests. Saves change what the list
 * returns afterwards (so the quiet refresh after every save reads the truth), the list honours the
 * decision, library, category and hidden filters like the real one, and `adopted_total` is computed.
 */
export function curationServer(items: CurationListItem[], opts: { baseAdopted?: number; pageSize?: number; stepMs?: number } = {}) {
  const rows = new Map(items.map((i) => [i.id, i]));
  const pageSize = opts.pageSize ?? 20;
  let clock = 0;
  // the real backend stamps with milliseconds (2026-12-01T03:04:05.123Z): `stepMs: 1` makes stamps differ only there
  const stepMs = opts.stepMs ?? 1000;
  const stamp = () => new Date(Date.UTC(2026, 10, 30, 10, 0, 0) + ++clock * stepMs).toISOString();

  const matches = (item: CurationListItem, q: URLSearchParams): boolean => {
    const c = item.curation;
    const decision = q.get("decision");
    if (decision && c.decision !== decision) return false;
    const library = q.get("library");
    if (library && c.library.value !== library) return false;
    const category = q.get("category");
    if (category && c.category.value !== category) return false;
    const hidden = item.status === "excluded" || item.duplicate_of !== null || item.content_insufficient;
    // like the real list: an adopted report is always listed
    if (hidden && q.get("include_hidden") !== "true" && c.decision !== "adopted") return false;
    return true;
  };

  const adoptedTotal = () =>
    (opts.baseAdopted ?? 0) + [...rows.values()].filter((i) => i.curation.decision === "adopted").length;

  /** Change a report as the server would (and stamp it). Returns the new curation. */
  const set = (id: number, change: Partial<Curation>): Curation => {
    const row = rows.get(id)!;
    const next: Curation = { ...row.curation, ...change, updated_at: stamp() };
    rows.set(id, { ...row, curation: next });
    return next;
  };
  const answer = (c: Curation): Response => json(200, { curation: c, changed: true, warnings: [] });

  const routes: Record<string, FakeHandler> = {
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": (url) => {
      const page = Number(url.searchParams.get("page") ?? "1");
      const hit = [...rows.values()].filter((i) => matches(i, url.searchParams));
      const slice = hit.slice((page - 1) * pageSize, page * pageSize);
      const body: CurationPage = {
        items: slice,
        page,
        page_size: pageSize,
        total: hit.length,
        adopted_total: adoptedTotal(),
      };
      return json(200, body);
    },
  };
  for (const id of rows.keys()) {
    routes[`PUT /api/reports/${id}/decision`] = (_url, init) =>
      answer(set(id, { decision: JSON.parse(String(init.body)).decision as Decision }));
    routes[`PUT /api/reports/${id}/classification`] = (_url, init) => {
      const body = JSON.parse(String(init.body)) as { library?: Library | null; category?: string | null };
      const c = rows.get(id)!.curation;
      const change: Partial<Curation> = {};
      if ("library" in body) {
        const user = body.library ?? null;
        change.library = { value: user ?? c.library.auto, auto: c.library.auto, user };
      }
      if ("category" in body) {
        const user = body.category ?? null;
        change.category = { value: user ?? c.category.auto, auto: c.category.auto, user };
      }
      return answer(set(id, change));
    };
    routes[`GET /api/reports/${id}/curation`] = () => json(200, { curation: rows.get(id)!.curation, history: [] });
  }

  return { routes, set, adoptedTotal, get: (id: number) => rows.get(id)!.curation };
}
