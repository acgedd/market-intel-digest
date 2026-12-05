import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { blend, contrastRatio } from "./contrast";

// Read the file itself (npm test runs in web/): vitest does not give the real text of a .css import.
const css = readFileSync(resolve(process.cwd(), "src/index.css"), "utf-8");

const EXPECTED: Record<string, string> = {
  canvas: "#1C1C1B",
  surface: "#232322",
  fg: "#EEEDE9",
  "fg-sub": "#B5B4AE",
  line: "rgb(255 255 255 / .07)",
  "line-strong": "rgb(255 255 255 / .16)",
  chip: "rgb(255 255 255 / .06)",
  sage: "#A9B59B",
  sand: "#C8B48E",
  danger: "#E3B4AE",
  "danger-base": "#C2908A",
  warn: "#E2C99A",
  "warn-base": "#C8A86E",
  focus: "rgb(238 237 233 / .7)",
};

function token(name: string): string {
  const m = css.match(new RegExp(`--color-${name}:\\s*([^;]+);`));
  if (!m) throw new Error(`index.css has no --color-${name}`);
  return m[1].trim();
}

describe("theme tokens (index.css @theme)", () => {
  it.each(Object.entries(EXPECTED))("--color-%s is %s", (name, value) => {
    expect(token(name)).toBe(value);
  });

  it("defines the title font and the dark colour scheme", () => {
    expect(css).toMatch(/--font-title:\s*"Noto Sans TC",\s*var\(--font-sans\)/);
    expect(css).toContain("color-scheme: dark");
    expect(css).toContain("prefers-reduced-motion");
  });

  it("has a thin scrollbar", () => {
    expect(css).toContain("scrollbar-width: thin");
    expect(css).toContain("rgba(255, 255, 255, 0.12)");
  });
});

describe("contrast ratios (at least 4.5:1)", () => {
  const MIN = 4.5;
  const text = ["fg", "fg-sub", "danger", "warn", "sage", "sand"];

  it("contrast helpers are correct", () => {
    expect(contrastRatio("#000000", "#FFFFFF")).toBeCloseTo(21, 1);
    expect(contrastRatio("#777777", "#777777")).toBeCloseTo(1, 5);
    expect(blend("#FFFFFF", "#000000", 0.5)).toBe("#808080");
    expect(blend("#FF0000", "#000000", 1)).toBe("#FF0000");
    expect(blend("#FF0000", "#000000", 0)).toBe("#000000");
  });

  for (const bg of ["canvas", "surface"]) {
    for (const name of text) {
      it(`${name} on ${bg}`, () => {
        expect(contrastRatio(token(name), token(bg))).toBeGreaterThanOrEqual(MIN);
      });
    }
  }

  it("danger text on the danger alert background (20% on canvas)", () => {
    expect(contrastRatio(token("danger"), blend(token("danger-base"), token("canvas"), 0.2))).toBeGreaterThanOrEqual(MIN);
  });

  it("warn text on the warn alert background (18% on canvas)", () => {
    expect(contrastRatio(token("warn"), blend(token("warn-base"), token("canvas"), 0.18))).toBeGreaterThanOrEqual(MIN);
  });

  it("chip text on the card (danger and warn chips 16% on surface; sage and sand chips 14% on surface)", () => {
    expect(contrastRatio(token("danger"), blend(token("danger-base"), token("surface"), 0.16))).toBeGreaterThanOrEqual(MIN);
    expect(contrastRatio(token("warn"), blend(token("warn-base"), token("surface"), 0.16))).toBeGreaterThanOrEqual(MIN);
    expect(contrastRatio(token("sage"), blend(token("sage"), token("surface"), 0.14))).toBeGreaterThanOrEqual(MIN);
    expect(contrastRatio(token("sand"), blend(token("sand"), token("surface"), 0.14))).toBeGreaterThanOrEqual(MIN);
  });

  it("faded card (opacity 85% over the canvas): primary, secondary, danger and warn text stay readable", () => {
    const bg = blend(token("surface"), token("canvas"), 0.85);
    for (const name of ["fg", "fg-sub", "danger", "warn"]) {
      const fg = blend(token(name), token("canvas"), 0.85);
      expect(contrastRatio(fg, bg), name).toBeGreaterThanOrEqual(MIN);
    }
  });

  // UC-10: the chips are text on the card too. The whole card (chip background included) is blended with the canvas.
  it.each([
    ["danger", "danger-base", 0.16],
    ["warn", "warn-base", 0.16],
    ["sage", "sage", 0.14],
    ["sand", "sand", 0.14],
  ])("faded card (opacity 85%%): the %s chip text on its chip background stays readable", (name, base, alpha) => {
    const chipBg = blend(token(base), token("surface"), alpha);
    const fadedBg = blend(chipBg, token("canvas"), 0.85);
    const fadedFg = blend(token(name), token("canvas"), 0.85);
    expect(contrastRatio(fadedFg, fadedBg), name).toBeGreaterThanOrEqual(MIN);
  });
});
