import { describe, expect, it } from "vitest";
import { DEFAULT_PAGE, loginPath, safeNext } from "./nextPath";

describe("safeNext", () => {
  it("accepts same-site paths", () => {
    expect(safeNext("/reports?x=1")).toBe("/reports?x=1");
    expect(safeNext("/reports/16")).toBe("/reports/16");
  });

  it.each([
    [null],
    [""],
    ["//evil.com"],
    ["https://evil.com"],
    ["/\\evil.com"],
    ["evil.com/reports"],
    ["/reports\nx"],
    ["/login"],
    ["/login?next=/reports"],
  ])("rejects %j", (raw) => {
    expect(safeNext(raw)).toBe(DEFAULT_PAGE);
  });
});

describe("loginPath", () => {
  it("remembers the current page", () => {
    expect(loginPath("/reports?topic=MT-08")).toBe("/login?next=%2Freports%3Ftopic%3DMT-08");
    expect(loginPath("/activity")).toBe("/login?next=%2Factivity");
  });

  it("does not remember unsafe or login paths", () => {
    expect(loginPath("//evil.com")).toBe("/login");
    expect(loginPath("/login")).toBe("/login");
  });
});
