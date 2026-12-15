import { describe, expect, it } from "vitest";
import { countApiQuery, countFilters } from "./curateCounts";
import {
  DEFAULT_CURATE_FILTERS,
  changeCurateFilters,
  parseCurateFilters,
  toCurateApiQuery,
  toCurateSearchParams,
} from "./curateFilters";

/**
 * full_report.feature part C: the 待下載 filter in the page address and the API query (FG-08) and the query of the
 * fourth count (FG-06). Filter field `download` ("pending" | null); address and API parameter `download`.
 * Count kind `download`: the default filters plus `download=pending`.
 */

const NOW = new Date("2026-12-16T04:00:00Z");
const parse = (query: string) => parseCurateFilters(new URLSearchParams(query)) as unknown as Record<string, unknown>;
const apiOf = (change: Record<string, unknown>) => new URLSearchParams(toCurateApiQuery({ ...DEFAULT_CURATE_FILTERS, ...change } as never));
const addressOf = (change: Record<string, unknown>) => toCurateSearchParams({ ...DEFAULT_CURATE_FILTERS, ...change } as never);
const filtersOf = (kind: string) => countFilters(kind as never, NOW) as unknown as Record<string, unknown>;
const queryOf = (kind: string) => new URLSearchParams(countApiQuery(kind as never, NOW));

describe("the 待下載 filter in the address and the query", () => {
  it("FG-08 the default has no download filter and the plain address stays plain", () => {
    expect(DEFAULT_CURATE_FILTERS).toMatchObject({ download: null });
    expect(toCurateSearchParams(DEFAULT_CURATE_FILTERS).toString()).toBe("");
    expect(new URLSearchParams(toCurateApiQuery(DEFAULT_CURATE_FILTERS)).has("download")).toBe(false);
  });

  it("FG-08 download=pending is read from the address, written back, and sent to the backend", () => {
    expect(parse("download=pending").download).toBe("pending");
    expect(addressOf({ download: "pending" }).get("download")).toBe("pending");
    expect(apiOf({ download: "pending" }).get("download")).toBe("pending");
  });

  it("FG-08 the address remembers the filter: address -> filters -> address", () => {
    const filters = parse("download=pending");
    expect(toCurateSearchParams(filters as never).toString()).toBe("download=pending");
    const withOthers = parse("download=pending&decision=undecided&content_type=full_report");
    const back = toCurateSearchParams(withOthers as never);
    expect(back.get("download")).toBe("pending");
    expect(back.get("decision")).toBe("undecided");
    expect(back.get("content_type")).toBe("full_report");
  });

  it.each(["Pending", "PENDING", "pending ", " pending", "", "1", "true", "yes", "done", "skipped", "pending,done", "待下載", "<script>"])(
    "FG-08 a value that does not look right (%j) is ignored and never sent to the backend",
    (value) => {
      const params = new URLSearchParams();
      params.set("download", value);
      const filters = parseCurateFilters(params) as unknown as Record<string, unknown>;
      expect(filters.download).toBeNull();
      expect(new URLSearchParams(toCurateApiQuery(filters as never)).has("download")).toBe(false);
      expect(toCurateSearchParams(filters as never).has("download")).toBe(false);
    },
  );

  it("FG-08 turning the filter on goes back to page 1; turning it off takes it out of the address", () => {
    const on = changeCurateFilters({ ...DEFAULT_CURATE_FILTERS, page: 4 }, { download: "pending" } as never);
    expect(on.page).toBe(1);
    expect((on as unknown as Record<string, unknown>).download).toBe("pending");
    expect(toCurateSearchParams(on).get("download")).toBe("pending");
    const off = changeCurateFilters(on, { download: null } as never);
    expect(toCurateSearchParams(off).has("download")).toBe(false);
  });

  it("FG-08 the filter can be combined with the others without changing them", () => {
    const q = apiOf({ download: "pending", decision: "undecided", access: "form_required" });
    expect(q.get("download")).toBe("pending");
    expect(q.get("decision")).toBe("undecided");
    expect(q.get("access")).toBe("form_required");
    expect(q.getAll("relevance")).toEqual(["高", "中"]);
  });
});

describe("the query of the 待下載 count", () => {
  it("FG-06 countFilters(download) is the default filters with only the download condition", () => {
    expect(filtersOf("download")).toEqual({ ...DEFAULT_CURATE_FILTERS, download: "pending" });
    expect((DEFAULT_CURATE_FILTERS as unknown as Record<string, unknown>).download).toBeNull(); // the shared default is not changed
  });

  it("FG-06 countApiQuery(download) is the list query of those filters with page_size=1", () => {
    const q = queryOf("download");
    expect(q.get("download")).toBe("pending");
    expect(q.get("page_size")).toBe("1");
    expect(q.get("page")).toBe("1");
    expect(q.getAll("relevance")).toEqual(["高", "中"]);
    for (const name of ["decision", "topic", "source", "date_field", "date_from", "include_hidden", "library", "content_type", "access"])
      expect(q.has(name), name).toBe(false);
    const list = new URLSearchParams(toCurateApiQuery(countFilters("download" as never, NOW)));
    list.set("page_size", "1");
    expect([...q.entries()].sort()).toEqual([...list.entries()].sort());
  });

  it("FG-06 the other three counts never carry the download condition", () => {
    for (const kind of ["undecided", "thisWeek", "adopted"]) {
      expect(queryOf(kind).has("download"), kind).toBe(false);
      expect(filtersOf(kind).download, kind).toBeNull();
    }
  });
});
