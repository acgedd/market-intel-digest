import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { allRoutes, newsletterFixture, quiet, storeLang, stubStream } from "../test/i18nKit";
import { installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { SAVE_TIMEOUT_MS } from "../lib/timeout";
import type { ExcludedReport, NewsletterState } from "../lib/types";

/**
 * 「已用於電子報」 (docs/features/newsletter_used.feature): the 電子報 page. A report that was used in an earlier week is
 * in the 「未放入的採用報告」 list with the code newsletter.excluded.used; only those rows have a 加回 button.
 * (NU-06 the list, NU-11 add back, NU-14 a failure, NU-15 no double request, NU-18 English.)
 */

const USED: ExcludedReport = {
  id: 5,
  title: "Used report",
  reason: "已用於 12/08 電子報",
  reader: null,
  code: "newsletter.excluded.used",
  params: { date: "2026-12-08" },
};
const DUPLICATE: ExcludedReport = {
  id: 7,
  title: "Duplicate report",
  reason: "近似重複（和 #6 重複）",
  reader: null,
  code: "newsletter.excluded.duplicate",
  params: { kept_id: 6 },
};
const OVER_CAP: ExcludedReport = {
  id: 9,
  title: "Over the cap",
  reason: "超過每份 8 篇上限",
  reader: "研發",
  code: "newsletter.excluded.over_cap",
  params: { cap: 8 },
};

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  quiet();
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
  stubStream();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

/** The state after the add back: the report is planned for 產品經理 and gone from the left-out list. */
function afterAddBack(excluded: ExcludedReport[]): NewsletterState {
  const state = newsletterFixture(excluded);
  const pm = state.readers.find((r) => r.key === "pm")!;
  pm.planned = [...pm.planned, { id: 5, title: "Used report", score: 3 }];
  return state;
}

/** Fake backend: GET /api/newsletter answers `states` one after the other (the last one repeats). */
function setup(states: NewsletterState[], put?: FakeHandler): { calls: FakeCall[]; puts: () => FakeCall[]; gets: () => FakeCall[] } {
  let n = 0;
  const calls = installFetch(
    allRoutes({
      "GET /api/newsletter": () => json(200, states[Math.min(n++, states.length - 1)]),
      "PUT /api/reports/5/newsletter-use": put ?? (() => json(200, { report_id: 5, newsletter_used: null })),
    }),
  );
  return {
    calls,
    puts: () => calls.filter((c) => c.method === "PUT"),
    gets: () => calls.filter((c) => c.method === "GET" && c.url.pathname === "/api/newsletter"),
  };
}

const list = () => screen.findByTestId("excluded-list");
const rowOf = async (title: string) => {
  const found = within(await list()).getAllByRole("listitem").find((li) => (li.textContent ?? "").includes(title));
  if (!found) throw new Error(`no row for ${title}`);
  return found;
};

describe("NewsletterPage: used reports and 加回", () => {
  it("NU-06 a used report is in the left-out list with its reason in Chinese, once", async () => {
    setup([newsletterFixture([USED, DUPLICATE])]);
    renderApp("/newsletter");
    const items = within(await list()).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Used report");
    expect(items[0]).toHaveTextContent("已用於 12/08 電子報");
    expect(items[0]).not.toHaveTextContent("（讀者："); // a used report belongs to no reader
  });

  it("NU-11 only the rows with the code newsletter.excluded.used have a 加回 button", async () => {
    setup([newsletterFixture([USED, DUPLICATE, OVER_CAP])]);
    renderApp("/newsletter");
    const used = await rowOf("Used report");
    expect(within(used).getByRole("button", { name: "加回" })).toBeEnabled();
    expect(within(await rowOf("Duplicate report")).queryByRole("button")).toBeNull();
    expect(within(await rowOf("Over the cap")).queryByRole("button")).toBeNull();
    expect(within(await list()).getAllByRole("button")).toHaveLength(1);
  });

  it("NU-11 a row whose reason merely sounds like it (no code) has no button", async () => {
    setup([newsletterFixture([{ ...USED, code: null, params: null }])]);
    renderApp("/newsletter");
    expect(within(await rowOf("Used report")).queryByRole("button")).toBeNull();
  });

  it("NU-11 pressing 加回 sends PUT /api/reports/{id}/newsletter-use {returned: true} with X-MIR-Request, then reloads the page data", async () => {
    const { puts, gets } = setup([newsletterFixture([USED, DUPLICATE]), afterAddBack([DUPLICATE])]);
    renderApp("/newsletter");
    await userEvent.click(within(await rowOf("Used report")).getByRole("button", { name: "加回" }));

    await waitFor(() => expect(puts()).toHaveLength(1));
    const put = puts()[0];
    expect(put.url.pathname).toBe("/api/reports/5/newsletter-use");
    expect(JSON.parse(String(put.init.body))).toEqual({ returned: true });
    expect(new Headers(put.init.headers).get("X-MIR-Request")).toBe("1");
    expect(new Headers(put.init.headers).get("Content-Type")).toContain("application/json");

    // the list is read again; the row moved from 「未放入」 to the planned list of 產品經理
    await waitFor(() => expect(gets().length).toBeGreaterThanOrEqual(2));
    await waitFor(() => expect(within(screen.getByTestId("excluded-list")).queryByText("Used report")).toBeNull());
    expect(within(screen.getByTestId("excluded-list")).getByText("Duplicate report")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: /PM/ }));
    expect(within(screen.getByTestId("planned-list")).getByRole("link", { name: "Used report" })).toHaveAttribute("href", "/reports/5");
  });

  it("NU-11 a toast says 已加回 1 篇; the row goes away, so there is no tick on it", async () => {
    setup([newsletterFixture([USED]), afterAddBack([])]);
    renderApp("/newsletter");
    await userEvent.click(within(await rowOf("Used report")).getByRole("button", { name: "加回" }));
    const toast = await screen.findByTestId("toast");
    expect(toast).toHaveTextContent("已加回 1 篇");
    expect(screen.getByRole("region", { name: "通知" })).toContainElement(toast);
    await waitFor(() => expect(screen.queryByTestId("excluded-list")).toBeNull()); // nothing left out: the list is not drawn
  });

  it("NU-11 while the request is on its way the button is disabled", async () => {
    let release: (r: Response) => void = () => {};
    const pending = new Promise<Response>((resolve) => {
      release = resolve;
    });
    setup([newsletterFixture([USED]), afterAddBack([])], () => pending);
    renderApp("/newsletter");
    const button = within(await rowOf("Used report")).getByRole("button", { name: "加回" });
    await userEvent.click(button);
    await waitFor(() => expect(button).toBeDisabled());
    release(json(200, { report_id: 5, newsletter_used: null }));
    await screen.findByTestId("toast");
  });

  it("NU-15 pressing 加回 again while it is still working sends nothing more", async () => {
    let release: (r: Response) => void = () => {};
    const pending = new Promise<Response>((resolve) => {
      release = resolve;
    });
    const { puts } = setup([newsletterFixture([USED]), afterAddBack([])], () => pending);
    renderApp("/newsletter");
    const button = within(await rowOf("Used report")).getByRole("button", { name: "加回" });
    await userEvent.click(button);
    await waitFor(() => expect(button).toBeDisabled());
    await userEvent.click(button);
    await userEvent.click(button);
    expect(puts()).toHaveLength(1);
    release(json(200, { report_id: 5, newsletter_used: null }));
    await screen.findByTestId("toast");
    expect(puts()).toHaveLength(1);
  });

  it.each([
    ["the server answers 500", () => json(500, { detail: "伺服器內部錯誤", code: "server.error" })],
    ["the server answers 404", () => json(404, { detail: "找不到這篇報告", code: "report.not_found" })],
    ["the connection fails", () => Promise.reject(new TypeError("Failed to fetch"))],
  ] as const)("NU-14 %s: the row stays, the error is on the row, console.error is called, no toast", async (_name, answer) => {
    const { puts } = setup([newsletterFixture([USED, DUPLICATE])], answer as FakeHandler);
    renderApp("/newsletter");
    const used = await rowOf("Used report");
    errorSpy.mockClear();
    await userEvent.click(within(used).getByRole("button", { name: "加回" }));

    const alert = await within(await rowOf("Used report")).findByRole("alert");
    expect(alert.textContent?.trim()).toBeTruthy();
    expect(within(await list()).getByText("Used report")).toBeInTheDocument(); // still in the list
    expect(within(await rowOf("Duplicate report")).queryByRole("alert")).toBeNull(); // only on its own row
    expect(errorSpy).toHaveBeenCalled();
    expect(screen.queryByTestId("toast")).toBeNull();
    expect(puts()).toHaveLength(1);
    // the button works again, so the person can try again
    expect(within(await rowOf("Used report")).getByRole("button", { name: "加回" })).toBeEnabled();
  });

  it("NU-14 a request that never answers ends after 30 seconds: the row shows the timeout, no toast, the button works again", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
    const { puts } = setup(
      [newsletterFixture([USED])],
      (_url, init) => new Promise<Response>((_res, reject) => init.signal?.addEventListener("abort", () => reject(init.signal?.reason))),
    );
    renderApp("/newsletter");
    await userEvent.click(within(await rowOf("Used report")).getByRole("button", { name: "加回" }));
    await waitFor(() => expect(puts()).toHaveLength(1));
    await vi.advanceTimersByTimeAsync(SAVE_TIMEOUT_MS + 10);
    const alert = await within(await rowOf("Used report")).findByRole("alert");
    expect(alert.textContent?.trim()).toBeTruthy();
    expect(screen.queryByTestId("toast")).toBeNull();
    expect(within(await rowOf("Used report")).getByRole("button", { name: "加回" })).toBeEnabled();
    expect(errorSpy).toHaveBeenCalled();
    vi.useRealTimers();
  });

  it("NU-14 an error shown on one row goes away when the next try works", async () => {
    let attempt = 0;
    setup([newsletterFixture([USED]), afterAddBack([])], () =>
      ++attempt === 1 ? json(500, { detail: "伺服器內部錯誤", code: "server.error" }) : json(200, { report_id: 5, newsletter_used: null }),
    );
    renderApp("/newsletter");
    await userEvent.click(within(await rowOf("Used report")).getByRole("button", { name: "加回" }));
    await within(await rowOf("Used report")).findByRole("alert");
    await userEvent.click(within(await rowOf("Used report")).getByRole("button", { name: "加回" }));
    expect(await screen.findByTestId("toast")).toHaveTextContent("已加回 1 篇");
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });
});

describe("NewsletterPage in English: used reports (NU-18)", () => {
  beforeEach(() => storeLang("en"));

  it("NU-18 the reason is 「Used in the 12/08 newsletter」, the button 「Add back」, the toast 「Added back 1 report」", async () => {
    setup([newsletterFixture([USED]), afterAddBack([])]);
    renderApp("/newsletter");
    const used = await rowOf("Used report");
    expect(used).toHaveTextContent("Used in the 12/08 newsletter");
    expect(used.textContent).not.toMatch(/[⺀-鿿]/); // none of the Chinese text the backend still sends
    await userEvent.click(within(used).getByRole("button", { name: "Add back" }));
    expect(await screen.findByTestId("toast")).toHaveTextContent("Added back 1 report");
  });

  it("NU-18 the date is month/day with two digits, whatever the year or month", async () => {
    setup([newsletterFixture([{ ...USED, params: { date: "2026-01-05" }, reason: "已用於 01/05 電子報" }])]);
    renderApp("/newsletter");
    expect(await rowOf("Used report")).toHaveTextContent("Used in the 01/05 newsletter");
  });

  it("NU-18 two in a row make 「Added back 2 reports」", async () => {
    const second: ExcludedReport = { ...USED, id: 6, title: "Second used report" };
    let n = 0;
    const calls = installFetch(
      allRoutes({
        "GET /api/newsletter": () => json(200, n++ === 0 ? newsletterFixture([USED, second]) : newsletterFixture([second])),
        "PUT /api/reports/5/newsletter-use": () => json(200, { report_id: 5, newsletter_used: null }),
        "PUT /api/reports/6/newsletter-use": () => json(200, { report_id: 6, newsletter_used: null }),
      }),
    );
    renderApp("/newsletter");
    await userEvent.click(within(await rowOf("Used report")).getByRole("button", { name: "Add back" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "PUT")).toHaveLength(1));
    await userEvent.click(within(await rowOf("Second used report")).getByRole("button", { name: "Add back" }));
    await waitFor(() => expect(screen.getByTestId("toast")).toHaveTextContent("Added back 2 reports"));
  });
});
