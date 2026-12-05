import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installCurateFetch, listCalls } from "../test/curateFetch";
import { curationServer } from "../test/fakeCurationServer";
import { ME, json } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { QUIET_REFRESH_TIMEOUT_MS } from "./CuratePage";
import { OPTIONS, curation, curationItem, curationPage } from "../test/samples";

/** Fix rounds after the final reviews: paging after rows left the filter, late saves, N from the server, hidden reports. */

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

// `listCalls` and `installCurateFetch` (../test/curateFetch) leave out the count row's own requests (page_size=1),
// so the counts of list requests below are the same as before the count row existed.
const LIST = "GET /api/curation/reports";

function deferred() {
  const box: { release: (r: Response) => void } = { release: () => {} };
  const promise = new Promise<Response>((resolve) => (box.release = resolve));
  return { box, promise };
}

const saved = (id: number, change: Parameters<typeof curation>[1] = {}) =>
  json(200, { curation: curation(id, change), changed: true, warnings: [] });
const adoptButton = (row: HTMLElement) => within(row).getByRole("button", { name: "採用" });
const pressed = (row: HTMLElement, name: string) => within(row).getByRole("button", { name });
const exportButton = (n: number) => screen.findByRole("button", { name: `匯出已採用的 ${n} 篇（zip）` });
const shownIds = () =>
  screen
    .getAllByTestId("curate-row")
    .map((row) => Number(within(row).getByRole("link").getAttribute("href")?.split("/").pop()));
const items = (count: number) => Array.from({ length: count }, (_, i) => curationItem(i + 1));
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

describe("CuratePage (paging after rows left the filter)", () => {
  it("下一頁 reloads the same page first, so no unseen report is skipped; the second click moves on", async () => {
    const calls = installCurateFetch(curationServer(items(45)).routes);
    renderApp("/curate?decision=undecided");
    const rows = await screen.findAllByTestId("curate-row");
    expect(rows).toHaveLength(20);
    expect(screen.queryByTestId("paging-hint")).toBeNull();
    for (const row of rows) {
      await userEvent.click(adoptButton(row));
      await waitFor(() => expect(adoptButton(row)).toHaveAttribute("aria-pressed", "true"));
    }
    // all 20 left the filter: they stay, faded, and the pager says what 下一頁 will do
    await waitFor(() =>
      expect(screen.getByTestId("paging-hint")).toHaveTextContent("有 20 篇已不符合篩選，換頁前會先重新整理清單"),
    );
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 25 篇"));

    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    // the same page number again (the server's list is 25 long now): reports 21-40 moved up onto page 1
    await waitFor(() => expect(shownIds()).toEqual(Array.from({ length: 20 }, (_, i) => 21 + i)));
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("1");
    expect(screen.getByTestId("curate-total")).toHaveTextContent("共 25 篇，第 1 / 2 頁");
    expect(screen.queryByTestId("paging-hint")).toBeNull();
    expect(screen.getByTestId("where")).not.toHaveTextContent("page=");

    // nothing faded now: 下一頁 is a normal page change, and the last reports (41-45) are all there
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 2 / 2 頁"));
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("2");
    expect(shownIds()).toEqual([41, 42, 43, 44, 45]);
  }, 30000);

  it("下一頁 while a save is still in flight reloads the same page first: the row that leaves later skips no report", async () => {
    const server = curationServer(items(45));
    const hold = deferred();
    const calls = installCurateFetch({
      ...server.routes,
      // the server commits only when the answer is released (the row leaves the filter at that moment)
      "PUT /api/reports/1/decision": async (url, init) => {
        await hold.promise;
        return server.routes["PUT /api/reports/1/decision"](url, init);
      },
    });
    renderApp("/curate?decision=undecided");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(adoptButton(rows[0])); // in flight: no answer yet, so nothing is faded
    expect(screen.queryByTestId("paging-hint")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    // still page 1, loaded again (not page 2: report 21 would be skipped when the save commits)
    await waitFor(() => expect(listCalls(calls)).toHaveLength(2));
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("1");
    expect(screen.getByTestId("where")).not.toHaveTextContent("page=");
    await waitFor(() => expect(shownIds()).toEqual(Array.from({ length: 20 }, (_, i) => 1 + i)));

    hold.box.release(json(200, {})); // the save commits: report 1 leaves the server's list
    await waitFor(() => expect(screen.getByTestId("paging-hint")).toHaveTextContent("有 1 篇已不符合篩選"));
    await userEvent.click(screen.getByRole("button", { name: "下一頁" })); // the save is over: normal rule, reload first
    await waitFor(() => expect(shownIds()).toEqual(Array.from({ length: 20 }, (_, i) => 2 + i)));
    expect(screen.getByTestId("where")).not.toHaveTextContent("page=");
    await userEvent.click(screen.getByRole("button", { name: "下一頁" })); // nothing faded now: moves on
    await waitFor(() => expect(shownIds()).toEqual(Array.from({ length: 20 }, (_, i) => 22 + i)));
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("2");
  }, 30000);

  it.each([
    ["a 503", () => json(503, { detail: "x" })],
    [
      "a lost answer (after the check)",
      () => {
        throw new TypeError("network down");
      },
    ],
  ])("after a held save fails with %s the save counter is released: 下一頁 moves on to page 2", async (_name, fail) => {
    const hold = deferred();
    const calls = installCurateFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/reports/10/curation": () => json(200, { curation: curation(10), history: [] }),
      [LIST]: (url) => {
        const page = Number(url.searchParams.get("page") ?? "1");
        return json(200, curationPage([curationItem(page * 10)], 45, 4, page));
      },
      "PUT /api/reports/10/decision": async () => {
        await hold.promise;
        return fail();
      },
    });
    renderApp("/curate");
    await userEvent.click(adoptButton(await screen.findByTestId("curate-row")));
    await userEvent.click(screen.getByRole("button", { name: "下一頁" })); // in flight: reloads page 1
    await waitFor(() => expect(listCalls(calls)).toHaveLength(2));
    expect(screen.getByTestId("where")).not.toHaveTextContent("page=");
    hold.box.release(json(200, {}));
    await screen.findByTestId("app-notice");
    await waitFor(() => expect(screen.getByRole("button", { name: "下一頁" })).toBeEnabled());
    await sleep(60); // a lost answer is checked first (GET .../curation), then the save is over
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 2 / 3 頁"));
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("2");
  }, 30000);

  it("on the last page 下一頁 is disabled, so the hint does not point at it: a 重新整理清單 button reloads the page", async () => {
    // 21 reports: 2 pages. Handle all 20 on page 1: one report is left, so there is one page and no 下一頁.
    const calls = installCurateFetch(curationServer(items(21)).routes);
    renderApp("/curate?decision=undecided");
    const rows = await screen.findAllByTestId("curate-row");
    expect(screen.getByTestId("curate-total")).toHaveTextContent("共 21 篇，第 1 / 2 頁");
    for (const row of rows) {
      await userEvent.click(adoptButton(row));
      await waitFor(() => expect(adoptButton(row)).toHaveAttribute("aria-pressed", "true"));
    }
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 1 篇，第 1 / 1 頁"));
    expect(screen.getByRole("button", { name: "下一頁" })).toBeDisabled();
    const hint = screen.getByTestId("paging-hint");
    expect(hint).toHaveTextContent("有 20 篇已不符合篩選");
    expect(hint).not.toHaveTextContent("下一頁");
    const before = listCalls(calls).length;
    await userEvent.click(within(hint).getByRole("button", { name: "重新整理清單" }));
    await waitFor(() => expect(shownIds()).toEqual([21]));
    expect(listCalls(calls).length).toBeGreaterThan(before);
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("1");
    expect(screen.queryByTestId("paging-hint")).toBeNull();
  }, 30000);

  it("上一頁 is a normal page change, also while rows are faded (the pages before are not affected)", async () => {
    const calls = installCurateFetch(curationServer(items(45)).routes);
    renderApp("/curate?decision=undecided&page=2");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(adoptButton(rows[0]));
    await waitFor(() => expect(screen.getByTestId("paging-hint")).toHaveTextContent("有 1 篇"));
    await userEvent.click(screen.getByRole("button", { name: "上一頁" }));
    await waitFor(() => expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("1"));
    // fresh numbers with the move: 44 left (one was adopted), 3 pages
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 44 篇，第 1 / 3 頁"));
    expect(screen.getByTestId("where")).not.toHaveTextContent("page=");
  });
});

describe("CuratePage (N comes from the server)", () => {
  it("a row dropped by a refresh and saved again: N is always the server's number (no drift)", async () => {
    const server = curationServer(items(2), { baseAdopted: 10 });
    installCurateFetch(server.routes);
    renderApp("/curate?decision=undecided");
    const rows = await screen.findAllByTestId("curate-row");
    await exportButton(10);
    await userEvent.click(adoptButton(rows[0]));
    await exportButton(11);
    // the refresh dropped row 1 from the server's list: it stays, faded
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 1 篇"));
    expect(screen.getAllByTestId("curate-row")[0]).toBe(rows[0]);
    expect(rows[0]).toHaveAttribute("data-off-filter", "true");
    await userEvent.click(pressed(rows[0], "未決定"));
    await exportButton(10);
    await userEvent.click(adoptButton(rows[0]));
    await exportButton(11);
    await sleep(30);
    expect(server.adoptedTotal()).toBe(11);
    await exportButton(11);
  });

  it("a late save (its row was left) followed by a refresh: N is the server's", async () => {
    const server = curationServer(items(2), { baseAdopted: 10 });
    const hold = deferred();
    let puts = 0;
    installCurateFetch({
      ...server.routes,
      "PUT /api/reports/1/decision": () => {
        if (++puts > 1) return server.routes["PUT /api/reports/1/decision"]({} as URL, { body: '{"decision":"undecided"}' });
        return hold.promise;
      },
    });
    renderApp("/curate?decision=undecided");
    const rows = await screen.findAllByTestId("curate-row");
    await exportButton(10);
    await userEvent.click(adoptButton(rows[0])); // held
    await userEvent.click(screen.getByLabelText("相關度：低")); // the list reloads: the row is a new element
    await waitFor(() => expect(screen.getAllByTestId("curate-row")[0]).not.toBe(rows[0]));
    const set = server.set(1, { decision: "adopted" }); // the server saved
    hold.box.release(json(200, { curation: set, changed: true, warnings: [] }));
    await exportButton(11);
    // the row of the new list took the late answer: adopted, and faded (the filter is 未決定)
    const row = screen.getAllByTestId("curate-row")[0];
    await waitFor(() => expect(within(row).getByTestId("off-filter-note")).toHaveTextContent("已採用"));
    expect(adoptButton(row)).toHaveAttribute("aria-pressed", "true");
    await sleep(30);
    await exportButton(11);
  });

  it("a list answer that already includes the save, arriving before the save's own answer, is not counted twice", async () => {
    const server = curationServer(items(2), { baseAdopted: 10 });
    const hold = deferred();
    let puts1 = 0;
    installCurateFetch({
      ...server.routes,
      "PUT /api/reports/1/decision": () => {
        if (++puts1 > 1) return server.routes["PUT /api/reports/1/decision"]({} as URL, { body: '{"decision":"undecided"}' });
        const c = server.set(1, { decision: "adopted" }); // the server has saved it...
        void c;
        return hold.promise; // ...but its answer is still on the way
      },
    });
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    await exportButton(10);
    await userEvent.click(adoptButton(rows[0]));
    await userEvent.click(adoptButton(rows[1])); // answered at once; its refresh already lists row 1 as adopted
    await exportButton(12);
    hold.box.release(json(200, { curation: server.get(1), changed: true, warnings: [] }));
    await waitFor(() => expect(adoptButton(rows[0])).toHaveAttribute("aria-pressed", "true"));
    await sleep(50);
    await exportButton(12); // not 13
  });

  it("many saves in a row: one refresh in flight and at most one queued, no storm", async () => {
    const server = curationServer(items(6), { baseAdopted: 0 });
    const hold = deferred();
    let listCount = 0;
    const calls = installCurateFetch({
      ...server.routes,
      [LIST]: (url, init) => {
        if (++listCount === 2) return hold.promise; // the first quiet refresh is held
        return server.routes[LIST](url, init);
      },
    });
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    for (const row of rows) {
      await userEvent.click(adoptButton(row));
      await waitFor(() => expect(adoptButton(row)).toHaveAttribute("aria-pressed", "true"));
    }
    await sleep(30);
    expect(listCalls(calls)).toHaveLength(2); // the load and the one held refresh; six saves queued ONE more
    hold.box.release(await Promise.resolve(server.routes[LIST](new URL("http://localhost/api/curation/reports"), {}) as Response));
    await exportButton(6);
    await sleep(50);
    expect(listCalls(calls)).toHaveLength(3); // exactly one follow-up run
    await exportButton(6);
  });

  it.each(["reason", "abort-error"] as const)("a quiet refresh that never answers times out: red error, logged, and a later save refreshes again (abort: %s)", async (kind) => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
    try {
      const server = curationServer(items(3));
      let listCount = 0;
      const calls = installCurateFetch({
        ...server.routes,
        [LIST]: (url, init) => {
          if (++listCount !== 2) return server.routes[LIST](url, init);
          // the first quiet refresh hangs until it is aborted (a real fetch rejects with the abort reason)
          return new Promise<Response>((_resolve, reject) =>
            // a browser without abort(reason) (Safari before 15.4) rejects with a plain AbortError
            init.signal?.addEventListener("abort", () =>
              reject(kind === "reason" ? init.signal?.reason : new DOMException("aborted", "AbortError")),
            ),
          );
        },
      });
      renderApp("/curate");
      const rows = await screen.findAllByTestId("curate-row");
      await userEvent.click(adoptButton(rows[0]));
      await waitFor(() => expect(adoptButton(rows[0])).toHaveAttribute("aria-pressed", "true"));
      await waitFor(() => expect(listCalls(calls)).toHaveLength(2)); // the hung refresh
      await userEvent.click(adoptButton(rows[1])); // only queued behind it
      await waitFor(() => expect(adoptButton(rows[1])).toHaveAttribute("aria-pressed", "true"));
      expect(listCalls(calls)).toHaveLength(2);
      expect(screen.queryByTestId("refresh-error")).toBeNull();

      await act(async () => {
        vi.advanceTimersByTime(QUIET_REFRESH_TIMEOUT_MS);
      });
      expect(await screen.findByTestId("refresh-error")).toHaveTextContent("清單更新失敗：伺服器太久沒有回應");
      expect(errorSpy).toHaveBeenCalled();
      expect(screen.getAllByTestId("curate-row")).toHaveLength(3); // the list stays

      await userEvent.click(adoptButton(rows[2])); // no refresh is stuck "in flight" any more
      await waitFor(() => expect(listCalls(calls)).toHaveLength(3));
      await exportButton(3);
      await waitFor(() => expect(screen.queryByTestId("refresh-error")).toBeNull());
    } finally {
      vi.useRealTimers();
    }
  }, 30000);

  it("updated_at with milliseconds: two stamps that differ only there are ordered (a late older answer is ignored)", async () => {
    const server = curationServer(items(2), { stepMs: 1 });
    const hold = deferred();
    let puts = 0;
    installCurateFetch({
      ...server.routes,
      "PUT /api/reports/1/decision": (url, init) => {
        if (++puts === 1) return hold.promise;
        return server.routes["PUT /api/reports/1/decision"](url, init);
      },
    });
    renderApp("/curate");
    const oldRows = await screen.findAllByTestId("curate-row");
    await userEvent.click(adoptButton(oldRows[0])); // held
    await userEvent.click(screen.getByLabelText("相關度：低")); // new list, new row elements
    await waitFor(() => expect(screen.getAllByTestId("curate-row")[0]).not.toBe(oldRows[0]));
    const row = screen.getAllByTestId("curate-row")[0];
    await userEvent.click(pressed(row, "不採用")); // stamped 2026-11-30T10:00:00.001Z
    await waitFor(() => expect(pressed(row, "不採用")).toHaveAttribute("aria-pressed", "true"));
    hold.box.release(saved(1, { decision: "adopted", updated_at: "2026-11-30T10:00:00.000Z" })); // 1 ms older
    await sleep(50);
    expect(pressed(row, "不採用")).toHaveAttribute("aria-pressed", "true");
    expect(adoptButton(row)).toHaveAttribute("aria-pressed", "false");
  });

  it("a refresh that no longer lists a row keeps it, faded, with 已不在目前的清單中", async () => {
    const server = curationServer(items(3));
    let listSeen = 0;
    installCurateFetch({
      ...server.routes,
      [LIST]: async (url, init) => {
        const res = (await server.routes[LIST](url, init)) as Response;
        const data = await res.json();
        // from the second answer on, report 1 has been pushed off this page by something else
        if (listSeen++ > 0) data.items = data.items.filter((i: { id: number }) => i.id !== 1);
        return json(200, data);
      },
    });
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(adoptButton(rows[1])); // triggers the quiet refresh
    await waitFor(() => expect(within(rows[0]).getByTestId("off-filter-note")).toHaveTextContent("已不在目前的清單中"));
    expect(rows[0]).toHaveClass("opacity-85");
    expect(screen.getAllByTestId("curate-row")[0]).toBe(rows[0]); // still the same element
    expect(shownIds()).toEqual([1, 2, 3]);
    expect(screen.getByTestId("paging-hint")).toHaveTextContent("有 1 篇已不符合篩選");
  });

  it("a refresh never replaces a row with an answer that is older than what the row shows", async () => {
    const server = curationServer(items(2));
    installCurateFetch({
      ...server.routes,
      [LIST]: async (url, init) => {
        const res = (await server.routes[LIST](url, init)) as Response;
        const data = await res.json();
        // a stale list: row 1 as it was long before the save
        data.items = data.items.map((i: { id: number; curation: object }) =>
          i.id === 1 ? { ...i, curation: { ...i.curation, decision: "undecided", updated_at: "2020-01-01T00:00:00Z" } } : i,
        );
        return json(200, data);
      },
    });
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(adoptButton(rows[0]));
    await exportButton(1);
    await sleep(30);
    expect(adoptButton(rows[0])).toHaveAttribute("aria-pressed", "true");
  });

  it("a late answer older than the row's own newer save is ignored", async () => {
    const server = curationServer(items(2), { baseAdopted: 0 });
    const hold = deferred();
    let puts = 0;
    installCurateFetch({
      ...server.routes,
      "PUT /api/reports/1/decision": (url, init) => {
        if (++puts === 1) return hold.promise; // the first save of the old row: answer comes much later
        return server.routes["PUT /api/reports/1/decision"](url, init);
      },
    });
    renderApp("/curate");
    const oldRows = await screen.findAllByTestId("curate-row");
    await userEvent.click(adoptButton(oldRows[0])); // held
    await userEvent.click(screen.getByLabelText("相關度：低")); // new list, new row elements
    await waitFor(() => expect(screen.getAllByTestId("curate-row")[0]).not.toBe(oldRows[0]));
    const row = screen.getAllByTestId("curate-row")[0];
    await userEvent.click(pressed(row, "不採用")); // a newer save, answered at once
    await waitFor(() => expect(pressed(row, "不採用")).toHaveAttribute("aria-pressed", "true"));
    hold.box.release(
      saved(1, { decision: "adopted", updated_at: "2020-01-01T00:00:00Z" }), // older than the newer save
    );
    await sleep(50);
    expect(pressed(row, "不採用")).toHaveAttribute("aria-pressed", "true");
    expect(adoptButton(row)).toHaveAttribute("aria-pressed", "false");
  });
});

describe("CuratePage (a save that lands after its row is gone)", () => {
  it("refreshes the current list quietly: same rows on screen, no loading, new N from the answer", async () => {
    const holdPut = deferred();
    const holdList = deferred();
    let listCount = 0;
    const calls = installCurateFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      [LIST]: (url) => {
        listCount++;
        const page = Number(url.searchParams.get("page") ?? "1");
        if (listCount === 3) return holdList.promise;
        return json(200, curationPage([curationItem(page * 10)], 45, 4, page));
      },
      "PUT /api/reports/20/decision": () => holdPut.promise,
    });
    renderApp("/curate?page=2");
    await userEvent.click(adoptButton(await screen.findByTestId("curate-row")));
    await userEvent.click(screen.getByRole("button", { name: "上一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 1 / 3 頁"));
    await exportButton(4);
    const page2Row = screen.getByTestId("curate-row");

    holdPut.box.release(saved(20, { decision: "adopted" }));
    await waitFor(() => expect(listCalls(calls)).toHaveLength(3));
    expect(listCalls(calls)[2].url.searchParams.get("page")).toBe("1"); // the list on screen
    // while it runs: nothing flashes, the old numbers stay
    expect(screen.queryByTestId("loading")).toBeNull();
    expect(screen.getByTestId("curate-row")).toBe(page2Row);
    await exportButton(4);

    holdList.box.release(json(200, curationPage([curationItem(10)], 45, 5, 1)));
    await exportButton(5);
    expect(screen.getByTestId("curate-row")).toBe(page2Row); // the same element: not unmounted
    expect(screen.queryByTestId("loading")).toBeNull();
  });

  it("two late saves: only one refresh runs at a time, one more follows, and the newest answer is the last", async () => {
    const hold = { put1: deferred(), put2: deferred(), r1: deferred(), r2: deferred() };
    let listCount = 0;
    const calls = installCurateFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      [LIST]: (url) => {
        listCount++;
        const page = Number(url.searchParams.get("page") ?? "1");
        if (listCount === 3) return hold.r1.promise;
        if (listCount === 4) return hold.r2.promise;
        return json(200, curationPage(page === 2 ? [curationItem(1), curationItem(2)] : [curationItem(30)], 45, 4, page));
      },
      "PUT /api/reports/1/decision": () => hold.put1.promise,
      "PUT /api/reports/2/decision": () => hold.put2.promise,
    });
    renderApp("/curate?page=2");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(adoptButton(rows[0]));
    await userEvent.click(adoptButton(rows[1]));
    await userEvent.click(screen.getByRole("button", { name: "上一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 1 / 3 頁"));

    hold.put1.box.release(saved(1, { decision: "adopted" }));
    await waitFor(() => expect(listCalls(calls)).toHaveLength(3));
    hold.put2.box.release(saved(2, { decision: "adopted" }));
    await sleep(30);
    expect(listCalls(calls)).toHaveLength(3); // the second one waits behind the first

    hold.r1.box.release(json(200, curationPage([curationItem(30)], 45, 5, 1)));
    await exportButton(5);
    await waitFor(() => expect(listCalls(calls)).toHaveLength(4));
    hold.r2.box.release(json(200, curationPage([curationItem(30)], 45, 6, 1)));
    await exportButton(6);
    await sleep(30);
    expect(listCalls(calls)).toHaveLength(4);
  });

  it("while a full load is running, a late save restarts that load so it reads the list after the save", async () => {
    const holdPut = deferred();
    const holdList = deferred();
    let listCount = 0;
    const calls = installCurateFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      [LIST]: () => {
        listCount++;
        if (listCount === 2) return holdList.promise;
        return json(200, curationPage([curationItem(1)], 1, listCount === 1 ? 4 : 5));
      },
      "PUT /api/reports/1/decision": () => holdPut.promise,
    });
    renderApp("/curate");
    await userEvent.click(adoptButton(await screen.findByTestId("curate-row")));
    await userEvent.click(screen.getByLabelText("相關度：低")); // filters change: the row unmounts, a load starts
    await waitFor(() => expect(listCalls(calls)).toHaveLength(2));
    holdPut.box.release(saved(1, { decision: "adopted" }));
    await waitFor(() => expect(listCalls(calls)).toHaveLength(3));
    await exportButton(5);
  });

  it("a failed quiet refresh is shown in red and logged, and the list stays", async () => {
    const holdPut = deferred();
    let listCount = 0;
    installCurateFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      [LIST]: (url) => {
        listCount++;
        if (listCount === 3) return json(500, { detail: "資料庫忙線" });
        return json(200, curationPage([curationItem(10)], 45, 4, Number(url.searchParams.get("page") ?? "1")));
      },
      "PUT /api/reports/10/decision": () => holdPut.promise,
    });
    renderApp("/curate?page=2");
    await userEvent.click(adoptButton(await screen.findByTestId("curate-row")));
    await userEvent.click(screen.getByRole("button", { name: "上一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 1 / 3 頁"));
    holdPut.box.release(saved(10, { decision: "adopted" }));
    expect(await screen.findByTestId("refresh-error")).toHaveTextContent("清單更新失敗：資料庫忙線");
    expect(errorSpy).toHaveBeenCalled();
    expect(screen.getAllByTestId("curate-row")).toHaveLength(1);
  });
});

describe("CuratePage (reports that are hidden by default)", () => {
  const adopted = (id: number) => curation(id, { decision: "adopted" });
  const hiddenItems = () => [
    curationItem(1, { duplicate_of: 5, curation: adopted(1) }),
    curationItem(2, { content_insufficient: true, curation: adopted(2) }),
    curationItem(3, { curation: adopted(3) }),
  ];

  it("un-adopting one fades it with 已隱藏（取消採用後不會顯示）; an ordinary report stays normal", async () => {
    installCurateFetch(curationServer(hiddenItems()).routes);
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    for (const row of rows) await userEvent.click(within(row).getByRole("button", { name: "未決定" }));
    for (const row of rows.slice(0, 2)) {
      expect(await within(row).findByTestId("off-filter-note")).toHaveTextContent("已隱藏（取消採用後不會顯示）");
      expect(row).toHaveClass("opacity-85");
    }
    await waitFor(() =>
      expect(within(rows[2]).getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true"),
    );
    // after the refreshes: the server no longer lists the two hidden ones, and the notes are the same
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 1 篇"));
    for (const row of rows.slice(0, 2))
      expect(within(row).getByTestId("off-filter-note")).toHaveTextContent("已隱藏（取消採用後不會顯示）");
    expect(rows[2]).not.toHaveAttribute("data-off-filter");
  });

  it("with 顯示隱藏的報告 on, nothing fades", async () => {
    installCurateFetch(curationServer(hiddenItems()).routes);
    renderApp("/curate?hidden=1");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(within(rows[0]).getByRole("button", { name: "未決定" }));
    await waitFor(() =>
      expect(within(rows[0]).getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true"),
    );
    await sleep(30);
    expect(screen.queryByTestId("off-filter-note")).toBeNull();
  });
});
