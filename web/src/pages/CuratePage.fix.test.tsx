import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curation, curationItem, curationPage } from "../test/samples";

/** Fix round after the final review: paging after rows left the filter, late saves, hidden reports. */

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

const listCalls = (calls: FakeCall[]) => calls.filter((c) => c.url.pathname === "/api/curation/reports");

function deferred() {
  const box: { release: (r: Response) => void } = { release: () => {} };
  const promise = new Promise<Response>((resolve) => (box.release = resolve));
  return { box, promise };
}

const saved = (id: number, change: Parameters<typeof curation>[1] = {}) =>
  json(200, { curation: curation(id, change), changed: true, warnings: [] });
const adoptButton = (row: HTMLElement) => within(row).getByRole("button", { name: "採用" });
const exportButton = (n: number) => screen.findByRole("button", { name: `匯出已採用的 ${n} 篇（zip）` });
const shownIds = () =>
  screen
    .getAllByTestId("curate-row")
    .map((row) => Number(within(row).getByRole("link").getAttribute("href")?.split("/").pop()));

/** A small server: `count` undecided reports (ids 1..count); the list is the undecided ones, 20 per page. */
function undecidedServer(count: number) {
  const ids = Array.from({ length: count }, (_, i) => i + 1);
  const adopted = new Set<number>();
  const routes: Record<string, FakeHandler> = {
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": (url) => {
      const page = Number(url.searchParams.get("page") ?? "1");
      const open = ids.filter((id) => !adopted.has(id));
      const slice = open.slice((page - 1) * 20, page * 20);
      return json(200, curationPage(slice.map((id) => curationItem(id)), open.length, adopted.size, page));
    },
  };
  for (const id of ids)
    routes[`PUT /api/reports/${id}/decision`] = () => {
      adopted.add(id);
      return saved(id, { decision: "adopted" });
    };
  return routes;
}

describe("CuratePage (paging after rows left the filter)", () => {
  it("下一頁 reloads the same page first, so no unseen report is skipped; the second click moves on", async () => {
    const calls = installFetch(undecidedServer(45));
    renderApp("/curate?decision=undecided");
    const rows = await screen.findAllByTestId("curate-row");
    expect(rows).toHaveLength(20);
    expect(screen.queryByTestId("paging-hint")).toBeNull();
    for (const row of rows) {
      await userEvent.click(adoptButton(row));
      await waitFor(() => expect(adoptButton(row)).toHaveAttribute("aria-pressed", "true"));
    }
    // all 20 left the filter: they stay, faded, and the pager says what 下一頁 will do
    expect(screen.getByTestId("paging-hint")).toHaveTextContent("有 20 篇已不符合篩選，換頁前會先重新整理清單");
    expect(listCalls(calls)).toHaveLength(1);

    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    // the same page number again (the server's list is 25 long now): reports 21-40 moved up onto page 1
    await waitFor(() => expect(listCalls(calls)).toHaveLength(2));
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("1");
    await waitFor(() => expect(shownIds()[0]).toBe(21));
    expect(shownIds()).toEqual(Array.from({ length: 20 }, (_, i) => 21 + i));
    expect(screen.getByTestId("curate-total")).toHaveTextContent("共 25 篇，第 1 / 2 頁");
    expect(screen.queryByTestId("paging-hint")).toBeNull();
    expect(screen.getByTestId("where")).not.toHaveTextContent("page=");

    // nothing faded now: 下一頁 is a normal page change, and the last reports (41-45) are all there
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 2 / 2 頁"));
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("2");
    expect(shownIds()).toEqual([41, 42, 43, 44, 45]);
  }, 30000);

  it("a changed page count is shown after the reload (21 reports, 20 handled: one page is left)", async () => {
    const calls = installFetch(undecidedServer(21));
    renderApp("/curate?decision=undecided");
    const rows = await screen.findAllByTestId("curate-row");
    expect(screen.getByTestId("curate-total")).toHaveTextContent("共 21 篇，第 1 / 2 頁");
    for (const row of rows) {
      await userEvent.click(adoptButton(row));
      await waitFor(() => expect(adoptButton(row)).toHaveAttribute("aria-pressed", "true"));
    }
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 1 篇，第 1 / 1 頁"));
    expect(shownIds()).toEqual([21]);
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("1");
    expect(screen.getByRole("button", { name: "下一頁" })).toBeDisabled();
  }, 30000);

  it("上一頁 is a normal page change, also while rows are faded (the pages before are not affected)", async () => {
    const calls = installFetch(undecidedServer(45));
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

describe("CuratePage (a save that lands after its row is gone)", () => {
  it("refreshes the current list quietly: same rows on screen, no loading, new N from the answer", async () => {
    const holdPut = deferred();
    const holdList = deferred();
    let listCount = 0;
    const calls = installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/curation/reports": (url) => {
        listCount++;
        const page = Number(url.searchParams.get("page") ?? "1");
        if (listCount === 3) return holdList.promise;
        return json(200, curationPage([curationItem(page * 10)], 45, 4, page));
      },
      "PUT /api/reports/10/decision": () => holdPut.promise,
    });
    renderApp("/curate");
    await userEvent.click(adoptButton(await screen.findByTestId("curate-row")));
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 2 / 3 頁"));
    await exportButton(4);
    const page2Row = screen.getByTestId("curate-row");

    holdPut.box.release(saved(10, { decision: "adopted" }));
    await waitFor(() => expect(listCalls(calls)).toHaveLength(3));
    expect(listCalls(calls)[2].url.searchParams.get("page")).toBe("2"); // the list on screen
    // while it runs: nothing flashes, the old numbers stay
    expect(screen.queryByTestId("loading")).toBeNull();
    expect(screen.getByTestId("curate-row")).toBe(page2Row);
    await exportButton(4);

    holdList.box.release(json(200, curationPage([curationItem(20)], 45, 5, 2)));
    await exportButton(5);
    expect(screen.getByTestId("curate-row")).toBe(page2Row); // the same element: not unmounted
    expect(screen.queryByTestId("loading")).toBeNull();
  });

  it("an older refresh that answers late does not overwrite a newer one", async () => {
    const hold = { put1: deferred(), put2: deferred(), r1: deferred(), r2: deferred() };
    let listCount = 0;
    const calls = installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/curation/reports": (url) => {
        listCount++;
        const page = Number(url.searchParams.get("page") ?? "1");
        if (listCount === 3) return hold.r1.promise;
        if (listCount === 4) return hold.r2.promise;
        return json(200, curationPage(page === 1 ? [curationItem(1), curationItem(2)] : [curationItem(30)], 45, 4, page));
      },
      "PUT /api/reports/1/decision": () => hold.put1.promise,
      "PUT /api/reports/2/decision": () => hold.put2.promise,
    });
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(adoptButton(rows[0]));
    await userEvent.click(adoptButton(rows[1]));
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 2 / 3 頁"));

    hold.put1.box.release(saved(1, { decision: "adopted" }));
    await waitFor(() => expect(listCalls(calls)).toHaveLength(3));
    hold.put2.box.release(saved(2, { decision: "adopted" }));
    await waitFor(() => expect(listCalls(calls)).toHaveLength(4));

    hold.r2.box.release(json(200, curationPage([curationItem(30)], 45, 6, 2))); // the newer answer first
    await exportButton(6);
    hold.r1.box.release(json(200, curationPage([curationItem(30)], 45, 5, 2))); // the older one, late
    await new Promise((r) => setTimeout(r, 30));
    await exportButton(6);
  });

  it("while a full load is running, a late save restarts that load so it reads the list after the save", async () => {
    const holdPut = deferred();
    const holdList = deferred();
    let listCount = 0;
    const calls = installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/curation/reports": () => {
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
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/curation/reports": (url) => {
        listCount++;
        if (listCount === 3) return json(500, { detail: "資料庫忙線" });
        return json(200, curationPage([curationItem(10)], 45, 4, Number(url.searchParams.get("page") ?? "1")));
      },
      "PUT /api/reports/10/decision": () => holdPut.promise,
    });
    renderApp("/curate");
    await userEvent.click(adoptButton(await screen.findByTestId("curate-row")));
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 2 / 3 頁"));
    holdPut.box.release(saved(10, { decision: "adopted" }));
    expect(await screen.findByTestId("refresh-error")).toHaveTextContent("清單更新失敗：資料庫忙線");
    expect(errorSpy).toHaveBeenCalled();
    expect(screen.getAllByTestId("curate-row")).toHaveLength(1);
  });
});

describe("CuratePage (reports that are hidden by default)", () => {
  const adopted = (id: number) => curation(id, { decision: "adopted" });
  const unadopt = (id: number) => saved(id, { decision: "undecided" });
  const routes = (): Record<string, FakeHandler> => ({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": () =>
      json(
        200,
        curationPage(
          [
            curationItem(1, { duplicate_of: 5, curation: adopted(1) }),
            curationItem(2, { content_insufficient: true, curation: adopted(2) }),
            curationItem(3, { curation: adopted(3) }),
          ],
          3,
          3,
        ),
      ),
    "PUT /api/reports/1/decision": () => unadopt(1),
    "PUT /api/reports/2/decision": () => unadopt(2),
    "PUT /api/reports/3/decision": () => unadopt(3),
  });

  it("un-adopting one fades it with 已隱藏（取消採用後不會顯示）; an ordinary report stays normal", async () => {
    installFetch(routes());
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    for (const row of rows) await userEvent.click(within(row).getByRole("button", { name: "未決定" }));
    for (const row of rows.slice(0, 2)) {
      expect(await within(row).findByTestId("off-filter-note")).toHaveTextContent("已隱藏（取消採用後不會顯示）");
      expect(row).toHaveClass("opacity-60");
    }
    await waitFor(() =>
      expect(within(rows[2]).getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true"),
    );
    expect(rows[2]).not.toHaveAttribute("data-off-filter");
  });

  it("with 顯示隱藏的報告 on, nothing fades", async () => {
    installFetch(routes());
    renderApp("/curate?hidden=1");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(within(rows[0]).getByRole("button", { name: "未決定" }));
    await waitFor(() =>
      expect(within(rows[0]).getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true"),
    );
    expect(screen.queryByTestId("off-filter-note")).toBeNull();
  });
});
