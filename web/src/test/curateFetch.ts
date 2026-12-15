import { installFetch, json, type FakeCall, type FakeHandler } from "./fakeFetch";
import { curationPage } from "./samples";

/**
 * Fake fetch for the 挑選與歸類 page (test helper, ui_curate.feature).
 *
 * The page asks `GET /api/curation/reports` for two different things: the list (page_size=20) and, for the count row
 * 「待挑選 N　本週新增 N」, one tiny request per number (page_size=1, only `total` is read). The list tests count and
 * order the list requests, so the count requests must not reach their handlers and must not be counted with them.
 * `installCurateFetch` answers the count requests with `counts` and gives every other request to the original route.
 */

export const LIST_ROUTE = "GET /api/curation/reports";

/** The request of the count row: same path as the list, but one report per page. */
export const isCountRequest = (url: URL): boolean => url.searchParams.get("page_size") === "1";

/** What the list tests call "the list requests": the count row's requests are not among them. */
export const listCalls = (calls: FakeCall[]): FakeCall[] =>
  calls.filter((c) => c.url.pathname === "/api/curation/reports" && !isCountRequest(c.url));

/** The requests of the count row only. */
export const countCalls = (calls: FakeCall[]): FakeCall[] =>
  calls.filter((c) => c.url.pathname === "/api/curation/reports" && isCountRequest(c.url));

/** Counts of 0 (a harmless default for tests that are not about the count row). */
const NO_COUNTS: FakeHandler = () => json(200, curationPage([], 0));

/**
 * A count handler with fixed numbers: `decision=undecided` gets `undecided`, `decision=adopted` gets `adopted`,
 * `download=pending` gets `download` (full report part C: 待下載), everything else gets `thisWeek`.
 */
export function fixedCounts(undecided: number, thisWeek: number, adopted = 0, download = 0): FakeHandler {
  return (url) => {
    const decision = url.searchParams.get("decision");
    if (url.searchParams.get("download") === "pending") return json(200, curationPage([], download));
    return json(200, curationPage([], decision === "undecided" ? undecided : decision === "adopted" ? adopted : thisWeek));
  };
}

export function installCurateFetch(routes: Record<string, FakeHandler>, counts: FakeHandler = NO_COUNTS): FakeCall[] {
  const list = routes[LIST_ROUTE];
  if (!list) return installFetch(routes);
  return installFetch({
    ...routes,
    [LIST_ROUTE]: (url, init) => (isCountRequest(url) ? counts(url, init) : list(url, init)),
  });
}
