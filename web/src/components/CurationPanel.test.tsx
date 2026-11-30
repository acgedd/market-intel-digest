import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { curation, detail } from "../test/samples";
import type { CurationHistoryRow } from "../lib/types";
import { historyValue } from "./CurationPanel";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

const ROW: CurationHistoryRow = {
  field: "decision",
  old_value: null,
  new_value: "adopted",
  changed_by: "admin",
  changed_at: "2026-11-30T02:15:00Z",
};

describe("historyValue", () => {
  it("null is 未決定 for the decision and 自動 for the other fields", () => {
    expect(historyValue("decision", null)).toBe("未決定");
    expect(historyValue("decision", "adopted")).toBe("採用");
    expect(historyValue("decision", "rejected")).toBe("不採用");
    expect(historyValue("library", null)).toBe("自動");
    expect(historyValue("category", "Technology")).toBe("Technology");
  });
});

describe("report detail: 挑選與歸類 panel", () => {
  it("loads the state and the history, and shows the controls below the report facts", async () => {
    const calls = installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1, { title: "市場報告" })),
      "GET /api/reports/1/curation": () =>
        json(200, {
          curation: curation(1, { decision: "adopted" }),
          history: [
            { field: "category", old_value: "Technology", new_value: null, changed_by: "ann", changed_at: "2026-11-30T03:00:00Z" },
            ROW,
          ],
        }),
    });
    renderApp("/reports/1");
    const panel = await screen.findByTestId("curation-panel");
    expect(await within(panel).findByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true");
    expect(within(panel).getByRole("heading", { name: "挑選與歸類" })).toBeInTheDocument();
    expect(calls.filter((c) => c.url.pathname === "/api/reports/1/curation")).toHaveLength(1);

    const history = within(panel).getByTestId("curation-history");
    expect(history).toHaveTextContent("修改紀錄（2）");
    const rows = within(history).getAllByTestId("history-row");
    expect(rows).toHaveLength(2);
    // newest first, Taipei time, readable field names and values
    expect(rows[0]).toHaveTextContent("2026-11-30 11:00");
    expect(rows[0]).toHaveTextContent("子資料夾");
    expect(rows[0]).toHaveTextContent("Technology → 自動");
    expect(rows[0]).toHaveTextContent("ann");
    expect(rows[1]).toHaveTextContent("2026-11-30 10:15");
    expect(rows[1]).toHaveTextContent("決定");
    expect(rows[1]).toHaveTextContent("未決定 → 採用");
    expect(rows[1]).toHaveTextContent("admin");
  });

  it("an empty history says so", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1)),
      "GET /api/reports/1/curation": () => json(200, { curation: curation(1), history: [] }),
    });
    renderApp("/reports/1");
    expect(await screen.findByText("修改紀錄（0）")).toBeInTheDocument();
    expect(screen.getByText("還沒有修改紀錄。")).toBeInTheDocument();
  });

  it("saving updates the controls and fetches the history again", async () => {
    let history: CurationHistoryRow[] = [];
    let state = curation(1);
    const calls = installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1)),
      "GET /api/reports/1/curation": () => json(200, { curation: state, history }),
      "PUT /api/reports/1/decision": () => {
        state = curation(1, { decision: "adopted", decided_by: "tester" });
        history = [ROW];
        return json(200, { curation: state, changed: true, warnings: [] });
      },
    });
    renderApp("/reports/1");
    const panel = await screen.findByTestId("curation-panel");
    await userEvent.click(await within(panel).findByRole("button", { name: "採用" }));
    await waitFor(() => expect(within(panel).getAllByTestId("history-row")).toHaveLength(1));
    expect(within(panel).getByTestId("curation-history")).toHaveTextContent("修改紀錄（1）");
    expect(within(panel).getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true");
    expect(calls.filter((c) => c.method === "GET" && c.url.pathname === "/api/reports/1/curation")).toHaveLength(2);
    // the rest of the page is unchanged
    expect(screen.getByTestId("number-evidence")).toBeInTheDocument();
  });

  it("a failed save keeps the old value and shows the reason on the detail page", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1)),
      "GET /api/reports/1/curation": () => json(200, { curation: curation(1), history: [] }),
      "PUT /api/reports/1/decision": () => json(503, { detail: "busy" }),
    });
    renderApp("/reports/1");
    const panel = await screen.findByTestId("curation-panel");
    await userEvent.click(await within(panel).findByRole("button", { name: "不採用" }));
    expect(await within(panel).findByRole("alert")).toHaveTextContent("系統忙碌（可能正在跑品質檢查），這次沒有儲存，請稍後再試");
    expect(within(panel).getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true");
  });

  it("an excluded report cannot be adopted here either", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1, { status: "excluded", status_reason: "排除網域" })),
      "GET /api/reports/1/curation": () => json(200, { curation: curation(1), history: [] }),
    });
    renderApp("/reports/1");
    const panel = await screen.findByTestId("curation-panel");
    expect(await within(panel).findByRole("button", { name: "採用" })).toBeDisabled();
  });

  it("a failing curation GET does not break the rest of the page, and retry works", async () => {
    let fail = true;
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1, { title: "市場報告" })),
      "GET /api/reports/1/curation": () =>
        fail ? json(500, { detail: "資料庫讀取失敗" }) : json(200, { curation: curation(1), history: [] }),
    });
    renderApp("/reports/1");
    const panel = await screen.findByTestId("curation-panel");
    expect(await within(panel).findByRole("alert")).toHaveTextContent("資料庫讀取失敗");
    expect(console.error).toHaveBeenCalled();
    // everything else is there
    expect(screen.getByRole("heading", { name: "市場報告" })).toBeInTheDocument();
    expect(screen.getByText("全球市場規模達 12.5 億美元，預估年成長 8.2%。")).toBeInTheDocument();
    expect(screen.getByTestId("number-evidence")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "English" })).toBeInTheDocument();
    fail = false;
    await userEvent.click(within(panel).getByRole("button", { name: "重試" }));
    expect(await within(panel).findByRole("button", { name: "採用" })).toBeInTheDocument();
    expect(within(panel).queryByRole("alert")).toBeNull();
  });

  it("when the history cannot be refreshed after a save, the saved value stays and a notice shows", async () => {
    let gets = 0;
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1)),
      "GET /api/reports/1/curation": () =>
        ++gets === 1 ? json(200, { curation: curation(1), history: [] }) : json(500, { detail: "壞了" }),
      "PUT /api/reports/1/decision": () =>
        json(200, { curation: curation(1, { decision: "adopted" }), changed: true, warnings: [] }),
    });
    renderApp("/reports/1");
    const panel = await screen.findByTestId("curation-panel");
    await userEvent.click(await within(panel).findByRole("button", { name: "採用" }));
    // the history is closed (a closed <details>), and the notice is still seen
    expect(within(panel).getByTestId("curation-history")).not.toHaveAttribute("open");
    const notice = await within(panel).findByText("已儲存，但修改紀錄沒有更新，請重新整理頁面。");
    expect(notice).toBeVisible();
    expect(within(panel).getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true");
  });

  it("two saves in a row: a late answer of the first refresh never overwrites the newer one", async () => {
    const hist1: CurationHistoryRow[] = [ROW];
    const hist2: CurationHistoryRow[] = [{ ...ROW, field: "category", old_value: null, new_value: "Technology" }, ROW];
    const gets: Array<(r: Response) => void> = [];
    let puts = 0;
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1)),
      "GET /api/reports/1/curation": () => {
        // the first GET (page load) answers at once; the refreshes wait for the test
        if (gets.length === 0 && puts === 0) {
          gets.push(() => {});
          return json(200, { curation: curation(1), history: [] });
        }
        return new Promise<Response>((resolve) => gets.push(resolve));
      },
      "PUT /api/reports/1/decision": () =>
        json(200, { curation: curation(1, { decision: "adopted" }), changed: true, warnings: [] }),
      "PUT /api/reports/1/classification": () =>
        json(200, {
          curation: curation(1, {
            decision: "adopted",
            category: { value: "Technology", auto: "Competitors", user: "Technology" },
          }),
          changed: true,
          warnings: [],
        }),
    });
    renderApp("/reports/1");
    const panel = await screen.findByTestId("curation-panel");
    puts++;
    await userEvent.click(await within(panel).findByRole("button", { name: "採用" }));
    await waitFor(() => expect(gets).toHaveLength(2)); // refresh #1 is on its way
    await userEvent.selectOptions(within(panel).getByRole("combobox", { name: "子資料夾" }), "Technology");
    await waitFor(() => expect(gets).toHaveLength(3)); // refresh #2
    // #2 answers first, then the late #1 with older data
    gets[2](json(200, {
      curation: curation(1, {
        decision: "adopted",
        category: { value: "Technology", auto: "Competitors", user: "Technology" },
      }),
      history: hist2,
    }));
    await waitFor(() => expect(within(panel).getAllByTestId("history-row")).toHaveLength(2));
    gets[1](json(200, { curation: curation(1, { decision: "adopted" }), history: hist1 }));
    await new Promise((r) => setTimeout(r, 30));
    expect(within(panel).getAllByTestId("history-row")).toHaveLength(2);
    expect(within(panel).getByRole("combobox", { name: "子資料夾" })).toHaveValue("Technology");
    expect(within(panel).queryByText("已儲存，但修改紀錄沒有更新，請重新整理頁面。")).toBeNull();
  });

  it("a late failure of an older refresh does not raise the notice when a newer refresh worked", async () => {
    const gets: Array<(r: Response) => void> = [];
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1)),
      "GET /api/reports/1/curation": () => {
        if (gets.length === 0) {
          gets.push(() => {});
          return json(200, { curation: curation(1), history: [] });
        }
        return new Promise<Response>((resolve) => gets.push(resolve));
      },
      "PUT /api/reports/1/decision": () =>
        json(200, { curation: curation(1, { decision: "adopted" }), changed: true, warnings: [] }),
    });
    renderApp("/reports/1");
    const panel = await screen.findByTestId("curation-panel");
    await userEvent.click(await within(panel).findByRole("button", { name: "採用" }));
    await waitFor(() => expect(gets).toHaveLength(2));
    await userEvent.click(within(panel).getByRole("button", { name: "不採用" }));
    await waitFor(() => expect(gets).toHaveLength(3));
    gets[2](json(200, { curation: curation(1, { decision: "rejected" }), history: [ROW] }));
    await waitFor(() => expect(within(panel).getAllByTestId("history-row")).toHaveLength(1));
    gets[1](json(500, { detail: "壞了" }));
    await new Promise((r) => setTimeout(r, 30));
    expect(within(panel).queryByText("已儲存，但修改紀錄沒有更新，請重新整理頁面。")).toBeNull();
    expect(within(panel).getByRole("button", { name: "不採用" })).toHaveAttribute("aria-pressed", "true");
  });

  it("moving to another report loads that report's own state", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1, { title: "第一篇", duplicate_of: 2 })),
      "GET /api/reports/2": () => json(200, detail(2, { title: "第二篇" })),
      "GET /api/reports/1/curation": () => json(200, { curation: curation(1, { decision: "adopted" }), history: [] }),
      "GET /api/reports/2/curation": () => json(200, { curation: curation(2, { decision: "rejected" }), history: [] }),
    });
    renderApp("/reports/1");
    expect(await screen.findByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("link", { name: "原報告 #2" }));
    await screen.findByRole("heading", { name: "第二篇" });
    await waitFor(() => expect(screen.getByRole("button", { name: "不採用" })).toHaveAttribute("aria-pressed", "true"));
    expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "false");
  });
});
