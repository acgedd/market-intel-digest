import { readFileSync } from "node:fs";
import path from "node:path";
import { render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import PixelFlowBackground, { GRAYS } from "./PixelFlowBackground";

const putImageData = vi.fn();
const fakeCtx = {
  createImageData: (w: number, h: number) => ({ width: w, height: h, data: new Uint8ClampedArray(w * h * 4) }),
  putImageData,
};
let nextId = 0;
const raf = vi.fn(() => ++nextId);
const caf = vi.fn();

function setup(reduce: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: reduce && query.includes("prefers-reduced-motion"),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

beforeEach(() => {
  nextId = 0;
  putImageData.mockClear();
  raf.mockClear();
  caf.mockClear();
  vi.stubGlobal("requestAnimationFrame", raf);
  vi.stubGlobal("cancelAnimationFrame", caf);
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(fakeCtx as unknown as CanvasRenderingContext2D);
  Object.defineProperty(document, "hidden", { configurable: true, get: () => false });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("PixelFlowBackground", () => {
  it("(a) renders an aria-hidden canvas that takes no pointer events", () => {
    setup(false);
    const { container } = render(<PixelFlowBackground />);
    const canvas = container.querySelector('canvas[aria-hidden="true"]');
    expect(canvas).not.toBeNull();
    expect(canvas).toHaveClass("pointer-events-none", "fixed", "-z-10");
  });

  it("(b) with prefers-reduced-motion it draws one still frame and never starts the requestAnimationFrame loop", () => {
    setup(true);
    render(<PixelFlowBackground />);
    expect(putImageData).toHaveBeenCalledTimes(1);
    expect(raf).not.toHaveBeenCalled();
  });

  it("(c) unmounting cancels the loop and removes the resize listener", () => {
    setup(false);
    const removeListener = vi.spyOn(window, "removeEventListener");
    const { unmount } = render(<PixelFlowBackground />);
    expect(raf).toHaveBeenCalledTimes(1);
    unmount();
    expect(caf).toHaveBeenCalledWith(nextId);
    expect(removeListener).toHaveBeenCalledWith("resize", expect.any(Function));
  });

  it("(d) the darkest gray is the theme's canvas color, so the page edge does not show", () => {
    const css = readFileSync(path.resolve(__dirname, "../index.css"), "utf8");
    const canvasColor = css.match(/--color-canvas:\s*#([0-9a-fA-F]{6})/)![1].toLowerCase();
    const hex = GRAYS[0].map((n) => n.toString(16).padStart(2, "0")).join("");
    expect(hex).toBe(canvasColor);
  });
});
