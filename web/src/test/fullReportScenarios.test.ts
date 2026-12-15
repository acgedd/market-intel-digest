import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

/**
 * Every scenario of docs/features/full_report.feature part A (FR-01 ... FR-19), part B (FP-01 ... FP-30) and part C
 * (FG-01 ... FG-25) must have at least one test whose NAME contains its id: pytest in tests/ (backend and API), Vitest
 * in web/src, or a Playwright spec in web/e2e. The feature file is the spec for people; this test keeps the tests in
 * step with it (no pytest-bdd / playwright-bdd package).
 */

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const ROOT = path.resolve(WEB, "..");
const FEATURE = path.resolve(ROOT, "docs", "features", "full_report.feature");
const SELF = path.basename(fileURLToPath(import.meta.url));

function walk(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    return entry.isDirectory() ? walk(full) : [full];
  });
}

type Part = "FR" | "FP" | "FG";

/** Scenario ids written in the feature file: `場景: FR-01 ...` and `場景大綱: FR-02 ...` (part A: FR, part B: FP, part C: FG). */
function featureIds(part: Part = "FR"): string[] {
  const text = readFileSync(FEATURE, "utf8");
  const ids = [...text.matchAll(/^\s*場景(?:大綱)?:\s*((?:FR|FP|FG)-\d+)\b/gm)].map((m) => m[1]);
  return [...new Set(ids)].filter((id) => id.startsWith(`${part}-`));
}

const numbered = (part: Part, count: number) => Array.from({ length: count }, (_, i) => `${part}-${String(i + 1).padStart(2, "0")}`);

/** Ids in a Vitest / Playwright test name: it("FR-03 ..."), test("FR-03 ..."), it.each([...])("FR-03 ...", ...). */
const NAMED = /(?:\b(?:it|test)(?:\.\w+)*\s*\(|\)\s*\()\s*(["'`])((?:FR|FP|FG)-\d+)(?!\d)/g;

function idsInFiles(files: string[], part: Part): Set<string> {
  const found = new Set<string>();
  for (const file of files) {
    for (const m of readFileSync(file, "utf8").matchAll(NAMED)) if (m[2].startsWith(`${part}-`)) found.add(m[2]);
  }
  return found;
}

const e2eSpecs = () => walk(path.join(WEB, "e2e")).filter((f) => /\.spec\.ts$/.test(f));

function idsInWebTestNames(part: Part = "FR"): Set<string> {
  const unit = walk(path.join(WEB, "src")).filter((f) => /\.test\.tsx?$/.test(f) && path.basename(f) !== SELF);
  return idsInFiles([...unit, ...e2eSpecs()], part);
}

/** `def test_fr07_...` / `def test_fp07_...` / `def test_fg07_...` in tests/*.py (the id as `fr07`, `fp07` or `fg07` in the name). */
function idsInPytestNames(part: Part = "FR"): Set<string> {
  const found = new Set<string>();
  const inName = new RegExp(`(?:^|_)${part.toLowerCase()}(\\d{2})(?=_|$)`, "g");
  for (const file of walk(path.join(ROOT, "tests")).filter((f) => /test_[^/\\]*\.py$/.test(f))) {
    for (const m of readFileSync(file, "utf8").matchAll(/^\s*(?:async\s+)?def\s+(test_\w+)/gm)) {
      for (const id of m[1].toLowerCase().matchAll(inName)) found.add(`${part}-${id[1]}`);
    }
  }
  return found;
}

describe("full_report.feature part A has a test for every scenario", () => {
  it("FR-01 the feature file lists the scenarios FR-01 to FR-19", () => {
    expect([...featureIds()].sort()).toEqual(numbered("FR", 19));
  });

  it("FR-01 every scenario id has at least one test (pytest or Vitest or Playwright) whose name contains it", () => {
    const covered = new Set([...idsInWebTestNames(), ...idsInPytestNames()]);
    const missing = featureIds().filter((id) => !covered.has(id));
    expect(missing, `scenarios without a test: ${missing.join(", ")}`).toEqual([]);
  });

  it("FR-01 every FR id used in a Vitest or Playwright test name is a scenario of the feature file (no typos)", () => {
    const known = new Set(featureIds());
    const unknown = [...idsInWebTestNames()].filter((id) => !known.has(id));
    expect(unknown, `test names with an unknown scenario id: ${unknown.join(", ")}`).toEqual([]);
  });

  it("FR-11 the main browser scenarios (type filter, order, changing the type) are covered by a Playwright spec", () => {
    const e2e = idsInFiles(e2eSpecs(), "FR");
    for (const id of ["FR-07", "FR-08", "FR-11"]) expect(e2e.has(id), `${id} has no e2e test`).toBe(true);
  });
});

describe("full_report.feature part B has a test for every scenario", () => {
  it("FP-01 the feature file lists the scenarios FP-01 to FP-30", () => {
    expect([...featureIds("FP")].sort()).toEqual(numbered("FP", 30));
  });

  it("FP-01 every scenario id has at least one test (pytest or Vitest or Playwright) whose name contains it", () => {
    const covered = new Set([...idsInWebTestNames("FP"), ...idsInPytestNames("FP")]);
    const missing = featureIds("FP").filter((id) => !covered.has(id));
    expect(missing, `scenarios without a test: ${missing.join(", ")}`).toEqual([]);
  });

  it("FP-01 every FP id used in a Vitest or Playwright test name is a scenario of the feature file (no typos)", () => {
    const known = new Set(featureIds("FP"));
    const unknown = [...idsInWebTestNames("FP")].filter((id) => !known.has(id));
    expect(unknown, `test names with an unknown scenario id: ${unknown.join(", ")}`).toEqual([]);
  });

  it("FP-23 the browser scenarios (the 全文 label, opening and downloading the PDF) are covered by a Playwright spec", () => {
    const e2e = idsInFiles(e2eSpecs(), "FP");
    for (const id of ["FP-17", "FP-23"]) expect(e2e.has(id), `${id} has no e2e test`).toBe(true);
  });

  it("FP-30 the scenarios shown on screen each have a Vitest test", () => {
    const unit = idsInFiles(
      walk(path.join(WEB, "src")).filter((f) => /\.test\.tsx?$/.test(f) && path.basename(f) !== SELF),
      "FP",
    );
    for (const id of ["FP-17", "FP-18", "FP-19", "FP-20", "FP-23", "FP-27", "FP-30"]) {
      expect(unit.has(id), `${id} has no Vitest test`).toBe(true);
    }
  });
});

describe("full_report.feature part C has a test for every scenario", () => {
  const unitFiles = () => walk(path.join(WEB, "src")).filter((f) => /\.test\.tsx?$/.test(f) && path.basename(f) !== SELF);

  it("FG-01 the feature file lists the scenarios FG-01 to FG-25", () => {
    expect([...featureIds("FG")].sort()).toEqual(numbered("FG", 25));
  });

  it("FG-01 every scenario id has at least one test (pytest or Vitest or Playwright) whose name contains it", () => {
    const covered = new Set([...idsInWebTestNames("FG"), ...idsInPytestNames("FG")]);
    const missing = featureIds("FG").filter((id) => !covered.has(id));
    expect(missing, `scenarios without a test: ${missing.join(", ")}`).toEqual([]);
  });

  it("FG-01 every FG id used in a Vitest or Playwright test name is a scenario of the feature file (no typos)", () => {
    const known = new Set(featureIds("FG"));
    const unknown = [...idsInWebTestNames("FG")].filter((id) => !known.has(id));
    expect(unknown, `test names with an unknown scenario id: ${unknown.join(", ")}`).toEqual([]);
  });

  it("FG-08 the browser scenarios (the 待下載 count and filter, uploading to the same report) are covered by a Playwright spec", () => {
    const e2e = idsInFiles(e2eSpecs(), "FG");
    for (const id of ["FG-08", "FG-10"]) expect(e2e.has(id), `${id} has no e2e test`).toBe(true);
  });

  it("FG-25 the scenarios shown on screen each have a Vitest test", () => {
    const unit = idsInFiles(unitFiles(), "FG");
    const shown = ["FG-02", "FG-03", "FG-04", "FG-05", "FG-06", "FG-08", "FG-09", "FG-10", "FG-11", "FG-12", "FG-13", "FG-14", "FG-15",
      "FG-16", "FG-17", "FG-18", "FG-19", "FG-20", "FG-21", "FG-22", "FG-23", "FG-25"];
    for (const id of shown) expect(unit.has(id), `${id} has no Vitest test`).toBe(true);
  });
});
