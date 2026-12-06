import { describe, expect, it, vi } from "vitest";
import { taipeiMonday, taipeiMondayByOffset } from "./week";

// The fallback of taipeiMonday (used when the formatter gives no weekday): same answers as the Intl path.
const INSTANTS = [
  "2026-12-06T15:59:00Z", // Taipei Sunday 23:59
  "2026-12-06T16:00:00Z", // Taipei Monday 00:00
  "2026-12-02T04:00:00Z",
  "2026-12-07T10:00:00Z",
  "2026-11-29T20:00:00Z",
  "2026-01-01T00:00:00Z",
  "2026-03-01T00:00:00Z",
];

describe("taipeiMondayByOffset", () => {
  it.each(INSTANTS)("gives the same Monday as the Intl path for %s", (iso) => {
    expect(taipeiMondayByOffset(new Date(iso))).toBe(taipeiMonday(new Date(iso)));
  });

  it("the two edge instants of UC-05", () => {
    expect(taipeiMondayByOffset(new Date("2026-12-06T15:59:00Z"))).toBe("2026-11-30");
    expect(taipeiMondayByOffset(new Date("2026-12-06T16:00:00Z"))).toBe("2026-12-07");
  });
});

describe("taipeiMonday when the formatter gives no weekday", () => {
  it("falls back to the offset calculation instead of treating the day as a Monday", () => {
    const original = Intl.DateTimeFormat.prototype.formatToParts;
    const spy = vi.spyOn(Intl.DateTimeFormat.prototype, "formatToParts").mockImplementation(function (
      this: Intl.DateTimeFormat,
      date?: Date | number,
    ) {
      return original.call(this, date).filter((p) => p.type !== "weekday");
    });
    try {
      // a Wednesday: the wrong answer (treating it as a Monday) would be 2026-12-02
      expect(taipeiMonday(new Date("2026-12-02T04:00:00Z"))).toBe("2026-11-30");
      expect(taipeiMonday(new Date("2026-12-06T15:59:00Z"))).toBe("2026-11-30");
    } finally {
      spy.mockRestore();
    }
  });
});
