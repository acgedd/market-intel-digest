import { describe, expect, it } from "vitest";
import {
  DECISIONS,
  DECISION_LABELS,
  DEFAULT_CURATE_FILTERS,
  LIBRARIES,
  changeCurateFilters,
  parseCurateFilters,
  toCurateApiQuery,
  toCurateSearchParams,
} from "./curateFilters";
import { DEFAULT_FILTERS, parseFilters, toApiQuery, toSearchParams } from "./reportFilters";

const sp = (q: string) => new URLSearchParams(q);

describe("parseCurateFilters", () => {
  it("no parameters: the default view (all decisions, all libraries, relevance 高 and 中)", () => {
    const f = parseCurateFilters(sp(""));
    expect(f).toEqual(DEFAULT_CURATE_FILTERS);
    expect(f.decision).toBeNull();
    expect(f.library).toBeNull();
    expect(f.relevance).toEqual(["高", "中"]);
  });

  it("reads decision, library and still every ordinary filter", () => {
    const f = parseCurateFilters(
      sp("decision=undecided&library=Internal+Insight&topic=MT-08&relevance=高&category=Technology&hidden=1&page=2"),
    );
    expect(f).toEqual({
      ...DEFAULT_FILTERS,
      decision: "undecided",
      library: "Internal Insight",
      contentType: null,
      access: null,
      download: null,
      topic: "MT-08",
      relevance: ["高"],
      category: "Technology",
      hidden: true,
      page: 2,
    });
  });

  it("accepts all three decisions and both libraries", () => {
    for (const d of DECISIONS) expect(parseCurateFilters(sp(`decision=${d}`)).decision).toBe(d);
    for (const l of LIBRARIES) expect(parseCurateFilters(sp(`library=${encodeURIComponent(l)}`)).library).toBe(l);
  });

  it("ignores values that do not look right", () => {
    const f = parseCurateFilters(sp("decision=maybe&library=Secret&decision=adopted"));
    expect(f.decision).toBeNull(); // the first value counts
    expect(f.library).toBeNull();
    expect(parseCurateFilters(sp("decision=ADOPTED&library=public source")).decision).toBeNull();
    expect(parseCurateFilters(sp("library=public source")).library).toBeNull();
  });

  it("the ordinary part is parsed exactly like the base parseFilters", () => {
    const q = "topic=CP-02&source=example.com&reader=PM&from=2026-01-01&summarized=no&page=4&relevance=any";
    const { decision, library, contentType, access, download, ...rest } = parseCurateFilters(sp(q));
    expect(decision).toBeNull();
    expect(library).toBeNull();
    expect(contentType).toBeNull();
    expect(access).toBeNull();
    expect(download).toBeNull();
    expect(rest).toEqual(parseFilters(sp(q)));
  });
});

describe("curate URL and API query", () => {
  it("default filters give an empty URL query", () => {
    expect(toCurateSearchParams(DEFAULT_CURATE_FILTERS).toString()).toBe("");
  });

  it("decision and library are added to the URL only when set", () => {
    const f = { ...DEFAULT_CURATE_FILTERS, decision: "adopted" as const, library: "Public source" as const };
    expect(toCurateSearchParams(f).get("decision")).toBe("adopted");
    expect(toCurateSearchParams(f).get("library")).toBe("Public source");
    expect(toCurateSearchParams({ ...f, library: null }).has("library")).toBe(false);
    expect(toCurateSearchParams({ ...f, decision: null }).has("decision")).toBe(false);
  });

  it("round trip URL -> filters -> URL", () => {
    const q = "decision=rejected&library=Internal+Insight&relevance=%E9%AB%98&category=Exhibition&page=3";
    const f = parseCurateFilters(sp(q));
    expect(parseCurateFilters(toCurateSearchParams(f))).toEqual(f);
    expect(toCurateSearchParams(f).get("decision")).toBe("rejected");
  });

  it("API query: default is relevance 高 and 中, page size 20, no decision, library or include_hidden", () => {
    const q = new URLSearchParams(toCurateApiQuery(DEFAULT_CURATE_FILTERS));
    expect(q.getAll("relevance")).toEqual(["高", "中"]);
    expect(q.get("page")).toBe("1");
    expect(q.get("page_size")).toBe("20");
    expect(q.has("decision")).toBe(false);
    expect(q.has("library")).toBe(false);
    expect(q.has("include_hidden")).toBe(false);
  });

  it("API query: decision and library use the backend names, and the rest matches /api/reports", () => {
    const f = parseCurateFilters(
      sp("decision=undecided&library=Public+source&topic=MT-08&reader=PM&category=Competitors&hidden=1&page=2"),
    );
    const q = new URLSearchParams(toCurateApiQuery(f));
    expect(q.get("decision")).toBe("undecided");
    expect(q.get("library")).toBe("Public source");
    expect(q.get("primary_reader")).toBe("PM");
    expect(q.get("category")).toBe("Competitors");
    expect(q.get("include_hidden")).toBe("true");
    expect(q.get("page")).toBe("2");
    q.delete("decision");
    q.delete("library");
    expect(q.toString()).toBe(toApiQuery(f));
  });
});

describe("the base reportFilters.ts functions are not touched", () => {
  it("the plain functions ignore decision and library, so they can never leak into a base-only URL or API query", () => {
    const f = { ...DEFAULT_CURATE_FILTERS, decision: "adopted" as const, library: "Internal Insight" as const };
    // the base URL and API query are built from the fields they know (reportFilters.ts does not read the extras)
    expect(toSearchParams(f).has("decision")).toBe(false);
    expect(toSearchParams(f).has("library")).toBe(false);
    expect(new URLSearchParams(toApiQuery(f)).has("decision")).toBe(false);
    expect(new URLSearchParams(toApiQuery(f)).has("library")).toBe(false);
  });

  it("parseFilters of a URL with decision or library gives the base shape only", () => {
    const f = parseFilters(sp("decision=adopted&library=Public+source"));
    expect(f).toEqual(DEFAULT_FILTERS);
    expect("decision" in f).toBe(false);
    expect("library" in f).toBe(false);
  });
});

describe("changeCurateFilters", () => {
  it("any filter change goes back to page 1; a page change keeps it", () => {
    const f = parseCurateFilters(sp("page=3&decision=adopted"));
    expect(changeCurateFilters(f, { decision: "rejected" }).page).toBe(1);
    expect(changeCurateFilters(f, { library: "Internal Insight" }).page).toBe(1);
    expect(changeCurateFilters(f, { page: 4 }).page).toBe(4);
    expect(changeCurateFilters(f, { page: 4 }).decision).toBe("adopted");
  });

  it("null clears decision or library, and a change keeps the other extras", () => {
    const f = parseCurateFilters(sp("decision=adopted&library=Internal+Insight"));
    expect(changeCurateFilters(f, { decision: null }).decision).toBeNull();
    expect(changeCurateFilters(f, { decision: null }).library).toBe("Internal Insight");
    expect(changeCurateFilters(f, { topic: "MT-08" })).toMatchObject({
      topic: "MT-08",
      decision: "adopted",
      library: "Internal Insight",
    });
  });
});

describe("labels", () => {
  it("every decision has a Chinese label", () => {
    expect(DECISION_LABELS).toEqual({ undecided: "未決定", adopted: "已採用", rejected: "不採用" });
    for (const d of DECISIONS) expect(DECISION_LABELS[d]).toBeTruthy();
  });
});
