import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json, type FakeHandler } from "../test/fakeFetch";
import { FakeEventSource, row } from "../test/fakeEventSource";
import { renderApp } from "../test/renderApp";

beforeEach(() => {
  FakeEventSource.reset();
  vi.stubGlobal("EventSource", FakeEventSource);
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

const RUNS = [
  {
    run_id: "abc123",
    started_at: "2026-11-26T13:00:00Z",
    ended_at: "2026-11-26T13:05:00Z",
    rows: 3,
    errors: 1,
    cost_usd: 0.5,
  },
];

function setup(activity: FakeHandler) {
  return installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/activity/runs": () => json(200, RUNS),
    "GET /api/activity": activity,
    "GET /api/reports/filters": () =>
      json(200, { topics: [], sources: [], categories: [], readers: [], relevance_levels: [], warning: null }),
    "GET /api/curation/reports": () => json(200, { items: [], page: 1, page_size: 20, total: 0, adopted_total: 0 }),
  });
}

const rowsOf = () => screen.getAllByTestId("activity-row");

describe("ActivityPage", () => {
  it("loads the newest rows, marks errors in red, then streams from the last id", async () => {
    const calls = setup(() =>
      json(200, {
        items: [row(3, { status: "error", error: "HTTP 404", step: "extract" }), row(2), row(1, { source: "claude-haiku-5-5", cost_usd: 0.021 })],
        page: 1,
        page_size: 100,
        total: 3,
      }),
    );
    renderApp("/activity");
    await waitFor(() => expect(rowsOf()).toHaveLength(3));
    expect(calls.find((c) => c.url.pathname === "/api/activity")?.url.searchParams.get("page_size")).toBe("100");
    const errorRow = rowsOf()[0];
    expect(errorRow).toHaveAttribute("data-status", "error");
    expect(errorRow.className).toContain("bg-danger-base/10");
    expect(within(errorRow).getByTestId("activity-error").className).toContain("text-danger");
    expect(within(errorRow).getByText("錯誤")).toBeInTheDocument();
    expect(within(errorRow).getByTestId("activity-error")).toHaveTextContent("HTTP 404");
    expect(within(errorRow).getByText("擷取全文")).toBeInTheDocument();
    expect(screen.getByTestId("error-toggle")).toHaveTextContent("目前畫面上有 1 筆錯誤");
    expect(screen.getByTestId("cost")).toHaveTextContent("US$0.021");

    const es = FakeEventSource.last();
    expect(es.params.get("after_id")).toBe("3");
    act(() => es.open());
    expect(screen.getByTestId("stream-status")).toHaveTextContent("已連線");
    act(() => es.activity(row(4, { reason: "新的一筆", cost_usd: 0.01 })));
    expect(rowsOf()[0]).toHaveTextContent("新的一筆");
    expect(rowsOf()).toHaveLength(4);
    act(() => es.activity(row(4, { reason: "新的一筆" })));
    expect(rowsOf()).toHaveLength(4);
  });

  it("empty: tells what will appear here", async () => {
    setup(() => json(200, { items: [], page: 1, page_size: 100, total: 0 }));
    renderApp("/activity");
    expect(await screen.findByTestId("empty")).toHaveTextContent("還沒有動態紀錄");
    expect(FakeEventSource.last().params.has("after_id")).toBe(false);
  });

  it("load error: message and retry", async () => {
    let fail = true;
    setup(() => (fail ? json(503, { detail: "x" }) : json(200, { items: [row(1)], page: 1, page_size: 100, total: 1 })));
    renderApp("/activity");
    expect(await screen.findByRole("alert")).toHaveTextContent("系統忙碌，請稍後再試");
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "重試" }));
    await waitFor(() => expect(rowsOf()).toHaveLength(1));
  });

  it("choosing a run filters the list and the stream and shows that run's cost", async () => {
    const calls = setup(() => json(200, { items: [row(5)], page: 1, page_size: 100, total: 1 }));
    renderApp("/activity");
    await waitFor(() => expect(rowsOf()).toHaveLength(1));
    const firstSource = FakeEventSource.last();
    await userEvent.selectOptions(screen.getByLabelText("選擇執行"), "abc123");
    await waitFor(() => expect(FakeEventSource.last().params.get("run_id")).toBe("abc123"));
    expect(firstSource.closed).toBe(true);
    const last = calls.filter((c) => c.url.pathname === "/api/activity").at(-1);
    expect(last?.url.searchParams.get("run_id")).toBe("abc123");
    expect(screen.getByTestId("where")).toHaveTextContent("/activity?run=abc123");
    await waitFor(() => expect(screen.getByTestId("cost")).toHaveTextContent("這次執行的花費：US$0.50"));
  });

  it("counts each AI call once: total rows (no model as source) repeat the cost of the calls", async () => {
    setup(() =>
      json(200, {
        items: [
          row(3, { step: "pipeline_run", source: null, cost_usd: 0.3 }),
          row(2, { step: "filter_run", source: null, cost_usd: 0.3 }),
          row(1, { step: "filter", source: "claude-haiku-5-5", cost_usd: 0.3 }),
        ],
        page: 1,
        page_size: 100,
        total: 3,
      }),
    );
    renderApp("/activity");
    await waitFor(() => expect(rowsOf()).toHaveLength(3));
    expect(screen.getByTestId("cost")).toHaveTextContent("US$0.30");
    await userEvent.selectOptions(screen.getByLabelText("選擇執行"), "abc123");
    await waitFor(() => expect(FakeEventSource.last().params.get("run_id")).toBe("abc123"));
    const es = FakeEventSource.last();
    act(() => {
      es.activity(row(4, { step: "summarize", source: "claude-sonnet-5-5", cost_usd: 0.02 }));
      es.activity(row(5, { step: "summarize_run", source: null, cost_usd: 0.02 }));
    });
    expect(screen.getByTestId("cost")).toHaveTextContent("這次執行的花費：US$0.52");
  });

  it("「只看錯誤」 still counts the cost of live rows it does not list", async () => {
    setup(() => json(200, { items: [], page: 1, page_size: 100, total: 0 }));
    renderApp("/activity?run=abc123&errors=1");
    await waitFor(() => expect(screen.getByTestId("cost")).toHaveTextContent("US$0.50"));
    act(() => FakeEventSource.last().activity(row(4, { source: "claude-haiku-5-5", cost_usd: 0.02 })));
    expect(screen.getByTestId("cost")).toHaveTextContent("US$0.52");
  });

  it("「只看錯誤」 asks the API for errors only and filters live rows", async () => {
    const calls = setup((url) =>
      url.searchParams.get("status") === "error"
        ? json(200, { items: [row(2, { status: "error", error: "失敗" })], page: 1, page_size: 100, total: 1 })
        : json(200, { items: [row(9)], page: 1, page_size: 1, total: 9 }),
    );
    renderApp("/activity?errors=1");
    await waitFor(() => expect(rowsOf()).toHaveLength(1));
    expect(calls.some((c) => c.url.searchParams.get("status") === "error")).toBe(true);
    const es = FakeEventSource.last();
    expect(es.params.get("after_id")).toBe("9");
    act(() => {
      es.activity(row(10));
      es.activity(row(11, { status: "error", error: "新錯誤" }));
    });
    expect(rowsOf()).toHaveLength(2);
    expect(rowsOf()[0]).toHaveTextContent("新錯誤");
  });

  it("「載入更早的紀錄」 asks for rows before the oldest one", async () => {
    const full = Array.from({ length: 100 }, (_, i) => row(200 - i));
    const calls = setup((url) =>
      url.searchParams.has("before_id")
        ? json(200, { items: [row(100), row(99)], page: 1, page_size: 100, total: 2 })
        : json(200, { items: full, page: 1, page_size: 100, total: 300 }),
    );
    renderApp("/activity");
    await waitFor(() => expect(rowsOf()).toHaveLength(100));
    await userEvent.click(screen.getByRole("button", { name: "載入更早的紀錄" }));
    await waitFor(() => expect(rowsOf()).toHaveLength(102));
    expect(calls.find((c) => c.url.searchParams.has("before_id"))?.url.searchParams.get("before_id")).toBe("101");
    expect(screen.getByText("沒有更早的紀錄了。")).toBeInTheDocument();
  });

  it("`logout` event: back to the login page remembering /activity", async () => {
    setup(() => json(200, { items: [row(1)], page: 1, page_size: 100, total: 1 }));
    renderApp("/activity");
    await waitFor(() => expect(rowsOf()).toHaveLength(1));
    const es = FakeEventSource.last();
    act(() => es.named("logout", { detail: "登入已過期或已登出" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/login?next=%2Factivity"));
    expect(es.closed).toBe(true);
  });

  it("leaving the page closes the live connection", async () => {
    setup(() => json(200, { items: [row(1)], page: 1, page_size: 100, total: 1 }));
    renderApp("/activity");
    await waitFor(() => expect(rowsOf()).toHaveLength(1));
    const es = FakeEventSource.last();
    await userEvent.click(screen.getByRole("link", { name: "挑選與歸類" }));
    await waitFor(() => expect(es.closed).toBe(true));
  });
});
