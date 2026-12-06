import { afterEach, describe, expect, it } from "vitest";
import { taipeiMonday } from "./week";

/**
 * ui_curate.feature UC-05: 「本週」 starts on the Monday of Taiwan time (Asia/Taipei, UTC+8, no daylight saving).
 * Every input is a fixed instant, so these tests do not depend on the time zone of the machine.
 * Calendar used below: 2026-11-30 is a Monday, 2026-12-06 a Sunday, 2026-12-07 a Monday.
 */

describe("taipeiMonday", () => {
  it("UC-05 Monday is computed in Taipei time: Sunday 23:59 (UTC Sunday 15:59) is still last Monday's week", () => {
    expect(taipeiMonday(new Date("2026-12-06T15:59:00Z"))).toBe("2026-11-30");
  });

  it("UC-05 Monday 00:00 Taipei (UTC Sunday 16:00) already starts the new week", () => {
    expect(taipeiMonday(new Date("2026-12-06T16:00:00Z"))).toBe("2026-12-07");
  });

  it("UC-05 a Wednesday noon in Taipei gives that week's Monday", () => {
    expect(taipeiMonday(new Date("2026-12-02T04:00:00Z"))).toBe("2026-11-30");
  });

  it("UC-05 on a Monday itself the answer is that day", () => {
    expect(taipeiMonday(new Date("2026-12-07T10:00:00Z"))).toBe("2026-12-07");
    expect(taipeiMonday(new Date("2026-11-30T00:00:00Z"))).toBe("2026-11-30"); // Taipei Monday 08:00
  });

  it("UC-05 UTC Sunday evening is already Monday in Taipei (the week must not start a day late)", () => {
    expect(taipeiMonday(new Date("2026-11-29T20:00:00Z"))).toBe("2026-11-30"); // Taipei Monday 04:00
  });

  it("UC-05 the week can start in the previous month or year", () => {
    expect(taipeiMonday(new Date("2026-01-01T00:00:00Z"))).toBe("2025-12-29"); // a Thursday
    expect(taipeiMonday(new Date("2026-03-01T00:00:00Z"))).toBe("2026-02-23"); // a Sunday in Taipei
  });

  it("UC-05 the answer is a plain YYYY-MM-DD", () => {
    expect(taipeiMonday(new Date("2026-12-02T04:00:00Z"))).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });
});

describe("taipeiMonday does not depend on the machine's time zone", () => {
  const original = process.env.TZ;
  afterEach(() => {
    if (original === undefined) delete process.env.TZ;
    else process.env.TZ = original;
  });

  // The two edge instants of UC-05, with the machine set to zones far away from Taipei.
  it.each(["UTC", "America/Los_Angeles", "Pacific/Auckland", "Asia/Tokyo"])(
    "UC-05 same answers with TZ=%s",
    (tz) => {
      process.env.TZ = tz;
      expect(taipeiMonday(new Date("2026-12-06T15:59:00Z"))).toBe("2026-11-30");
      expect(taipeiMonday(new Date("2026-12-06T16:00:00Z"))).toBe("2026-12-07");
      expect(taipeiMonday(new Date("2026-12-02T04:00:00Z"))).toBe("2026-11-30");
    },
  );
});
