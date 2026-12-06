import { describe, expect, it } from "vitest";
import { isFramed } from "./framed";

/**
 * docs/features/csp_proxy.feature: the page must not be shown inside another site's iframe.
 * `isFramed` takes the window (or anything with `top` and `self`) so the tests need no real iframe.
 */

describe("isFramed", () => {
  it("C-07 a page opened directly (top is itself) is not framed", () => {
    const win = {} as { top: unknown; self: unknown };
    win.top = win;
    win.self = win;
    expect(isFramed(win as unknown as Window)).toBe(false);
  });

  it("C-07 the real test window is not framed", () => {
    expect(isFramed(window)).toBe(false);
  });

  it("C-06 a page inside an iframe (top is another window) is framed", () => {
    const self = {};
    expect(isFramed({ top: {}, self } as unknown as Window)).toBe(true);
  });

  it("C-06 a missing top (null) counts as framed", () => {
    expect(isFramed({ top: null, self: {} } as unknown as Window)).toBe(true);
  });

  it("C-08 reading top throws (the browser does not allow it): counted as framed", () => {
    const win = {
      self: {},
      get top(): Window {
        throw new DOMException("Blocked a frame from accessing a cross-origin frame.", "SecurityError");
      },
    };
    expect(isFramed(win as unknown as Window)).toBe(true);
  });
});
