import { describe, expect, it } from "vitest";
import { formatCost, formatDate, formatDateTime, formatTime } from "./format";

describe("format", () => {
  it("UTC times are shown in Taipei time", () => {
    expect(formatDateTime("2026-11-26T14:15:00Z")).toBe("2026-11-26 22:15");
    expect(formatDateTime("2026-12-31T16:30:00Z")).toBe("2027-01-01 00:30");
    expect(formatTime("2026-11-26T14:15:08Z")).toBe("22:15:08");
    expect(formatDateTime(null)).toBe("—");
    expect(formatDateTime("not a time")).toBe("not a time");
  });

  it("date-only fields are not shifted by the time zone", () => {
    expect(formatDate("2026-01-01")).toBe("2026-01-01");
    expect(formatDate(null)).toBe("—");
  });

  it("cost: US$ with up to 6 decimals", () => {
    expect(formatCost(0.021)).toBe("US$0.021");
    expect(formatCost(1.5)).toBe("US$1.50");
    expect(formatCost(0)).toBe("US$0.00");
    expect(formatCost(0.0000123)).toBe("US$0.000012");
    expect(formatCost(null)).toBe("—");
  });
});
