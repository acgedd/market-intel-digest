import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { QUIET_REFRESH_TIMEOUT_MS } from "../lib/timeout";
import { LIST_ROUTE } from "../test/curateFetch";
import { installFetch } from "../test/fakeFetch";
import { CurateCounts } from "./CurateCounts";

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** A request that never answers, but rejects when it is aborted (like a real fetch). */
function hanging(signals: AbortSignal[]) {
  return (_url: URL, init: RequestInit) =>
    new Promise<Response>((_resolve, reject) => {
      if (init.signal) signals.push(init.signal);
      init.signal?.addEventListener("abort", () => reject(init.signal?.reason ?? new DOMException("aborted", "AbortError")));
    });
}

describe("CurateCounts (cleanup and logging)", () => {
  it("leaving the page aborts the three requests that are still on their way, and logs nothing", async () => {
    const signals: AbortSignal[] = [];
    installFetch({ [LIST_ROUTE]: hanging(signals) });
    const view = render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(signals).toHaveLength(3));
    expect(signals.every((s) => !s.aborted)).toBe(true);
    view.unmount();
    expect(signals.every((s) => s.aborted)).toBe(true);
    await new Promise((r) => setTimeout(r, 20));
    expect(errorSpy).not.toHaveBeenCalled();
  });

  it("a new refreshKey aborts the old requests and logs nothing for them", async () => {
    const signals: AbortSignal[] = [];
    installFetch({ [LIST_ROUTE]: hanging(signals) });
    const view = render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(signals).toHaveLength(3));
    view.rerender(<CurateCounts refreshKey={1} onPick={() => {}} />);
    await waitFor(() => expect(signals).toHaveLength(6));
    expect(signals.slice(0, 3).every((s) => s.aborted)).toBe(true);
    expect(signals.slice(3).every((s) => !s.aborted)).toBe(true);
    expect(errorSpy).not.toHaveBeenCalled();
    expect(screen.getByTestId("count-undecided")).toHaveTextContent("—");
  });

  it("a timeout is logged once per number (by withTimeout), not twice, and shows 「—」", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
    installFetch({ [LIST_ROUTE]: hanging([]) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await act(async () => {
      vi.advanceTimersByTime(QUIET_REFRESH_TIMEOUT_MS);
    });
    await waitFor(() => expect(errorSpy).toHaveBeenCalledTimes(3)); // one per number, no second line each
    expect(String(errorSpy.mock.calls[0][0])).toContain("curate-counts");
    expect(screen.getByTestId("count-undecided")).toHaveTextContent("—");
    expect(screen.getByTestId("count-this-week")).toHaveTextContent("—");
    expect(screen.getByTestId("count-adopted")).toHaveTextContent("—");
  });
});
