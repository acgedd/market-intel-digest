/**
 * L-12: the interface code has no Chinese of its own. Every UI text comes from the catalog (web/src/lib/i18n/zh.ts and
 * en.ts). Same idea as ui.test.ts, which keeps colour names out of the components: this one keeps Chinese out.
 *
 * Scanned: web/src/pages, web/src/components, web/src/nav.ts, web/src/lib/steps.ts, web/src/lib/badges.ts, and the lib
 * modules that build messages (api.ts, auth.tsx, notices.tsx, format.ts, ...; list in the last test).
 * Not scanned: test files, web/src/test/, and web/src/lib/i18n/ (that is where the Chinese belongs).
 * Comments are allowed to be Chinese: they are removed before the scan.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { CJK } from "../../test/i18nContract";

const SRC = resolve(process.cwd(), "src");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) return files(full);
    return /\.(ts|tsx)$/.test(name) ? [full] : [];
  });
}

const isTest = (path: string) => /\.test\.(ts|tsx)$/.test(path);
const rel = (path: string) => relative(SRC, path).replace(/\\/g, "/");

/** Source with comments blanked out (keeps line numbers). Strings that contain // or /* are kept by the tokenizer. */
function withoutComments(source: string): string {
  let out = "";
  let i = 0;
  while (i < source.length) {
    const c = source[i];
    const next = source[i + 1];
    if (c === "/" && next === "/") {
      while (i < source.length && source[i] !== "\n") i++;
    } else if (c === "/" && next === "*") {
      const end = source.indexOf("*/", i + 2);
      const stop = end < 0 ? source.length : end + 2;
      out += source.slice(i, stop).replace(/[^\n]/g, " ");
      i = stop;
    } else if (c === '"' || c === "'" || c === "`") {
      const quote = c;
      let j = i + 1;
      while (j < source.length && source[j] !== quote) {
        if (source[j] === "\\") j++;
        else if (quote !== "`" && source[j] === "\n") break;
        j++;
      }
      out += source.slice(i, j + 1);
      i = j + 1;
    } else {
      out += c;
      i++;
    }
  }
  return out;
}

const scanned = files(SRC).filter((f) => !isTest(f) && !rel(f).startsWith("test/") && !rel(f).startsWith("lib/i18n/"));

describe("no Chinese in the interface code (L-12)", () => {
  it("L-12 the scan covers the pages, the components, nav, steps and badges", () => {
    const names = scanned.map(rel);
    for (const must of ["nav.ts", "lib/steps.ts", "lib/badges.ts", "pages/CuratePage.tsx", "components/Layout.tsx", "components/FramedNotice.tsx"]) {
      expect(names, must).toContain(must);
    }
    expect(names.filter((n) => n.startsWith("pages/")).length).toBeGreaterThanOrEqual(8);
    expect(names.filter((n) => n.startsWith("components/")).length).toBeGreaterThanOrEqual(10);
  });

  it("L-12 the Chinese-text helper really removes comments and keeps strings (guard for this test itself)", () => {
    const sample = ['const a = "中文"; // 註解', "/* 區塊 */ const b = 'x';", 'const c = "http://x/*y*/";'].join("\n");
    const cleaned = withoutComments(sample);
    expect(cleaned).toContain("中文");
    expect(cleaned).not.toContain("註解");
    expect(cleaned).not.toContain("區塊");
    expect(cleaned).toContain("http://x/*y*/");
  });

  const lines = scanned.flatMap((path) =>
    withoutComments(readFileSync(path, "utf-8"))
      .split("\n")
      .map((text, i) => ({ file: rel(path), line: i + 1, text }))
      .filter((l) => CJK.test(l.text)),
  );

  it("L-12 pages and components: no Chinese outside comments", () => {
    const bad = lines.filter((l) => l.file.startsWith("pages/") || l.file.startsWith("components/")).map((l) => `${l.file}:${l.line}: ${l.text.trim().slice(0, 100)}`);
    expect(bad).toEqual([]);
  });

  it("L-12 nav.ts, steps.ts and badges.ts: no Chinese outside comments (they give keys, not texts)", () => {
    const bad = lines.filter((l) => ["nav.ts", "lib/steps.ts", "lib/badges.ts"].includes(l.file)).map((l) => `${l.file}:${l.line}: ${l.text.trim().slice(0, 100)}`);
    expect(bad).toEqual([]);
  });

  // lib modules that build messages shown on screen. Not listed on purpose: reportFilters.ts and curateFilters.ts (the
  // fixed data values 高/中/低/業務/... that the address and the API use, D6) and newsletterMarkdown.ts (the newsletter
  // content, D5): Chinese there is data, not interface.
  const MESSAGE_MODULES = ["lib/api.ts", "lib/auth.tsx", "lib/notices.tsx", "lib/format.ts", "lib/activityStream.ts", "lib/clipboard.ts", "lib/timeout.ts", "lib/week.ts", "lib/curateCounts.ts", "App.tsx", "main.tsx"];

  it("L-12 the modules that build messages (api, auth, notices, format, ...): no Chinese outside comments", () => {
    const bad = lines.filter((l) => MESSAGE_MODULES.includes(l.file)).map((l) => `${l.file}:${l.line}: ${l.text.trim().slice(0, 100)}`);
    expect(bad).toEqual([]);
  });
});
