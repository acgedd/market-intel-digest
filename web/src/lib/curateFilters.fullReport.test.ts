import { describe, expect, it } from "vitest";
import {
  DEFAULT_CURATE_FILTERS,
  changeCurateFilters,
  parseCurateFilters,
  toCurateApiQuery,
  toCurateSearchParams,
} from "./curateFilters";

/**
 * full_report.feature: the type filter (FR-07) and the access filter (FR-09) in the page address and the API query.
 * Filter fields: `contentType` ("full_report" | "news" | "short_article" | "none" | null) and `access`
 * ("free" | "form_required" | "paid" | "failed" | "unknown" | null). Address and API parameters: `content_type`, `access`.
 */

const parse = (query: string) => parseCurateFilters(new URLSearchParams(query)) as unknown as Record<string, unknown>;
const apiOf = (change: Record<string, unknown>) => new URLSearchParams(toCurateApiQuery({ ...DEFAULT_CURATE_FILTERS, ...change } as never));
const addressOf = (change: Record<string, unknown>) => toCurateSearchParams({ ...DEFAULT_CURATE_FILTERS, ...change } as never);

describe("type filter in the address and the query", () => {
  it("FR-07 the default has no type and no access filter and the plain address stays plain", () => {
    expect(DEFAULT_CURATE_FILTERS).toMatchObject({ contentType: null, access: null });
    expect(toCurateSearchParams(DEFAULT_CURATE_FILTERS).toString()).toBe("");
    const q = new URLSearchParams(toCurateApiQuery(DEFAULT_CURATE_FILTERS));
    expect(q.has("content_type")).toBe(false);
    expect(q.has("access")).toBe(false);
  });

  it.each(["full_report", "news", "short_article", "none"])("FR-07 content_type=%s is read from the address and written back", (value) => {
    expect(parse(`content_type=${value}`).contentType).toBe(value);
    expect(addressOf({ contentType: value }).get("content_type")).toBe(value);
    expect(apiOf({ contentType: value }).get("content_type")).toBe(value);
  });

  it("FR-07 reloading the page keeps the filter: address -> filters -> address", () => {
    const filters = parse("content_type=full_report&decision=undecided");
    expect(toCurateSearchParams(filters as never).get("content_type")).toBe("full_report");
    expect(toCurateSearchParams(filters as never).get("decision")).toBe("undecided");
  });

  it.each(["Webinar", "Full Report", "FULL_REPORT", "News", "full_report ", " news", "", "None", "full_report,news", "<script>"])(
    "FR-07 a type that does not look right (%j) in the address is ignored and never sent to the backend",
    (value) => {
      const params = new URLSearchParams();
      params.set("content_type", value);
      const filters = parseCurateFilters(params) as unknown as Record<string, unknown>;
      expect(filters.contentType).toBeNull();
      expect(new URLSearchParams(toCurateApiQuery(filters as never)).has("content_type")).toBe(false);
    },
  );

  it("FR-07 changing the type goes back to page 1", () => {
    const next = changeCurateFilters({ ...DEFAULT_CURATE_FILTERS, page: 4 }, { contentType: "news" } as never);
    expect(next.page).toBe(1);
    expect((next as unknown as Record<string, unknown>).contentType).toBe("news");
  });
});

describe("access filter in the address and the query", () => {
  it.each(["free", "form_required", "paid", "failed", "unknown"])("FR-09 access=%s is read from the address and written back", (value) => {
    expect(parse(`access=${value}`).access).toBe(value);
    expect(addressOf({ access: value }).get("access")).toBe(value);
    expect(apiOf({ access: value }).get("access")).toBe(value);
  });

  it.each(["Paid", "PAID", "free ", "", "none", "open", "免費下載", "unknown,paid"])(
    "FR-09 an access that does not look right (%j) is ignored",
    (value) => {
      const params = new URLSearchParams();
      params.set("access", value);
      expect((parseCurateFilters(params) as unknown as Record<string, unknown>).access).toBeNull();
    },
  );

  it("FR-09 type and access can be used together and both are in the address and the query", () => {
    const both = { contentType: "full_report", access: "form_required" };
    expect(addressOf(both).toString()).toContain("content_type=full_report");
    expect(addressOf(both).toString()).toContain("access=form_required");
    expect(apiOf(both).get("access")).toBe("form_required");
    expect(apiOf(both).get("content_type")).toBe("full_report");
  });
});
