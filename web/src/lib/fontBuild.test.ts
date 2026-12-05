import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { stripWoffFallback } from "../../fontWoff2Only";

const SRC =
  "src: url(./files/noto-sans-tc-0-500-normal.woff2) format('woff2'), url(./files/noto-sans-tc-0-500-normal.woff) format('woff');";

describe("font build: woff2 only", () => {
  it("keeps the woff2 url and removes the woff fallback", () => {
    const out = stripWoffFallback(SRC);
    expect(out).toBe("src: url(./files/noto-sans-tc-0-500-normal.woff2) format('woff2');");
    expect(out).toContain(".woff2");
    expect(out).not.toMatch(/\.woff\)/);
    expect(out).not.toContain("format('woff')");
  });

  it("also handles double quotes and leaves other rules alone", () => {
    const css = `a{color:red}\n@font-face{src:url(x.woff2) format("woff2"),url("x.woff") format("woff");}`;
    expect(stripWoffFallback(css)).toBe(`a{color:red}\n@font-face{src:url(x.woff2) format("woff2");}`);
    expect(stripWoffFallback("b{c:d}")).toBe("b{c:d}");
  });

  it("every src of the real package CSS keeps woff2 and loses woff", () => {
    for (const weight of ["500", "600"]) {
      const file = resolve(process.cwd(), `node_modules/@fontsource/noto-sans-tc/${weight}.css`);
      const out = stripWoffFallback(readFileSync(file, "utf-8"));
      expect(out).toContain(".woff2");
      expect(out).not.toMatch(/\.woff\)/);
    }
  });
});
