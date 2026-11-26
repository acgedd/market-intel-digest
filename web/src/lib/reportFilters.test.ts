import { describe, expect, it } from "vitest";
import {
  DEFAULT_FILTERS,
  changeFilters,
  parseFilters,
  toApiQuery,
  toSearchParams,
  toggleRelevance,
  validDate,
} from "./reportFilters";

const sp = (q: string) => new URLSearchParams(q);

describe("parseFilters", () => {
  it("no parameters: the default view (relevance 高 and 中, hidden off, page 1)", () => {
    expect(parseFilters(sp(""))).toEqual(DEFAULT_FILTERS);
    expect(DEFAULT_FILTERS.relevance).toEqual(["高", "中"]);
  });

  it("reads every parameter", () => {
    const f = parseFilters(
      sp(
        "topic=MT-08&source=example.com&relevance=低&relevance=高&reader=PM&category=Competitors" +
          "&from=2026-01-01&to=2026-06-30&date_field=found&summarized=yes&hidden=1&page=3",
      ),
    );
    expect(f).toEqual({
      topic: "MT-08",
      source: "example.com",
      relevance: ["高", "低"],
      reader: "PM",
      category: "Competitors",
      from: "2026-01-01",
      to: "2026-06-30",
      dateField: "found",
      summarized: "yes",
      hidden: true,
      page: 3,
    });
  });

  it("relevance=any means no relevance filter", () => {
    expect(parseFilters(sp("relevance=any")).relevance).toBe("any");
  });

  it("ignores values that do not look right", () => {
    const f = parseFilters(
      sp(
        "topic=<script>&source=a b&relevance=abc&reader=CEO&category=Other&from=2026-02-30&to=x" +
          "&date_field=zzz&summarized=maybe&hidden=yes&page=-2",
      ),
    );
    expect(f).toEqual(DEFAULT_FILTERS);
  });
});

describe("URL and API query", () => {
  it("default filters give an empty URL query", () => {
    expect(toSearchParams(DEFAULT_FILTERS).toString()).toBe("");
  });

  it("round trip URL -> filters -> URL", () => {
    const q = "topic=MT-08&relevance=%E9%AB%98&relevance=%E4%BD%8E&category=Competitors&hidden=1&page=2";
    expect(toSearchParams(parseFilters(sp(q))).toString()).toBe(q);
  });

  it("API query: default relevance sent, include_hidden only when on, page size 20", () => {
    const q = new URLSearchParams(toApiQuery(DEFAULT_FILTERS));
    expect(q.getAll("relevance")).toEqual(["高", "中"]);
    expect(q.has("include_hidden")).toBe(false);
    expect(q.get("page")).toBe("1");
    expect(q.get("page_size")).toBe("20");
  });

  it("API query names: primary_reader, date_from/date_to, summarized true/false, include_hidden", () => {
    const f = parseFilters(sp("reader=主管&from=2026-01-01&to=2026-02-01&summarized=no&hidden=1&relevance=any"));
    const q = new URLSearchParams(toApiQuery(f));
    expect(q.get("primary_reader")).toBe("主管");
    expect(q.get("date_from")).toBe("2026-01-01");
    expect(q.get("date_to")).toBe("2026-02-01");
    expect(q.get("summarized")).toBe("false");
    expect(q.get("include_hidden")).toBe("true");
    expect(q.has("relevance")).toBe(false);
  });
});

describe("changes", () => {
  it("any filter change goes back to page 1; a page change keeps it", () => {
    const f = { ...DEFAULT_FILTERS, page: 4 };
    expect(changeFilters(f, { category: "Technology" }).page).toBe(1);
    expect(changeFilters(f, { page: 5 }).page).toBe(5);
  });

  it("toggling relevance; nothing ticked becomes any; ticking from any starts a new list", () => {
    expect(toggleRelevance(["高", "中"], "低")).toEqual(["高", "中", "低"]);
    expect(toggleRelevance(["高", "中"], "高")).toEqual(["中"]);
    expect(toggleRelevance(["中"], "中")).toBe("any");
    expect(toggleRelevance("any", "無關")).toEqual(["無關"]);
  });

  it("validDate accepts only real calendar dates", () => {
    expect(validDate("2026-02-28")).toBe("2026-02-28");
    expect(validDate("2026-02-29")).toBeNull();
    expect(validDate("2026-2-1")).toBeNull();
  });
});
