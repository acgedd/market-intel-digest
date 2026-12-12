import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

/**
 * Every scenario of docs/features/full_report.feature part A (FR-01 ... FR-19) must have at least one test whose NAME
 * contains its id: pytest in tests/ (backend and API), Vitest in web/src, or a Playwright spec in web/e2e. The FP and FG
 * scenarios of parts B and C come later. The feature file is the spec for people; this test keeps the tests in step with
 * it (no pytest-bdd / playwright-bdd package).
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

/** Scenario ids written in the feature file: `場景: FR-01 ...` and `場景大綱: FR-02 ...`. */
function featureIds(): string[] {
  const text = readFileSync(FEATURE, "utf8");
  return [...new Set([...text.matchAll(/^\s*場景(?:大綱)?:\s*(FR-\d+)\b/gm)].map((m) => m[1]))];
}

/** Ids in a Vitest / Playwright test name: it("FR-03 ..."), test("FR-03 ..."), it.each([...])("FR-03 ...", ...). */
const NAMED = /(?:\b(?:it|test)(?:\.\w+)*\s*\(|\)\s*\()\s*(["'`])(FR-\d+)(?!\d)/g;

function idsInWebTestNames(): Set<string> {
  const files = [
    ...walk(path.join(WEB, "src")).filter((f) => /\.test\.tsx?$/.test(f) && path.basename(f) !== SELF),
    ...walk(path.join(WEB, "e2e")).filter((f) => /\.spec\.ts$/.test(f)),
  ];
  const found = new Set<string>();
  for (const file of files) for (const m of readFileSync(file, "utf8").matchAll(NAMED)) found.add(m[2]);
  return found;
}

/** `def test_fr07_...` in tests/*.py (the id as `fr07` in the name). */
function idsInPytestNames(): Set<string> {
  const found = new Set<string>();
  for (const file of walk(path.join(ROOT, "tests")).filter((f) => /test_[^/\\]*\.py$/.test(f))) {
    for (const m of readFileSync(file, "utf8").matchAll(/^\s*(?:async\s+)?def\s+(test_\w+)/gm)) {
      for (const id of m[1].toLowerCase().matchAll(/(?:^|_)fr(\d{2})(?=_|$)/g)) found.add(`FR-${id[1]}`);
    }
  }
  return found;
}

describe("full_report.feature part A has a test for every scenario", () => {
  it("FR-01 the feature file lists the scenarios FR-01 to FR-19", () => {
    expect([...featureIds()].sort()).toEqual(Array.from({ length: 19 }, (_, i) => `FR-${String(i + 1).padStart(2, "0")}`));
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
    const e2e = new Set<string>();
    for (const file of walk(path.join(WEB, "e2e")).filter((f) => /\.spec\.ts$/.test(f))) {
      for (const m of readFileSync(file, "utf8").matchAll(NAMED)) e2e.add(m[2]);
    }
    for (const id of ["FR-07", "FR-08", "FR-11"]) expect(e2e.has(id), `${id} has no e2e test`).toBe(true);
  });
});
