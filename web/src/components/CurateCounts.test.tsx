import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { countApiQuery, countFilters } from "../lib/curateCounts";
import { DEFAULT_CURATE_FILTERS, toCurateApiQuery } from "../lib/curateFilters";
import { QUIET_REFRESH_TIMEOUT_MS } from "../pages/CuratePage";
import { LIST_ROUTE, fixedCounts } from "../test/curateFetch";
import { installFetch, json, type FakeHandler } from "../test/fakeFetch";
import { curationPage } from "../test/samples";
import { CurateCounts } from "./CurateCounts";

/**
 * ui_curate.feature: the count row under the page title, 「待挑選 N　本週新增 N」 (UC-01, UC-02, UC-03, UC-04, UC-06, UC-07),
 * and 「已採用 N」 (UC-14).
 * The component takes no filters: its two numbers never depend on what the list below is filtered by.
 * "Now" is frozen (Wednesday 12:00 in Taipei), so the Monday of the week is 2026-11-30.
 */

const WEDNESDAY = new Date("2026-12-02T04:00:00Z");
const MONDAY = "2026-11-30";
const ALL = "/api/curation/reports";

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const undecided = () => screen.getByTestId("count-undecided");
const thisWeek = () => screen.getByTestId("count-this-week");

function deferred() {
  const box: { release: (r: Response) => void } = { release: () => {} };
  const promise = new Promise<Response>((resolve) => (box.release = resolve));
  return { box, promise };
}

function freezeDate() {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(WEDNESDAY);
}

describe("countFilters and countApiQuery", () => {
  it("UC-03 countFilters(undecided) is the default filters with 決定 = 還沒決定", () => {
    expect(countFilters("undecided", WEDNESDAY)).toEqual({ ...DEFAULT_CURATE_FILTERS, decision: "undecided" });
    expect(DEFAULT_CURATE_FILTERS.decision).toBeNull(); // the shared default is not changed
  });

  it("UC-04 countFilters(thisWeek) is the default filters with 找到日期 from this Monday", () => {
    expect(countFilters("thisWeek", WEDNESDAY)).toEqual({
      ...DEFAULT_CURATE_FILTERS,
      dateField: "found",
      from: MONDAY,
    });
    expect(DEFAULT_CURATE_FILTERS.from).toBeNull();
  });

  it("UC-05 countFilters(thisWeek) takes the Monday of Taipei time at the given instant", () => {
    expect(countFilters("thisWeek", new Date("2026-12-06T15:59:00Z")).from).toBe("2026-11-30");
    expect(countFilters("thisWeek", new Date("2026-12-06T16:00:00Z")).from).toBe("2026-12-07");
  });

  it("UC-02 countApiQuery is the list query of those filters with page_size=1 (no topic, source or other filter)", () => {
    for (const kind of ["undecided", "thisWeek"] as const) {
      const q = new URLSearchParams(countApiQuery(kind, WEDNESDAY));
      expect(q.get("page_size")).toBe("1");
      expect(q.get("page")).toBe("1");
      expect(q.getAll("relevance")).toEqual(["高", "中"]);
      for (const name of ["topic", "source", "primary_reader", "category", "date_to", "summarized", "include_hidden", "library"])
        expect(q.has(name), name).toBe(false);
      // same as the list query, only the page size differs
      const list = new URLSearchParams(toCurateApiQuery(countFilters(kind, WEDNESDAY)));
      list.set("page_size", "1");
      expect([...q.entries()].sort()).toEqual([...list.entries()].sort());
    }
    const u = new URLSearchParams(countApiQuery("undecided", WEDNESDAY));
    expect(u.get("decision")).toBe("undecided");
    expect(u.has("date_field")).toBe(false);
    expect(u.has("date_from")).toBe(false);
    const w = new URLSearchParams(countApiQuery("thisWeek", WEDNESDAY));
    expect(w.get("date_field")).toBe("found");
    expect(w.get("date_from")).toBe(MONDAY);
    expect(w.has("decision")).toBe(false);
  });
});

describe("CurateCounts (numbers)", () => {
  it("UC-01 shows 待挑選 14 and 本週新增 21; only the number is bold, nothing is coloured", async () => {
    installFetch({ [LIST_ROUTE]: fixedCounts(14, 21) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(undecided()).toHaveTextContent(/待挑選\s*14/));
    expect(thisWeek()).toHaveTextContent(/本週新增\s*21/);
    expect(screen.getByRole("button", { name: /待挑選\s*14/ })).toBe(undecided());
    expect(screen.getByRole("button", { name: /本週新增\s*21/ })).toBe(thisWeek());

    for (const [button, label, number] of [
      [undecided(), "待挑選", "14"],
      [thisWeek(), "本週新增", "21"],
    ] as const) {
      const num = within(button).getByText(number);
      expect(num).toHaveClass("font-semibold", "text-fg", "tabular-nums");
      const text = within(button).getByText(label);
      expect(text).not.toHaveClass("font-semibold");
      // same size, no colour from the accent set, no box around it
      for (const el of [num, text, button]) {
        expect(el.className, `${el.tagName} ${el.className}`).not.toMatch(/\btext-(sage|sand|danger|warn)\b/);
        expect(el.className).not.toMatch(/\btext-(xs|sm|base|lg|xl|[2-9]xl)\b/);
        expect(el.className).not.toMatch(/\b(border|bg-[a-z]+)\b/);
      }
    }
  });

  it("UC-01 both counts are real buttons", async () => {
    installFetch({ [LIST_ROUTE]: fixedCounts(14, 21) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(undecided()).toHaveTextContent("14"));
    expect(undecided().tagName).toBe("BUTTON");
    expect(thisWeek().tagName).toBe("BUTTON");
    expect(undecided()).toHaveAttribute("type", "button");
    expect(thisWeek()).toHaveAttribute("type", "button");
  });

  it("UC-02 asks for each number once with page_size=1, high and medium only, and no topic", async () => {
    freezeDate();
    const calls = installFetch({ [LIST_ROUTE]: fixedCounts(14, 21) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(thisWeek()).toHaveTextContent(/21/));
    const all = calls.filter((c) => c.url.pathname === ALL).map((c) => c.url.searchParams);
    expect(all).toHaveLength(4); // 待挑選, 本週新增, 已採用 (UC-14) and 待下載 (full report C, FG-06) have their own tests
    const asked = all.filter((q) => q.get("decision") !== "adopted" && !q.has("download"));
    expect(asked).toHaveLength(2);
    for (const q of asked) {
      expect(q.get("page_size")).toBe("1");
      expect(q.getAll("relevance")).toEqual(["高", "中"]);
      expect(q.has("topic")).toBe(false);
      expect(q.has("source")).toBe(false);
      expect(q.has("include_hidden")).toBe(false);
    }
    const byDecision = asked.find((q) => q.get("decision") === "undecided");
    const byWeek = asked.find((q) => q.get("date_field") === "found");
    expect(byDecision, "a request for the undecided number").toBeDefined();
    expect(byWeek, "a request for this week's number").toBeDefined();
    expect(byWeek!.get("date_from")).toBe(MONDAY);
    expect(byDecision!.has("date_from")).toBe(false);
    expect(byWeek!.has("decision")).toBe(false);
  });

  it("UC-03 clicking 待挑選 tells the page undecided, clicking 本週新增 tells it thisWeek", async () => {
    installFetch({ [LIST_ROUTE]: fixedCounts(14, 21) });
    const onPick = vi.fn();
    render(<CurateCounts refreshKey={0} onPick={onPick} />);
    await waitFor(() => expect(undecided()).toHaveTextContent("14"));
    await userEvent.click(undecided());
    expect(onPick).toHaveBeenLastCalledWith("undecided");
    await userEvent.click(thisWeek());
    expect(onPick).toHaveBeenLastCalledWith("thisWeek");
    expect(onPick).toHaveBeenCalledTimes(2);
  });
});

describe("CurateCounts (已採用, UC-14)", () => {
  const adopted = () => screen.getByTestId("count-adopted");

  it("UC-14 countFilters(adopted) is the default filters with 決定 = 已採用 and every relevance level", () => {
    expect(countFilters("adopted", WEDNESDAY)).toEqual({ ...DEFAULT_CURATE_FILTERS, relevance: "any", decision: "adopted" });
    const q = new URLSearchParams(countApiQuery("adopted", WEDNESDAY));
    expect(q.get("decision")).toBe("adopted");
    expect(q.get("page_size")).toBe("1");
    expect(q.has("relevance")).toBe(false); // no relevance filter: an adopted 低 report is counted too
    for (const name of ["topic", "source", "date_field", "date_from", "include_hidden", "library"]) expect(q.has(name), name).toBe(false);
  });

  it("UC-14 shows 已採用 5 after 本週新增, styled like the other two numbers", async () => {
    installFetch({ [LIST_ROUTE]: fixedCounts(14, 21, 5) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(adopted()).toHaveTextContent(/已採用\s*5/));
    expect(undecided()).toHaveTextContent(/待挑選\s*14/);
    expect(thisWeek()).toHaveTextContent(/本週新增\s*21/);
    expect(Boolean(thisWeek().compareDocumentPosition(adopted()) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
    expect(adopted().tagName).toBe("BUTTON");
    expect(adopted()).toHaveAttribute("type", "button");
    expect(adopted().className).toBe(undecided().className);
    const num = within(adopted()).getByText("5");
    expect(num).toHaveClass("font-semibold", "text-fg", "tabular-nums");
    expect(within(adopted()).getByText("已採用")).not.toHaveClass("font-semibold");
  });

  it("UC-14 clicking 已採用 tells the page adopted", async () => {
    installFetch({ [LIST_ROUTE]: fixedCounts(14, 21, 5) });
    const onPick = vi.fn();
    render(<CurateCounts refreshKey={0} onPick={onPick} />);
    await waitFor(() => expect(adopted()).toHaveTextContent("5"));
    await userEvent.click(adopted());
    expect(onPick).toHaveBeenCalledExactlyOnceWith("adopted");
  });

  it("UC-14 a failed 已採用 query shows 「—」 and leaves the other two numbers alone", async () => {
    installFetch({
      [LIST_ROUTE]: (url) =>
        url.searchParams.get("decision") === "adopted" ? json(500, { detail: "x" }) : fixedCounts(14, 21)(url, {}),
    });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(thisWeek()).toHaveTextContent(/21/));
    await waitFor(() => expect(adopted()).toHaveTextContent("—"));
    expect(undecided()).toHaveTextContent(/待挑選\s*14/);
  });
});

describe("CurateCounts (when the numbers cannot be read)", () => {
  it("UC-06 a failed query shows 「—」, never 0, logs the error, and is not an alert that hides the list", async () => {
    installFetch({ [LIST_ROUTE]: () => json(500, { detail: "資料庫壞了" }) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(undecided()).toHaveTextContent("—"));
    expect(thisWeek()).toHaveTextContent("—");
    expect(undecided()).not.toHaveTextContent(/\b0\b/);
    expect(thisWeek()).not.toHaveTextContent(/\b0\b/);
    expect(screen.queryByText("0")).toBeNull();
    expect(errorSpy.mock.calls.some((c: unknown[]) => String(c[0]).includes("curate-counts"))).toBe(true);
    // a red alert would sit next to the list and be read as the list's own failure
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("UC-06 a lost connection shows 「—」 too", async () => {
    installFetch({
      [LIST_ROUTE]: () => {
        throw new TypeError("network down");
      },
    });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(undecided()).toHaveTextContent("—"));
    expect(thisWeek()).toHaveTextContent("—");
    expect(screen.queryByText("0")).toBeNull();
    expect(errorSpy).toHaveBeenCalled();
  });

  it("UC-06 only the number that failed shows 「—」, the other keeps its value", async () => {
    installFetch({
      [LIST_ROUTE]: (url) =>
        url.searchParams.get("decision") === "undecided" ? json(500, { detail: "x" }) : json(200, curationPage([], 21)),
    });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(thisWeek()).toHaveTextContent(/本週新增\s*21/));
    expect(undecided()).toHaveTextContent("—");
    expect(undecided()).not.toHaveTextContent(/\b0\b/);
  });

  it("UC-06 while the numbers are still loading there is no 0", async () => {
    const hold = deferred();
    installFetch({ [LIST_ROUTE]: () => hold.promise });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    expect(undecided()).toBeInTheDocument();
    expect(screen.queryByText("0")).toBeNull();
    expect(undecided()).not.toHaveTextContent(/\b0\b/);
    expect(thisWeek()).not.toHaveTextContent(/\b0\b/);
    hold.box.release(json(200, curationPage([], 14)));
    await waitFor(() => expect(undecided()).toHaveTextContent("14"));
  });

  it("UC-06 a query that never answers is given up after the quiet-refresh timeout: 「—」 and a logged error", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
    installFetch({
      // hangs until aborted (a real fetch rejects with the abort reason; old Safari with a plain AbortError)
      [LIST_ROUTE]: (_url, init) =>
        new Promise<Response>((_resolve, reject) =>
          init.signal?.addEventListener("abort", () =>
            reject(init.signal?.reason ?? new DOMException("aborted", "AbortError")),
          ),
        ),
    });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    expect(screen.queryByText("0")).toBeNull();
    await act(async () => {
      vi.advanceTimersByTime(QUIET_REFRESH_TIMEOUT_MS);
    });
    await waitFor(() => expect(undecided()).toHaveTextContent("—"));
    expect(thisWeek()).toHaveTextContent("—");
    expect(screen.queryByText("0")).toBeNull();
    expect(errorSpy.mock.calls.some((c: unknown[]) => String(c[0]).includes("curate-counts"))).toBe(true);
  });
});

describe("CurateCounts (refresh)", () => {
  it("UC-07 a new refreshKey reads the numbers again; the same key does not", async () => {
    let undecidedNow = 14;
    const calls = installFetch({
      [LIST_ROUTE]: (url) =>
        json(200, curationPage([], url.searchParams.get("decision") === "undecided" ? undecidedNow : 21)),
    });
    const view = render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(undecided()).toHaveTextContent(/待挑選\s*14/));
    const first = calls.length;
    view.rerender(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await new Promise((r) => setTimeout(r, 20));
    expect(calls.length).toBe(first);

    undecidedNow = 13;
    view.rerender(<CurateCounts refreshKey={1} onPick={() => {}} />);
    await waitFor(() => expect(undecided()).toHaveTextContent(/待挑選\s*13/));
    expect(calls.length).toBeGreaterThan(first);
    expect(thisWeek()).toHaveTextContent(/本週新增\s*21/);
  });

  it("UC-07 the old number stays on screen while the new one is loading (no flash of 「—」 or 0)", async () => {
    const hold = deferred();
    let n = 0;
    installFetch({
      [LIST_ROUTE]: (url) => {
        const isUndecided = url.searchParams.get("decision") === "undecided";
        if (isUndecided && ++n === 2) return hold.promise;
        return json(200, curationPage([], isUndecided ? 14 : 21));
      },
    });
    const view = render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(undecided()).toHaveTextContent(/待挑選\s*14/));
    view.rerender(<CurateCounts refreshKey={1} onPick={() => {}} />);
    await new Promise((r) => setTimeout(r, 20));
    expect(undecided()).toHaveTextContent(/待挑選\s*14/);
    expect(undecided()).not.toHaveTextContent("—");
    hold.box.release(json(200, curationPage([], 13)));
    await waitFor(() => expect(undecided()).toHaveTextContent(/待挑選\s*13/));
  });

  it("UC-07 an older answer that arrives after a newer one does not overwrite it", async () => {
    const slow = deferred();
    let n = 0;
    const handler: FakeHandler = (url) => {
      const isUndecided = url.searchParams.get("decision") === "undecided";
      if (!isUndecided) return json(200, curationPage([], 21));
      n++;
      if (n === 1) return json(200, curationPage([], 14));
      if (n === 2) return slow.promise; // the first refresh: held
      return json(200, curationPage([], 12)); // the second refresh: answers at once
    };
    installFetch({ [LIST_ROUTE]: handler });
    const view = render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(undecided()).toHaveTextContent(/待挑選\s*14/));
    view.rerender(<CurateCounts refreshKey={1} onPick={() => {}} />);
    view.rerender(<CurateCounts refreshKey={2} onPick={() => {}} />);
    await waitFor(() => expect(undecided()).toHaveTextContent(/待挑選\s*12/));
    slow.box.release(json(200, curationPage([], 13))); // the old answer, too late
    await new Promise((r) => setTimeout(r, 30));
    expect(undecided()).toHaveTextContent(/待挑選\s*12/);
  });
});
