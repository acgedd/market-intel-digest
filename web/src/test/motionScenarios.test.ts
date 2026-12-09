import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

/**
 * Every scenario of docs/features/motion.feature (M-01 ... M-16) must have at least one test whose NAME starts
 * with its id, in a Vitest file (web/src) or a Playwright spec (web/e2e). The feature file is the spec for people;
 * this test is what keeps the tests in step with it (no pytest-bdd / playwright-bdd package).
 */

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const FEATURE = path.resolve(WEB, "..", "docs", "features", "motion.feature");
const SELF = path.basename(fileURLToPath(import.meta.url));

function walk(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    return entry.isDirectory() ? walk(full) : [full];
  });
}

/** Scenario ids written in the feature file: `場景: M-01 ...`. */
function featureIds(): string[] {
  const text = readFileSync(FEATURE, "utf8");
  const ids = [...text.matchAll(/^\s*場景:\s*(M-\d+)\b/gm)].map((m) => m[1]);
  return [...new Set(ids)];
}

/** Ids at the start of a test name: it("M-03 ..."), test("M-03 ..."), it.each([...])("M-03 ...", ...). */
const NAMED = /(?:\b(?:it|test)(?:\.\w+)*\s*\(|\)\s*\()\s*(["'`])(M-\d+)(?!\d)/g;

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

const VERIFY_SCRIPT = path.resolve(WEB, "..", "scripts", "verify_csp_browser.mjs");

describe("motion.feature has a test for every scenario", () => {
  it("M-16 the feature file lists the scenarios M-01 to M-17 (M-17, the side menu, added 2026-12-09)", () => {
    const ids = [...featureIds()].sort();
    expect(ids).toEqual(Array.from({ length: 17 }, (_, i) => `M-${String(i + 1).padStart(2, "0")}`));
  });

  it("M-16 every scenario id has at least one test whose name starts with it", () => {
    const found = idsInTestNames();
    const missing = featureIds().filter((id) => !found.has(id));
    expect(missing, `scenarios without a test: ${missing.join(", ")}`).toEqual([]);
  });

  it("M-16 every id used in a test name is a scenario of the feature file (no typos)", () => {
    const known = new Set(featureIds());
    const unknown = [...idsInTestNames().keys()].filter((id) => !known.has(id));
    expect(unknown, `test names with an unknown scenario id: ${unknown.join(", ")}`).toEqual([]);
  });

  it("M-12 the browser scenarios (merged toast, settings, reduced motion, phone width) are covered by a Playwright spec", () => {
    const found = idsInTestNames();
    for (const id of ["M-02", "M-09", "M-12", "M-13"]) {
      expect(found.get(id)?.some((f) => f.startsWith("e2e/")), `${id} has no e2e test`).toBe(true);
    }
  });

  it("M-15 the deploy browser check presses 採用 under the real CSP (scripts/verify_csp_browser.mjs)", () => {
    expect(readFileSync(VERIFY_SCRIPT, "utf8")).toMatch(/step\("M-15 /);
  });
});
