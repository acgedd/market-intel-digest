import { describe, expect, it } from "vitest";
import { row } from "../test/fakeEventSource";
import { MAX_ROWS, addNewer, addOlder } from "./activityBuffer";

const ids = (rows: { id: number }[]) => rows.map((r) => r.id);

describe("activity buffer", () => {
  it("new rows go on top; the same id is kept once", () => {
    const start = addOlder([], [row(3), row(2), row(1)]);
    expect(ids(addNewer(start, [row(4), row(3), row(5)]))).toEqual([5, 4, 3, 2, 1]);
  });

  it(`keeps at most ${MAX_ROWS} rows, dropping the oldest`, () => {
    const many = Array.from({ length: MAX_ROWS }, (_, i) => row(i + 1));
    const after = addNewer(addOlder([], many), [row(MAX_ROWS + 1), row(MAX_ROWS + 2)]);
    expect(after).toHaveLength(MAX_ROWS);
    expect(after[0].id).toBe(MAX_ROWS + 2);
    expect(after.at(-1)?.id).toBe(3);
  });

  it("older rows go at the bottom and are not cut", () => {
    const many = Array.from({ length: MAX_ROWS }, (_, i) => row(i + 101));
    const after = addOlder(addOlder([], many), [row(100), row(99), row(100)]);
    expect(after).toHaveLength(MAX_ROWS + 2);
    expect(ids(after.slice(-2))).toEqual([100, 99]);
  });
});
