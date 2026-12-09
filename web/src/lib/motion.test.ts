import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { DUR, EASE_OUT, NUMBER_ENTER, PAGE_ENTER, SIDEBAR_MOTION, STAGGER_CARDS, STAGGER_STEP, TICK_MS, TOAST_MOTION, TOAST_MS } from "./motion";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const css = readFileSync(path.join(SRC, "index.css"), "utf8");

describe("motion values", () => {
  it("M-16 every duration is 0.15 to 0.25 s and there is one decelerating curve", () => {
    for (const d of Object.values(DUR)) {
      expect(d).toBeGreaterThanOrEqual(0.15);
      expect(d).toBeLessThanOrEqual(0.25);
    }
    expect(EASE_OUT).toEqual([0.16, 1, 0.3, 1]);
    for (const preset of [PAGE_ENTER, TOAST_MOTION, NUMBER_ENTER, SIDEBAR_MOTION]) {
      expect(Object.values(DUR)).toContain(preset.transition.duration);
      expect(preset.transition.ease).toEqual(EASE_OUT);
    }
    expect(Object.values(DUR)).toContain(TOAST_MOTION.exit.transition.duration);
  });

  it("M-16 the CSS fade-in uses the same length and curve, and the reduced-motion rule still turns CSS animation off", () => {
    expect(css).toContain("--animate-fade-in: fade-in 0.2s cubic-bezier(0.16, 1, 0.3, 1)");
    expect(css).toMatch(/prefers-reduced-motion: reduce[\s\S]*animation: none !important/);
  });

  it("M-16 the page moves 4px, the first 10 cards stagger 0.02 s, toasts stay 3 s, the check 1.5 s", () => {
    expect(PAGE_ENTER.initial).toEqual({ opacity: 0, y: 4 });
    expect(STAGGER_CARDS).toBe(10);
    expect(STAGGER_STEP).toBe(0.02);
    expect(TOAST_MS).toBe(3000);
    expect(TICK_MS).toBe(1500);
  });

  it("M-15 nothing uses the parts of motion that insert a <style> element (popLayout, AnimateView), so style-src 'self' holds", () => {
    const files: string[] = [];
    const walk = (dir: string) => {
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(full);
        else if (/\.tsx?$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name)) files.push(full);
      }
    };
    walk(SRC);
    const bad = files.filter((f) => /popLayout|AnimateView|from "motion\/react-client"/.test(readFileSync(f, "utf8")));
    expect(bad).toEqual([]);
    // and the full `motion.*` components are refused at run time by <LazyMotion strict> in App.tsx
    expect(readFileSync(path.join(SRC, "App.tsx"), "utf8")).toMatch(/<LazyMotion features=\{domAnimation\} strict>/);
  });
});
