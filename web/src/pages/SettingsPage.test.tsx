import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FakeEventSource } from "../test/fakeEventSource";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import type { SettingsRun, SettingsSaveBody, SettingsState } from "../lib/types";

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  FakeEventSource.reset();
  vi.stubGlobal("EventSource", FakeEventSource);
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const TOPICS = [
  { id: "MT-01", name_zh: "工業乙太網路交換器", priority: "P1", enabled: true },
  { id: "MT-02", name_zh: "工業無線", priority: "P1", enabled: true },
  { id: "TE-01", name_zh: "邊緣運算", priority: "P2", enabled: false },
  { id: "TE-02", name_zh: "資安", priority: "P3", enabled: false },
];

const RUN: SettingsRun = {
  id: 3,
  trigger: "schedule",
  status: "ok",
  run_id: "abc123def456",
  started_at: "2026-12-06T19:00:05Z",
  finished_at: "2026-12-06T19:20:00Z",
  message: "新增 12 篇",
};

function settings(over: Partial<SettingsState> = {}): SettingsState {
  return {
    schedule: { enabled: false, weekday: 0, hour: 3, minute: 0, timezone: "Asia/Taipei" },
    limits: { monthly_ai_budget_usd: 10, max_searches_per_run: 150, max_cost_usd_per_run: 3 },
    topics: TOPICS,
    topics_error: null,
    budget: { month_spent_usd: 1.23, monthly_limit_usd: 10, exceeded: false },
    scheduler_active: true,
    has_search_key: true,
    has_ai_key: true,
    next_run_at: null,
    running: false,
    runs: [],
    updated_at: "2026-12-03T03:04:05.123Z",
    ...over,
  };
}

function setup(initial: SettingsState, extra: Record<string, FakeHandler> = {}): FakeCall[] {
  return installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/settings": () => json(200, initial),
    "GET /api/activity/runs": () => json(200, []),
    "GET /api/activity": () => json(200, { items: [], page: 1, page_size: 100, total: 0 }),
    ...extra,
  });
}

const puts = (calls: FakeCall[], path = "/api/settings") =>
  calls.filter((c) => c.method === "PUT" && c.url.pathname === path);
const bodyOf = (c: FakeCall): SettingsSaveBody => JSON.parse(String(c.init.body)) as SettingsSaveBody;

function typeInto(label: string | RegExp, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

describe("SettingsPage", () => {
  it("the menu item 設定 is a link and the page shows the server values", async () => {
    setup(settings());
    renderApp("/settings");
    expect(await screen.findByLabelText("啟用每週排程")).not.toBeChecked();
    expect(screen.getByRole("heading", { name: "設定" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "設定" })).toHaveAttribute("href", "/settings");
    expect(screen.getByLabelText("星期")).toHaveValue("0");
    expect(screen.getByLabelText("時")).toHaveValue(3);
    expect(screen.getByLabelText("分")).toHaveValue(0);
    expect(screen.getByLabelText("每月 AI 花費上限（US$）")).toHaveValue(10);
    expect(screen.getByLabelText("每次 Tavily 搜尋上限（次）")).toHaveValue(150);
    expect(screen.getByLabelText("每次 AI 花費上限（US$）")).toHaveValue(3);
    expect(screen.getByText(/本月已花/)).toHaveTextContent("US$1.23");
    expect(screen.getByText(/以上時間都是台灣時間/)).toBeInTheDocument();
  });

  it("weekday labels run Monday to Sunday", async () => {
    setup(settings());
    renderApp("/settings");
    const select = await screen.findByLabelText("星期");
    const names = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(names).toEqual(["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]);
  });

  it("shows next_run_at converted to Taipei time, not the browser zone", async () => {
    // 2026-12-06T19:00Z is Monday 2026-12-07 03:00 in Taipei
    setup(settings({ schedule: { enabled: true, weekday: 0, hour: 3, minute: 0, timezone: "Asia/Taipei" }, next_run_at: "2026-12-06T19:00:00Z" }));
    renderApp("/settings");
    expect(await screen.findByTestId("next-run")).toHaveTextContent("下次執行：2026-12-07 03:00（台灣時間）");
  });

  it("schedule on but the server runs no scheduler: no next-run time, says the server schedule is off", async () => {
    setup(
      settings({
        schedule: { enabled: true, weekday: 0, hour: 3, minute: 0, timezone: "Asia/Taipei" },
        scheduler_active: false,
        next_run_at: null,
      }),
    );
    renderApp("/settings");
    const next = await screen.findByTestId("next-run");
    expect(next).toHaveTextContent("排程沒有開啟（伺服器）");
    expect(next).not.toHaveTextContent("下次執行");
  });

  it("when the schedule is off there is no next-run time", async () => {
    setup(settings());
    renderApp("/settings");
    expect(await screen.findByTestId("next-run")).toHaveTextContent("排程關閉中");
  });

  it("checkboxes reflect the server values and group counts are shown", async () => {
    setup(settings());
    renderApp("/settings");
    expect(await screen.findByLabelText(/MT-01/)).toBeChecked();
    expect(screen.getByLabelText(/MT-02/)).toBeChecked();
    expect(screen.getByLabelText(/TE-01/)).not.toBeChecked();
    expect(screen.getByLabelText(/TE-02/)).not.toBeChecked();
    expect(screen.getByTestId("topic-count")).toHaveTextContent("已啟用 2／4");
    expect(screen.getByTestId("group-P1")).toHaveTextContent("P1");
    expect(screen.getByLabelText(/MT-01/)).toHaveAttribute("autocomplete", "off");
  });

  it("select-all and select-none work per priority group", async () => {
    setup(settings());
    renderApp("/settings");
    await screen.findByLabelText(/MT-01/);
    await userEvent.click(screen.getByRole("button", { name: "P2 全選" }));
    expect(screen.getByLabelText(/TE-01/)).toBeChecked();
    expect(screen.getByLabelText(/TE-02/)).not.toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "P1 全不選" }));
    expect(screen.getByLabelText(/MT-01/)).not.toBeChecked();
    expect(screen.getByLabelText(/MT-02/)).not.toBeChecked();
    expect(screen.getByTestId("topic-count")).toHaveTextContent("已啟用 1／4");
  });

  it("save sends the exact body (all topics, updated_at) with X-MIR-Request, then shows 已儲存 and the response values", async () => {
    const saved = settings({
      schedule: { enabled: true, weekday: 2, hour: 4, minute: 30, timezone: "Asia/Taipei" },
      limits: { monthly_ai_budget_usd: 8.5, max_searches_per_run: 100, max_cost_usd_per_run: 2.5 },
      topics: TOPICS.map((t) => (t.id === "TE-01" ? { ...t, enabled: true } : t)),
      next_run_at: "2026-12-09T20:30:00Z",
      updated_at: "2026-12-04T01:00:00.000Z",
    });
    const calls = setup(settings(), { "PUT /api/settings": () => json(200, saved) });
    renderApp("/settings");
    await screen.findByLabelText(/MT-01/);
    await userEvent.click(screen.getByLabelText("啟用每週排程"));
    await userEvent.selectOptions(screen.getByLabelText("星期"), "2");
    typeInto("時", "4");
    typeInto("分", "30");
    typeInto("每月 AI 花費上限（US$）", "8.5");
    typeInto("每次 Tavily 搜尋上限（次）", "100");
    typeInto("每次 AI 花費上限（US$）", "2.5");
    await userEvent.click(screen.getByLabelText(/TE-01/));
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));

    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    const call = puts(calls)[0];
    expect(new Headers(call.init.headers).get("X-MIR-Request")).toBe("1");
    expect(bodyOf(call)).toEqual({
      schedule: { enabled: true, weekday: 2, hour: 4, minute: 30 },
      limits: { monthly_ai_budget_usd: 8.5, max_searches_per_run: 100, max_cost_usd_per_run: 2.5 },
      topics: { "MT-01": true, "MT-02": true, "TE-01": true, "TE-02": false },
      updated_at: "2026-12-03T03:04:05.123Z",
    });
    expect(await screen.findByText("已儲存")).toBeInTheDocument();
    expect(screen.getByTestId("next-run")).toHaveTextContent("2026-12-10 04:30");

    // a second save uses the new updated_at
    await userEvent.click(screen.getByLabelText(/TE-02/));
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(2));
    expect(bodyOf(puts(calls)[1]).updated_at).toBe("2026-12-04T01:00:00.000Z");
  });

  it("sends updated_at null when nothing has been saved yet", async () => {
    const calls = setup(settings({ updated_at: null }), { "PUT /api/settings": () => json(200, settings()) });
    renderApp("/settings");
    await userEvent.click(await screen.findByLabelText(/TE-01/));
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(bodyOf(puts(calls)[0]).updated_at).toBeNull();
  });

  it("save is disabled until something changes, and while saving", async () => {
    let release: (r: Response) => void = () => {};
    const calls = setup(settings(), {
      "PUT /api/settings": () => new Promise<Response>((resolve) => (release = resolve)),
    });
    renderApp("/settings");
    const button = await screen.findByRole("button", { name: "儲存設定" });
    expect(button).toBeDisabled();
    await userEvent.click(screen.getByLabelText(/TE-01/));
    expect(button).toBeEnabled();
    await userEvent.click(button);
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(screen.getByRole("button", { name: "儲存中…" })).toBeDisabled();
    await act(async () => release(json(200, settings())));
    await screen.findByText("已儲存");
  });

  it("409 shows the conflict message", async () => {
    setup(settings(), { "PUT /api/settings": () => json(409, { detail: "x" }) });
    renderApp("/settings");
    await userEvent.click(await screen.findByLabelText(/TE-01/));
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("設定已在別處被修改，請重新整理");
    expect(errorSpy).toHaveBeenCalled();
    // the edit is still there
    expect(screen.getByLabelText(/TE-01/)).toBeChecked();
  });

  it("a server 422 message is shown", async () => {
    setup(settings(), { "PUT /api/settings": () => json(422, { detail: "未知的主題 ID" }) });
    renderApp("/settings");
    await userEvent.click(await screen.findByLabelText(/TE-01/));
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("未知的主題 ID");
  });

  it("a save that does not answer fails after 30 seconds as a lost connection", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
    const calls = setup(settings(), {
      "PUT /api/settings": (_u, init) =>
        new Promise<Response>((_resolve, reject) => {
          init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        }),
    });
    renderApp("/settings");
    await userEvent.click(await screen.findByLabelText(/TE-01/));
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("伺服器太久沒有回應");
    expect(screen.getByRole("button", { name: "儲存設定" })).toBeEnabled();
  });

  it.each([
    ["時", "24", /時.*0.*23/],
    ["分", "60", /分.*0.*59/],
    ["每月 AI 花費上限（US$）", "1001", /每月.*0.*1000/],
    ["每次 Tavily 搜尋上限（次）", "0", /搜尋.*1.*1000/],
    ["每次 AI 花費上限（US$）", "0.05", /每次 AI.*0\.1.*50/],
    ["每次 AI 花費上限（US$）", "", /每次 AI/],
  ])("client-side validation: %s = %s shows a message and blocks save", async (label, value, message) => {
    const calls = setup(settings());
    renderApp("/settings");
    await screen.findByLabelText(/MT-01/);
    typeInto(label, value);
    expect(await screen.findByTestId("validation")).toHaveTextContent(message);
    expect(screen.getByRole("button", { name: "儲存設定" })).toBeDisabled();
    expect(puts(calls)).toHaveLength(0);
  });

  it("a non-integer hour or search count is rejected", async () => {
    setup(settings());
    renderApp("/settings");
    await screen.findByLabelText(/MT-01/);
    typeInto("時", "3.5");
    expect(await screen.findByTestId("validation")).toHaveTextContent(/時/);
    typeInto("時", "3");
    typeInto("每次 Tavily 搜尋上限（次）", "10.5");
    expect(await screen.findByTestId("validation")).toHaveTextContent(/搜尋/);
  });

  it("unsaved changes ask the browser to confirm leaving (beforeunload); saved ones do not", async () => {
    setup(settings(), { "PUT /api/settings": () => json(200, settings()) });
    renderApp("/settings");
    await screen.findByLabelText(/MT-01/);
    const fire = () => {
      const e = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(e);
      return e.defaultPrevented;
    };
    expect(fire()).toBe(false);
    await userEvent.click(screen.getByLabelText(/TE-01/));
    expect(fire()).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    await screen.findByText("已儲存");
    expect(fire()).toBe(false);
  });

  it("budget exceeded and topics_error show in a red alert; scheduler_active false shows the grey note", async () => {
    setup(
      settings({
        budget: { month_spent_usd: 10.5, monthly_limit_usd: 10, exceeded: true },
        topics_error: "找不到關鍵字檔",
        scheduler_active: false,
        topics: [],
      }),
    );
    renderApp("/settings");
    const alerts = await screen.findAllByRole("alert");
    const text = alerts.map((a) => a.textContent).join("|");
    expect(text).toContain("本月 AI 花費 US$10.50 已達上限 US$10，系統已停止呼叫 AI");
    expect(text).toContain("找不到關鍵字檔");
    expect(screen.getByTestId("scheduler-off")).toHaveTextContent("這台伺服器沒有開啟排程功能（本機開發正常）");
  });

  it("no alert and no grey note when everything is fine", async () => {
    setup(settings());
    renderApp("/settings");
    await screen.findByLabelText(/MT-01/);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByTestId("scheduler-off")).toBeNull();
  });

  it("run now asks first in the page (no window.confirm); cancel sends nothing; confirm sends PUT {} and shows success", async () => {
    const confirmSpy = vi.fn(() => true);
    vi.stubGlobal("confirm", confirmSpy);
    let runs: SettingsRun[] = [];
    const calls = setup(settings(), {
      "GET /api/settings": () => json(200, settings({ running: runs.length > 0, runs })),
      "PUT /api/settings/run-now": () => {
        runs = [{ ...RUN, id: 4, trigger: "manual", status: "running", finished_at: null, message: null }];
        return json(202, { run: runs[0] });
      },
    });
    renderApp("/settings");
    await userEvent.click(await screen.findByRole("button", { name: "立即執行一次" }));
    const group = screen.getByRole("group", { name: "確認立即執行" });
    expect(group).toHaveTextContent("會使用 Tavily 額度並花 AI 費用（每次上限 US$3）");
    await userEvent.click(within(group).getByRole("button", { name: "取消" }));
    expect(screen.queryByRole("group", { name: "確認立即執行" })).toBeNull();
    expect(puts(calls, "/api/settings/run-now")).toHaveLength(0);

    await userEvent.click(screen.getByRole("button", { name: "立即執行一次" }));
    await userEvent.click(screen.getByRole("button", { name: "確定立即執行" }));
    await waitFor(() => expect(puts(calls, "/api/settings/run-now")).toHaveLength(1));
    const call = puts(calls, "/api/settings/run-now")[0];
    expect(call.init.body).toBe("{}");
    expect(new Headers(call.init.headers).get("X-MIR-Request")).toBe("1");
    expect(await screen.findByTestId("run-now-status")).toHaveTextContent("已開始，進度看即時動態");
    expect(confirmSpy).not.toHaveBeenCalled();
    // the page was refetched: the run now shows in the table and the button is off while running
    await waitFor(() => expect(calls.filter((c) => c.method === "GET" && c.url.pathname === "/api/settings")).toHaveLength(2));
    expect(await screen.findByTestId("runs-table")).toHaveTextContent("手動");
    expect(screen.getByRole("button", { name: "立即執行一次" })).toBeDisabled();
  });

  it.each([
    [501, "這台伺服器沒有開啟排程功能"],
    [501, "伺服器沒有設定 Tavily key"],
    [429, "本月 AI 花費已達上限"],
    [409, "已經有一次蒐集在執行"],
  ])("run now %i shows the backend message: %s", async (status, detail) => {
    setup(settings(), { "PUT /api/settings/run-now": () => json(status, { detail }) });
    renderApp("/settings");
    await userEvent.click(await screen.findByRole("button", { name: "立即執行一次" }));
    await userEvent.click(screen.getByRole("button", { name: "確定立即執行" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(detail);
    expect(screen.queryByTestId("run-now-status")).toBeNull();
    expect(errorSpy).toHaveBeenCalled();
  });

  it("run now keeps unsaved edits and warns that it uses the saved settings", async () => {
    setup(settings(), { "PUT /api/settings/run-now": () => json(202, { run: RUN }) });
    renderApp("/settings");
    await userEvent.click(await screen.findByLabelText(/TE-01/));
    expect(screen.getByTestId("run-now-dirty")).toHaveTextContent("已儲存的設定");
    await userEvent.click(screen.getByRole("button", { name: "立即執行一次" }));
    await userEvent.click(screen.getByRole("button", { name: "確定立即執行" }));
    await screen.findByTestId("run-now-status");
    expect(screen.getByLabelText(/TE-01/)).toBeChecked();
  });

  it("the recent runs table lists start, end, trigger, status, message and the run_id text", async () => {
    setup(
      settings({
        runs: [
          RUN,
          { ...RUN, id: 2, trigger: "manual", status: "error", run_id: null, finished_at: null, message: "沒有啟用的主題" },
        ],
      }),
    );
    renderApp("/settings");
    const table = await screen.findByTestId("runs-table");
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3); // header + 2
    expect(rows[1]).toHaveTextContent("2026-12-07 03:00");
    expect(rows[1]).toHaveTextContent("2026-12-07 03:20");
    expect(rows[1]).toHaveTextContent("排程");
    expect(rows[1]).toHaveTextContent("成功");
    expect(rows[1]).toHaveTextContent("新增 12 篇");
    expect(rows[1]).toHaveTextContent("abc123def456");
    expect(rows[2]).toHaveTextContent("手動");
    expect(rows[2]).toHaveTextContent("失敗");
    expect(rows[2]).toHaveTextContent("沒有啟用的主題");
  });

  it("a skipped run (slot not run: busy or monthly cap) is labelled 已跳過 with its reason", async () => {
    setup(
      settings({
        runs: [
          { ...RUN, id: 3, status: "skipped", run_id: null, finished_at: RUN.started_at, message: "slot 沒有執行：本月 AI 花費已達上限" },
          { ...RUN, id: 4, status: "interrupted", message: "伺服器重開" },
        ],
      }),
    );
    renderApp("/settings");
    const rows = within(await screen.findByTestId("runs-table")).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("已跳過");
    expect(rows[1]).toHaveTextContent("本月 AI 花費已達上限");
    expect(rows[1]).not.toHaveTextContent("skipped");
    expect(rows[2]).toHaveTextContent("已中斷");
  });

  it("no runs: says so instead of an empty table", async () => {
    setup(settings());
    renderApp("/settings");
    expect(await screen.findByText("還沒有執行過")).toBeInTheDocument();
    expect(screen.queryByTestId("runs-table")).toBeNull();
  });

  it("load failure shows the message with retry and logs it", async () => {
    let fail = true;
    setup(settings(), { "GET /api/settings": () => (fail ? json(503, { detail: "x" }) : json(200, settings())) });
    renderApp("/settings");
    expect(await screen.findByRole("alert")).toHaveTextContent("系統忙碌，請稍後再試");
    expect(errorSpy).toHaveBeenCalled();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "重試" }));
    expect(await screen.findByLabelText("啟用每週排程")).toBeInTheDocument();
  });
});

describe("SettingsPage races and guards", () => {
  function pendingSave() {
    let release: (r: Response) => void = () => {};
    const handler: FakeHandler = () => new Promise<Response>((resolve) => (release = resolve));
    return { handler, release: (r: Response) => release(r) };
  }

  it("while a save is pending the fields are disabled; an edit that still gets in survives the answer", async () => {
    const pending = pendingSave();
    const calls = setup(settings(), { "PUT /api/settings": pending.handler });
    renderApp("/settings");
    await userEvent.click(await screen.findByLabelText(/TE-01/));
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(screen.getByLabelText("時")).toBeDisabled();
    expect(screen.getByLabelText(/TE-02/)).toBeDisabled();
    expect(screen.getByLabelText("啟用每週排程")).toBeDisabled();

    fireEvent.change(screen.getByLabelText("時"), { target: { value: "5" } });
    expect(screen.getByRole("button", { name: "儲存中…" })).toBeDisabled();

    await act(async () =>
      pending.release(json(200, settings({ topics: TOPICS.map((t) => (t.id === "TE-01" ? { ...t, enabled: true } : t)), updated_at: "2026-12-04T01:00:00.000Z" }))),
    );
    await screen.findByText("已儲存");
    expect(screen.getByLabelText("時")).toHaveValue(5);
    expect(screen.getByLabelText(/TE-01/)).toBeChecked();
    expect(screen.getByRole("button", { name: "儲存設定" })).toBeEnabled();
  });

  it("an edit made while saving is not wiped by the answer", async () => {
    const pending = pendingSave();
    const calls = setup(settings(), { "PUT /api/settings": pending.handler });
    renderApp("/settings");
    await userEvent.click(await screen.findByLabelText(/TE-01/));
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    fireEvent.change(screen.getByLabelText("分"), { target: { value: "15" } });
    await act(async () =>
      pending.release(json(200, settings({ topics: TOPICS.map((t) => (t.id === "TE-01" ? { ...t, enabled: true } : t)), updated_at: "2026-12-04T01:00:00.000Z" }))),
    );
    await screen.findByText("已儲存");
    expect(screen.getByLabelText("分")).toHaveValue(15);
  });

  it("run now cannot be opened or confirmed while a save is in flight; starting a save closes an open confirmation; the cost shown is the new one", async () => {
    const pending = pendingSave();
    const calls = setup(settings(), { "PUT /api/settings": pending.handler, "PUT /api/settings/run-now": () => json(202, { run: RUN }) });
    renderApp("/settings");
    await userEvent.click(await screen.findByLabelText(/TE-01/));
    await userEvent.click(screen.getByRole("button", { name: "立即執行一次" }));
    expect(screen.getByRole("group", { name: "確認立即執行" })).toHaveTextContent("US$3");
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(screen.queryByRole("group", { name: "確認立即執行" })).toBeNull();
    expect(screen.getByRole("button", { name: "立即執行一次" })).toBeDisabled();

    await act(async () =>
      pending.release(json(200, settings({ limits: { monthly_ai_budget_usd: 10, max_searches_per_run: 150, max_cost_usd_per_run: 5 }, updated_at: "2026-12-04T01:00:00.000Z" }))),
    );
    await screen.findByText("已儲存");
    await userEvent.click(screen.getByRole("button", { name: "立即執行一次" }));
    expect(screen.getByRole("group", { name: "確認立即執行" })).toHaveTextContent("US$5");
  });

  it("a double click on the confirm button sends exactly one run-now PUT", async () => {
    let release: (r: Response) => void = () => {};
    const calls = setup(settings(), {
      "PUT /api/settings/run-now": () => new Promise<Response>((resolve) => (release = resolve)),
    });
    renderApp("/settings");
    await userEvent.click(await screen.findByRole("button", { name: "立即執行一次" }));
    await userEvent.dblClick(screen.getByRole("button", { name: "確定立即執行" }));
    await waitFor(() => expect(puts(calls, "/api/settings/run-now")).toHaveLength(1));
    await act(async () => release(json(202, { run: RUN })));
    await screen.findByTestId("run-now-status");
    expect(puts(calls, "/api/settings/run-now")).toHaveLength(1);
  });

  it.each([
    [{ scheduler_active: false }, "這台伺服器沒有開啟排程功能"],
    [{ has_search_key: false }, "伺服器沒有設定 Tavily key"],
    [{ has_ai_key: false }, "伺服器沒有設定 AI key"],
    [{ budget: { month_spent_usd: 10.5, monthly_limit_usd: 10, exceeded: true } }, "本月 AI 花費已達上限"],
  ] as [Partial<SettingsState>, string][])("run now is disabled with the reason shown (%#)", async (over, reason) => {
    const calls = setup(settings(over));
    renderApp("/settings");
    const button = await screen.findByRole("button", { name: "立即執行一次" });
    expect(button).toBeDisabled();
    expect(screen.getByTestId("run-now-blocked")).toHaveTextContent(reason);
    await userEvent.click(button);
    expect(screen.queryByRole("group", { name: "確認立即執行" })).toBeNull();
    expect(puts(calls, "/api/settings/run-now")).toHaveLength(0);
  });

  it("no blocked note when run now is possible", async () => {
    setup(settings());
    renderApp("/settings");
    await screen.findByRole("button", { name: "立即執行一次" });
    expect(screen.queryByTestId("run-now-blocked")).toBeNull();
  });

  it("a run-now that times out says the run may have started and reads the state again", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
    let runsNow: SettingsRun[] = [];
    const calls = setup(settings(), {
      "GET /api/settings": () => json(200, settings({ running: runsNow.length > 0, runs: runsNow })),
      "PUT /api/settings/run-now": (_u, init) =>
        new Promise<Response>((_resolve, reject) => {
          init.signal?.addEventListener("abort", () => {
            runsNow = [{ ...RUN, id: 9, trigger: "manual", status: "running", finished_at: null, message: null }];
            reject(new DOMException("aborted", "AbortError"));
          });
        }),
    });
    renderApp("/settings");
    await userEvent.click(await screen.findByRole("button", { name: "立即執行一次" }));
    await userEvent.click(screen.getByRole("button", { name: "確定立即執行" }));
    await waitFor(() => expect(puts(calls, "/api/settings/run-now")).toHaveLength(1));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("可能已經開始");
    await waitFor(() => expect(calls.filter((c) => c.method === "GET" && c.url.pathname === "/api/settings")).toHaveLength(2));
    expect(await screen.findByTestId("runs-table")).toHaveTextContent("手動");
    expect(screen.getByRole("button", { name: "立即執行一次" })).toBeDisabled();
  });

  it("a toggled topic checkbox keeps keyboard focus (the rebuilt checkbox is focused again)", async () => {
    setup(settings());
    renderApp("/settings");
    const box = await screen.findByLabelText(/TE-01/);
    box.focus();
    await userEvent.keyboard(" ");
    const after = screen.getByLabelText(/TE-01/);
    expect(after).toBeChecked();
    expect(after).toHaveFocus();
    await userEvent.keyboard(" ");
    expect(screen.getByLabelText(/TE-01/)).not.toBeChecked();
    expect(screen.getByLabelText(/TE-01/)).toHaveFocus();
    // the schedule switch too
    await userEvent.click(screen.getByLabelText("啟用每週排程"));
    expect(screen.getByLabelText("啟用每週排程")).toHaveFocus();
  });

  it("shows Taipei time even when the machine zone is different", async () => {
    const before = process.env.TZ;
    // Node keeps the last zone after `delete process.env.TZ`, so remember the real one and set it back
    const machineZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    process.env.TZ = "America/Los_Angeles";
    try {
      // proves the machine zone really differs: 19:00Z is 11:00 in Los Angeles, 03:00 in Taipei
      expect(new Date("2026-12-06T19:00:00Z").getHours()).toBe(11);
      setup(
        settings({
          schedule: { enabled: true, weekday: 0, hour: 3, minute: 0, timezone: "Asia/Taipei" },
          next_run_at: "2026-12-06T19:00:00Z",
          runs: [RUN],
        }),
      );
      renderApp("/settings");
      expect(await screen.findByTestId("next-run")).toHaveTextContent("下次執行：2026-12-07 03:00（台灣時間）");
      expect(screen.getByTestId("runs-table")).toHaveTextContent("2026-12-07 03:00");
    } finally {
      process.env.TZ = before ?? machineZone;
    }
  });
});

describe("ActivityPage budget banner", () => {
  const rowsHandler: FakeHandler = () => json(200, { items: [], page: 1, page_size: 100, total: 0 });

  it("shows the red banner when the monthly budget is exceeded, loaded once", async () => {
    const calls = setup(settings({ budget: { month_spent_usd: 10.5, monthly_limit_usd: 10, exceeded: true } }), {
      "GET /api/activity": rowsHandler,
    });
    renderApp("/activity");
    const banner = await screen.findByTestId("budget-banner");
    expect(banner).toHaveAttribute("role", "alert");
    expect(banner).toHaveTextContent("本月 AI 花費 US$10.50 已達上限 US$10，系統已停止呼叫 AI");
    expect(calls.filter((c) => c.url.pathname === "/api/settings")).toHaveLength(1);
  });

  it("no banner when under the limit", async () => {
    const calls = setup(settings(), { "GET /api/activity": rowsHandler });
    renderApp("/activity");
    await waitFor(() => expect(calls.some((c) => c.url.pathname === "/api/settings")).toBe(true));
    await screen.findByTestId("empty");
    expect(screen.queryByTestId("budget-banner")).toBeNull();
  });

  it("a failing settings request only logs; the page still works", async () => {
    setup(settings(), { "GET /api/settings": () => json(500, { detail: "boom" }), "GET /api/activity": rowsHandler });
    renderApp("/activity");
    expect(await screen.findByTestId("empty")).toBeInTheDocument();
    await waitFor(() => expect(errorSpy).toHaveBeenCalled());
    expect(screen.queryByTestId("budget-banner")).toBeNull();
    expect(screen.queryByText(/伺服器暫時沒有回應/)).toBeNull();
  });
});

// ---------- motion.feature: success toasts and checks on the settings page ----------
describe("SettingsPage motion", () => {
  const toastTexts = () => screen.queryAllByTestId("toast").map((el) => el.textContent);

  it("M-09 save shows a check and the toast 設定已儲存, next to the existing 已儲存", async () => {
    setup(settings(), { "PUT /api/settings": () => json(200, settings({ updated_at: "2026-12-04T01:00:00.000Z" })) });
    renderApp("/settings");
    await userEvent.click(await screen.findByLabelText(/TE-01/));
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    expect(await screen.findByText("已儲存")).toBeInTheDocument();
    expect(toastTexts()).toEqual(["設定已儲存"]);
    expect(screen.getAllByTestId("saved-tick")).toHaveLength(1);
  });

  it("M-09 run now shows the toast 已開始蒐集", async () => {
    setup(settings(), { "PUT /api/settings/run-now": () => json(202, { run: { ...RUN, status: "running" } }) });
    renderApp("/settings");
    await userEvent.click(await screen.findByRole("button", { name: "立即執行一次" }));
    await userEvent.click(screen.getByRole("button", { name: "確定立即執行" }));
    expect(await screen.findByTestId("run-now-status")).toBeInTheDocument();
    await waitFor(() => expect(toastTexts()).toEqual(["已開始蒐集"]));
  });

  it("M-06 a failed save shows its alert and no toast, no check", async () => {
    setup(settings(), { "PUT /api/settings": () => json(409, { detail: "x" }) });
    renderApp("/settings");
    await userEvent.click(await screen.findByLabelText(/TE-01/));
    await userEvent.click(screen.getByRole("button", { name: "儲存設定" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("設定已在別處被修改，請重新整理");
    expect(toastTexts()).toEqual([]);
    expect(screen.queryByTestId("saved-tick")).toBeNull();
  });

  it("M-11 changing the interface language shows a toast written in the new language", async () => {
    setup(settings());
    renderApp("/settings");
    await userEvent.click(await screen.findByRole("radio", { name: "English" }));
    await waitFor(() => expect(toastTexts()).toEqual(["Interface language changed"]));
    // choosing the language already in use is not a change
    await userEvent.click(screen.getByRole("radio", { name: "English" }));
    expect(toastTexts()).toEqual(["Interface language changed"]);
  });
});
