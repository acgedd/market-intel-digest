import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FakeEventSource, row } from "../test/fakeEventSource";
import { ActivityStream, type AuthCheck, type StreamStatus } from "./activityStream";
import type { ActivityRow } from "./types";

beforeEach(() => {
  FakeEventSource.reset();
  vi.useFakeTimers();
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.useRealTimers());

function setup(auth: AuthCheck = "ok", afterId: number | null = 2, runId: string | null = null) {
  const got: ActivityRow[] = [];
  const statuses: [StreamStatus, string | undefined][] = [];
  const onLogout = vi.fn();
  const checkAuth = vi.fn(async () => auth);
  const health = { up: true };
  const probe = vi.fn(async () => health.up);
  const stream = new ActivityStream({
    afterId,
    runId,
    onRow: (r) => got.push(r),
    onStatus: (s, d) => statuses.push([s, d]),
    onLogout,
    checkAuth,
    probe,
    createSource: (url) => new FakeEventSource(url),
  });
  stream.start();
  return { stream, got, statuses, onLogout, checkAuth, probe, health };
}

const ids = (rows: ActivityRow[]) => rows.map((r) => r.id);

describe("ActivityStream", () => {
  it("starts after the last loaded row and passes the run filter", () => {
    setup("ok", 41, "abc123");
    expect(FakeEventSource.last().params.get("after_id")).toBe("41");
    expect(FakeEventSource.last().params.get("run_id")).toBe("abc123");
  });

  it("no loaded rows: no after_id (the backend starts from the newest row)", () => {
    setup("ok", null);
    expect(FakeEventSource.last().params.has("after_id")).toBe(false);
  });

  it("browser auto-reconnect: rows sent again are dropped, nothing is lost", () => {
    const { got, statuses } = setup();
    const es = FakeEventSource.last();
    es.open();
    es.activity(row(3));
    es.activity(row(4));
    es.drop(false); // browser retries by itself with Last-Event-ID
    expect(statuses.at(-1)?.[0]).toBe("reconnecting");
    es.open();
    es.activity(row(4)); // overlap
    es.activity(row(5));
    expect(ids(got)).toEqual([3, 4, 5]);
    expect(FakeEventSource.instances).toHaveLength(1);
    expect(statuses.at(-1)?.[0]).toBe("open");
  });

  it("connection closed: checks login, reconnects after 3 s from the last row, no duplicates, no gaps", async () => {
    const { got, checkAuth } = setup();
    const first = FakeEventSource.last();
    first.open();
    first.activity(row(3));
    first.activity(row(4));
    first.drop(true); // e.g. backend restarted: EventSource gives up
    expect(first.closed).toBe(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(checkAuth).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(2999);
    expect(FakeEventSource.instances).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    const second = FakeEventSource.last();
    expect(FakeEventSource.instances).toHaveLength(2);
    expect(second.params.get("after_id")).toBe("4");
    second.open();
    second.activity(row(4)); // the backend may resend the boundary row
    second.activity(row(5));
    second.activity(row(6));
    first.activity(row(99)); // a late event from the closed connection is ignored
    expect(ids(got)).toEqual([3, 4, 5, 6]);
  });

  it("backend gone but the connection looks open (a proxy keeps it): health check fails, reconnects from the last row", async () => {
    const { got, health, probe } = setup();
    const first = FakeEventSource.last();
    first.open();
    first.activity(row(3));
    await vi.advanceTimersByTimeAsync(20000);
    expect(probe).toHaveBeenCalledTimes(1);
    expect(FakeEventSource.instances).toHaveLength(1); // backend answers: nothing happens
    health.up = false; // backend stopped; no error event reaches the browser
    await vi.advanceTimersByTimeAsync(20000);
    expect(first.closed).toBe(true);
    health.up = true; // backend back
    await vi.advanceTimersByTimeAsync(3000);
    const second = FakeEventSource.last();
    expect(FakeEventSource.instances).toHaveLength(2);
    expect(second.params.get("after_id")).toBe("3");
    second.open();
    second.activity(row(4)); // written while the backend was down
    second.activity(row(5));
    expect(got.map((r) => r.id)).toEqual([3, 4, 5]);
  });

  it("no health checks before the connection opens or after stop", async () => {
    const { stream, probe } = setup();
    await vi.advanceTimersByTimeAsync(60000);
    expect(probe).not.toHaveBeenCalled();
    FakeEventSource.last().open();
    stream.stop();
    await vi.advanceTimersByTimeAsync(60000);
    expect(probe).not.toHaveBeenCalled();
  });

  it("waits 3, 6, 12, 30, 30 s between attempts while it keeps failing", async () => {
    setup();
    const waits: number[] = [];
    for (let i = 0; i < 5; i++) {
      FakeEventSource.last().drop(true);
      await vi.advanceTimersByTimeAsync(0);
      const before = FakeEventSource.instances.length;
      let waited = 0;
      while (FakeEventSource.instances.length === before) {
        await vi.advanceTimersByTimeAsync(1000);
        waited += 1000;
      }
      waits.push(waited);
    }
    expect(waits).toEqual([3000, 6000, 12000, 30000, 30000]);
  });

  it("hints at too many connections after 3 failed attempts while still logged in", async () => {
    const { statuses } = setup();
    for (let i = 0; i < 3; i++) {
      FakeEventSource.last().drop(true);
      await vi.advanceTimersByTimeAsync(0);
      await vi.advanceTimersByTimeAsync(30000);
    }
    expect(statuses.some(([, d]) => d?.includes("連線太多"))).toBe(true);
  });

  it("a successful reconnect resets the waiting time", async () => {
    setup();
    FakeEventSource.last().drop(true);
    await vi.advanceTimersByTimeAsync(3000);
    FakeEventSource.last().open();
    FakeEventSource.last().drop(true);
    await vi.advanceTimersByTimeAsync(2999);
    const n = FakeEventSource.instances.length;
    await vi.advanceTimersByTimeAsync(1);
    expect(FakeEventSource.instances.length).toBe(n + 1);
  });

  it("closed and logged out: goes to the login page, no reconnect", async () => {
    const { onLogout } = setup("unauthorized");
    FakeEventSource.last().drop(true);
    await vi.advanceTimersByTimeAsync(60000);
    expect(onLogout).toHaveBeenCalledTimes(1);
    expect(FakeEventSource.instances).toHaveLength(1);
  });

  it("`logout` event from the backend: closes and goes to the login page", () => {
    const { onLogout } = setup();
    const es = FakeEventSource.last();
    es.named("logout", { detail: "登入已過期或已登出" });
    expect(es.closed).toBe(true);
    expect(onLogout).toHaveBeenCalledTimes(1);
  });

  it("`error` event from the backend: shown as failed, no automatic retry; the button reconnects", async () => {
    const { stream, statuses } = setup();
    const es = FakeEventSource.last();
    es.activity(row(7));
    es.named("error", { detail: "即時動態發生錯誤，已記錄。請重新整理" });
    expect(statuses.at(-1)).toEqual(["failed", "即時動態發生錯誤，已記錄。請重新整理"]);
    await vi.advanceTimersByTimeAsync(120000);
    expect(FakeEventSource.instances).toHaveLength(1);
    stream.reconnectNow();
    expect(FakeEventSource.instances).toHaveLength(2);
    expect(FakeEventSource.last().params.get("after_id")).toBe("7");
  });

  it("stop closes the connection and cancels a waiting reconnect", async () => {
    const { stream } = setup();
    FakeEventSource.last().drop(true);
    await vi.advanceTimersByTimeAsync(0);
    stream.stop();
    await vi.advanceTimersByTimeAsync(60000);
    expect(FakeEventSource.instances).toHaveLength(1);
  });
});
