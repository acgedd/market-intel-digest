import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

/**
 * Every scenario of docs/features/ui_curate.feature (UC-01 ... UC-14) must have at least one test whose NAME starts
 * with its id, in a Vitest file (web/src) or a Playwright spec (web/e2e). The feature file is the spec for people;
 * this test is what keeps the tests in step with it (no pytest-bdd / playwright-bdd package, see CLAUDE.md).
 */

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const FEATURE = path.resolve(WEB, "..", "docs", "features", "ui_curate.feature");
const SELF = path.basename(fileURLToPath(import.meta.url));

function walk(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    return entry.isDirectory() ? walk(full) : [full];
  });
}

/** Scenario ids written in the feature file: `場景: UC-01 ...`. */
function featureIds(): string[] {
  const text = readFileSync(FEATURE, "utf8");
  const ids = [...text.matchAll(/^\s*場景:\s*(UC-\d+)\b/gm)].map((m) => m[1]);
  return [...new Set(ids)];
}

/** Ids at the start of a test name: it("UC-03 ..."), test("UC-03 ..."), it.each([...])("UC-03 ...", ...). */
const NAMED = /(?:\b(?:it|test)(?:\.\w+)*\s*\(|\)\s*\()\s*(["'`])(UC-\d+)(?!\d)/g;

function testFiles(): string[] {
  const unit = walk(path.join(WEB, "src")).filter((f) => /\.test\.tsx?$/.test(f) && path.basename(f) !== SELF);
  const e2e = walk(path.join(WEB, "e2e")).filter((f) => /\.spec\.ts$/.test(f));
  return [...unit, ...e2e];
}

function idsInTestNames(): Map<string, string[]> {
  const found = new Map<string, string[]>();
  for (const file of testFiles()) {
    const text = readFileSync(file, "utf8");
    for (const m of text.matchAll(NAMED)) {
      const list = found.get(m[2]) ?? [];
      list.push(path.relative(WEB, file).replaceAll("\\", "/"));
      found.set(m[2], list);
    }
  }
  return found;
}

describe("ui_curate.feature has a test for every scenario", () => {
  it("UC-01 the feature file lists the scenarios UC-01 to UC-14", () => {
    // sorted: UC-14 (已採用) sits with the other count-row scenarios, before UC-07
    const ids = [...featureIds()].sort();
    expect(ids).toEqual(Array.from({ length: 14 }, (_, i) => `UC-${String(i + 1).padStart(2, "0")}`));
  });

  it("UC-01 every scenario id has at least one test whose name starts with it", () => {
    const found = idsInTestNames();
    const missing = featureIds().filter((id) => !found.has(id));
    expect(missing, `scenarios without a test: ${missing.join(", ")}`).toEqual([]);
  });

  it("UC-01 every id used in a test name is a scenario of the feature file (no typos)", () => {
    const known = new Set(featureIds());
    const unknown = [...idsInTestNames().keys()].filter((id) => !known.has(id));
    expect(unknown, `test names with an unknown scenario id: ${unknown.join(", ")}`).toEqual([]);
  });

  it("UC-12 the browser scenarios (count row, cards, narrow screen) are covered by a Playwright spec", () => {
    const found = idsInTestNames();
    for (const id of ["UC-01", "UC-03", "UC-04", "UC-09", "UC-11", "UC-12", "UC-14"]) {
      expect(found.get(id)?.some((f) => f.startsWith("e2e/")), `${id} has no e2e test`).toBe(true);
    }
  });
});
