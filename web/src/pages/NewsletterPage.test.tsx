import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import type {
  ExcludedReport,
  NewsletterDraft,
  NewsletterReaderKey,
  NewsletterState,
  ReaderState,
} from "../lib/types";
import NewsletterPage, { GENERATE_TIMEOUT_MS } from "./NewsletterPage";

const { saveBlob, copyRich } = vi.hoisted(() => ({ saveBlob: vi.fn(), copyRich: vi.fn() }));
vi.mock("../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/api")>()),
  saveBlob,
}));
vi.mock("../lib/clipboard", () => ({ copyRich }));

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  saveBlob.mockReset();
  copyRich.mockReset();
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const KEYS: NewsletterReaderKey[] = ["sales", "rd", "pm", "ceo"];
const NAMES: Record<NewsletterReaderKey, { reader: string; title: string }> = {
  sales: { reader: "業務", title: "業務" },
  rd: { reader: "研發", title: "研發（R&D）" },
  pm: { reader: "PM", title: "產品經理（PM）" },
  ceo: { reader: "主管", title: "高階主管" },
};

function md(key: NewsletterReaderKey, extra = ""): string {
  return (
    `# ${NAMES[key].title}電子報（2026-12-01）\n\n給誰：${NAMES[key].reader}\n\n## 本期重點\n\n- 重點一\n\n` +
    `## 推薦報告\n\n### 報告 ${key}\n\n**為什麼要看：**因為重要\n\n[原文連結](https://example.com/${key})\n${extra}`
  );
}

function draft(key: NewsletterReaderKey, over: Partial<NewsletterDraft> = {}): NewsletterDraft {
  return {
    markdown: md(key),
    edited: false,
    check: "ok",
    check_note: null,
    generated_at: "2026-12-01T01:00:00Z",
    updated_at: "2026-12-01T01:00:00.123Z",
    stale: false,
    ...over,
  };
}

function reader(key: NewsletterReaderKey, d: NewsletterDraft | null = null): ReaderState {
  return {
    key,
    reader: NAMES[key].reader,
    title: NAMES[key].title,
    planned: [{ id: KEYS.indexOf(key) + 1, title: `報告 ${key}`, score: 3 }],
    draft: d,
  };
}

function state(over: Partial<Record<NewsletterReaderKey, NewsletterDraft | null>> = {}, excluded: ExcludedReport[] = []): NewsletterState {
  return {
    issue_date: "2026-12-01",
    adopted_total: 5,
    readers: KEYS.map((k) => reader(k, over[k] ?? null)),
    excluded,
  };
}

function setup(
  initial: NewsletterState,
  extra: Record<string, FakeHandler> = {},
  generate?: (key: NewsletterReaderKey, init: RequestInit) => Response | Promise<Response>,
): FakeCall[] {
  const routes: Record<string, FakeHandler> = {
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/newsletter": () => json(200, initial),
    ...extra,
  };
  for (const k of KEYS) {
    routes[`PUT /api/newsletter/${k}/generate`] = (_u, init) =>
      generate ? generate(k, init) : json(200, { reader: reader(k, draft(k)), warnings: [] });
  }
  return installFetch(routes);
}

const GENERATE_PATH = /^\/api\/newsletter\/(sales|rd|pm|ceo)\/generate$/;
const puts = (calls: FakeCall[]) => calls.filter((c) => c.method === "PUT");
const tab = (name: string | RegExp) => screen.findByRole("tab", { name });

function readBlob(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(String(fr.result));
    fr.onerror = () => reject(fr.error);
    fr.readAsText(blob);
  });
}

describe("NewsletterPage", () => {
  it("the menu item 電子報 is a link and /newsletter shows the four tabs", async () => {
    setup(state());
    renderApp("/newsletter");
    expect(await tab(/業務/)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /研發（R&D）/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /產品經理（PM）/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /高階主管/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "電子報" })).toHaveAttribute("href", "/newsletter");
    expect(screen.getByText(/系統不寄信/)).toBeInTheDocument();
  });

  it("shows the planned reports as links with scores, and 未產生 on an empty tab", async () => {
    setup(state());
    renderApp("/newsletter");
    const link = await screen.findByRole("link", { name: "報告 sales" });
    expect(link).toHaveAttribute("href", "/reports/1");
    expect(screen.getByTestId("planned-list")).toHaveTextContent("3 分");
    expect(screen.getByRole("tab", { name: /業務/ })).toHaveTextContent("未產生");
  });

  it("generate all sends four PUTs in order, one at a time, each with X-MIR-Request, then shows the preview", async () => {
    let inFlight = 0;
    let maxInFlight = 0;
    const order: string[] = [];
    const calls = setup(state(), {}, async (key) => {
      inFlight++;
      maxInFlight = Math.max(maxInFlight, inFlight);
      order.push(key);
      await new Promise((r) => setTimeout(r, 5));
      inFlight--;
      return json(200, { reader: reader(key, draft(key)), warnings: [] });
    });
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "產生四份電子報" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(4));
    expect(order).toEqual(["sales", "rd", "pm", "ceo"]);
    expect(maxInFlight).toBe(1);
    for (const c of puts(calls)) expect(new Headers(c.init.headers).get("X-MIR-Request")).toBe("1");
    expect(await screen.findByRole("heading", { name: "業務電子報（2026-12-01）" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText("完成").length).toBe(4));
  });

  it("a failed generate (501) shows the backend detail in a role=alert and the other three still run", async () => {
    const calls = setup(state(), {}, (key) =>
      key === "rd"
        ? json(501, { detail: "伺服器沒有設定 AI key" })
        : json(200, { reader: reader(key, draft(key)), warnings: [] }),
    );
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "產生四份電子報" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(4));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("伺服器沒有設定 AI key");
    expect(alert).toHaveTextContent("研發");
    await waitFor(() => expect(screen.getAllByText("完成").length).toBe(3));
    expect(errorSpy).toHaveBeenCalled();
  });

  it("regenerating an edited draft first asks inside the page; cancel sends nothing, confirm sends", async () => {
    const calls = setup(state({ sales: draft("sales", { edited: true }) }));
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "重新產生這份" }));
    expect(screen.getByText(/重新產生會蓋掉你的修改/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "取消" }));
    expect(screen.queryByText(/重新產生會蓋掉你的修改/)).toBeNull();
    expect(puts(calls)).toHaveLength(0);

    await userEvent.click(screen.getByRole("button", { name: "重新產生這份" }));
    await userEvent.click(screen.getByRole("button", { name: "確定重新產生" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(puts(calls)[0].url.pathname).toBe("/api/newsletter/sales/generate");
    expect(screen.queryByText(/重新產生會蓋掉你的修改/)).toBeNull();
  });

  it("generate-all asks when any one is edited; unsaved typing also needs the confirmation", async () => {
    const calls = setup(state({ sales: draft("sales"), rd: draft("rd", { edited: true }) }));
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "產生四份電子報" }));
    expect(screen.getByText(/重新產生會蓋掉你的修改/)).toBeInTheDocument();
    expect(puts(calls)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "取消" }));

    // sales is not edited: regenerate goes straight through
    await userEvent.click(screen.getByRole("button", { name: "重新產生這份" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    // typing makes it dirty: now it asks
    fireEvent.change(await screen.findByLabelText("編輯內容"), { target: { value: "x" } });
    await userEvent.click(screen.getByRole("button", { name: "重新產生這份" }));
    expect(screen.getByText(/重新產生會蓋掉你的修改/)).toBeInTheDocument();
    expect(puts(calls)).toHaveLength(1);
  });

  it("keeps unsaved text when switching tabs, and saves {markdown, updated_at}", async () => {
    let body: unknown;
    const saved = md("sales", "\n新增一行");
    const calls = setup(state({ sales: draft("sales"), rd: draft("rd") }), {
      "PUT /api/newsletter/sales": (_u, init) => {
        body = JSON.parse(String(init.body));
        return json(200, {
          reader: reader("sales", draft("sales", { markdown: saved, edited: true, updated_at: "2026-12-01T02:00:00.456Z" })),
        });
      },
    });
    renderApp("/newsletter");
    const box = (await screen.findByLabelText("編輯內容")) as HTMLTextAreaElement;
    const save = screen.getByRole("button", { name: "儲存修改" });
    expect(save).toBeDisabled();
    fireEvent.change(box, { target: { value: saved } });
    expect(save).toBeEnabled();
    expect(screen.getByRole("tab", { name: /業務/ })).toHaveTextContent("已修改");

    await userEvent.click(screen.getByRole("tab", { name: /研發（R&D）/ }));
    expect(screen.getByLabelText("編輯內容")).toHaveValue(md("rd"));
    await userEvent.click(screen.getByRole("tab", { name: /業務/ }));
    expect(screen.getByLabelText("編輯內容")).toHaveValue(saved);

    await userEvent.click(screen.getByRole("button", { name: "儲存修改" }));
    await waitFor(() => expect(body).toEqual({ markdown: saved, updated_at: "2026-12-01T01:00:00.123Z" }));
    const put = puts(calls).find((c) => c.url.pathname === "/api/newsletter/sales")!;
    expect(new Headers(put.init.headers).get("X-MIR-Request")).toBe("1");
    await waitFor(() => expect(screen.getByRole("button", { name: "儲存修改" })).toBeDisabled());
    expect(await screen.findByText("已儲存")).toBeInTheDocument();

    // the next save uses the new updated_at
    fireEvent.change(screen.getByLabelText("編輯內容"), { target: { value: saved + "!" } });
    await userEvent.click(screen.getByRole("button", { name: "儲存修改" }));
    await waitFor(() => expect(body).toEqual({ markdown: saved + "!", updated_at: "2026-12-01T02:00:00.456Z" }));
  });

  it("a 409 on save shows the conflict message and keeps the typed text", async () => {
    setup(state({ sales: draft("sales") }), {
      "PUT /api/newsletter/sales": () => json(409, { detail: "內容已被更新" }),
    });
    renderApp("/newsletter");
    const box = await screen.findByLabelText("編輯內容");
    fireEvent.change(box, { target: { value: "我的修改" } });
    await userEvent.click(screen.getByRole("button", { name: "儲存修改" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("這份已在別處更新，請重新整理後再改");
    expect(screen.getByLabelText("編輯內容")).toHaveValue("我的修改");
    expect(screen.getByRole("button", { name: "儲存修改" })).toBeEnabled();
    expect(screen.getByRole("tab", { name: /業務/ })).toHaveTextContent("已修改");
  });

  it("downloads HTML and Markdown with the right names; the HTML is escaped", async () => {
    const text = md("sales", "\n<script>alert(1)</script>\n");
    setup(state({ sales: draft("sales", { markdown: text }) }));
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "下載 HTML" }));
    expect(saveBlob).toHaveBeenCalledTimes(1);
    const [htmlBlob, htmlName] = saveBlob.mock.calls[0] as [Blob, string];
    expect(htmlName).toBe("newsletter-sales-2026-12-01.html");
    const html = await readBlob(htmlBlob);
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).not.toContain("<script>");

    await userEvent.click(screen.getByRole("button", { name: "下載 Markdown" }));
    const [mdBlob, mdName] = saveBlob.mock.calls[1] as [Blob, string];
    expect(mdName).toBe("newsletter-sales-2026-12-01.md");
    expect(await readBlob(mdBlob)).toBe(text);
  });

  it("copy reports rich, plain, and failure", async () => {
    setup(state({ sales: draft("sales") }));
    renderApp("/newsletter");
    const copy = await screen.findByRole("button", { name: "複製" });
    copyRich.mockResolvedValueOnce("rich");
    await userEvent.click(copy);
    expect(await screen.findByText("已複製（帶格式）")).toBeInTheDocument();
    expect(copyRich).toHaveBeenCalledTimes(1);
    expect(copyRich.mock.calls[0][0]).toContain("<h1>");
    expect(copyRich.mock.calls[0][1]).toBe(md("sales"));

    copyRich.mockResolvedValueOnce("plain");
    await userEvent.click(copy);
    expect(await screen.findByText("已複製（純文字：這個瀏覽器不支援帶格式）")).toBeInTheDocument();

    copyRich.mockRejectedValueOnce(new Error("denied"));
    await userEvent.click(copy);
    expect(await screen.findByRole("alert")).toHaveTextContent("複製失敗，請在預覽中手動選取複製");
    expect(screen.queryByText(/已複製/)).toBeNull();
    expect(errorSpy).toHaveBeenCalled();
  });

  it("shows the stale and needs_review boxes and the excluded list with reasons", async () => {
    setup(
      state(
        {
          sales: draft("sales", { stale: true }),
          rd: draft("rd", { check: "needs_review", check_note: "#2 數字「45%」不在這篇的關鍵數據中" }),
        },
        [
          { id: 7, title: "重複的報告", reason: "近似重複（和 #6 重複）", reader: null },
          { id: 9, title: "太多了", reason: "超過每份 8 篇上限", reader: "研發" },
        ],
      ),
    );
    renderApp("/newsletter");
    expect(await screen.findByText("採用的報告有變動，建議重新產生")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /業務/ })).toHaveTextContent("建議重新產生");
    expect(screen.getByRole("tab", { name: /研發（R&D）/ })).toHaveTextContent("需人工確認");
    await userEvent.click(screen.getByRole("tab", { name: /研發（R&D）/ }));
    expect(screen.getByTestId("check-note")).toHaveTextContent("#2 數字「45%」不在這篇的關鍵數據中");
    const list = screen.getByTestId("excluded-list");
    expect(within(list).getByRole("link", { name: "重複的報告" })).toHaveAttribute("href", "/reports/7");
    expect(list).toHaveTextContent("近似重複（和 #6 重複）");
    expect(list).toHaveTextContent("超過每份 8 篇上限");
    expect(list).toHaveTextContent("研發");
  });

  it("pasted HTML in the editor is only text in the preview", async () => {
    setup(state({ sales: draft("sales", { markdown: "# t\n\n<b>x</b> [x](javascript:alert(1))" }) }));
    renderApp("/newsletter");
    const preview = await screen.findByTestId("newsletter-preview");
    expect(preview).toHaveTextContent("<b>x</b>");
    expect(preview.querySelector("b")).toBeNull();
    expect(preview.querySelector("a")).toBeNull();
  });

  it("a generate that never answers times out: 伺服器太久沒有回應 in an alert, the next reader still runs", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
    const calls = setup(state(), {}, (key, init) => {
      if (key !== "sales") return json(200, { reader: reader(key, draft(key)), warnings: [] });
      return new Promise<Response>((_res, reject) =>
        init.signal?.addEventListener("abort", () => reject(init.signal?.reason)),
      );
    });
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "產生四份電子報" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    await vi.advanceTimersByTimeAsync(GENERATE_TIMEOUT_MS + 10);
    expect(await screen.findByRole("alert")).toHaveTextContent("伺服器太久沒有回應");
    await waitFor(() => expect(puts(calls)).toHaveLength(4));
    expect(errorSpy).toHaveBeenCalled();
  });

  it("warns before leaving the page while there are unsaved changes", async () => {
    setup(state({ sales: draft("sales") }));
    renderApp("/newsletter");
    const box = await screen.findByLabelText("編輯內容");
    const clean = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(clean);
    expect(clean.defaultPrevented).toBe(false);
    fireEvent.change(box, { target: { value: "changed" } });
    const dirty = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(dirty);
    expect(dirty.defaultPrevented).toBe(true);
  });

  it("a load failure shows an error with a retry", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/newsletter": () => json(500, { detail: "壞了" }),
    });
    renderApp("/newsletter");
    expect(await screen.findByRole("alert")).toHaveTextContent("壞了");
    expect(screen.getByRole("button", { name: "重試" })).toBeInTheDocument();
  });
});

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
}

const savedSales = () =>
  json(200, {
    reader: reader("sales", draft("sales", { markdown: "新的", edited: true, updated_at: "2026-12-01T02:00:00.000Z" })),
  });

describe("NewsletterPage protection against lost edits", () => {
  it("generate-all makes every reader still queued read-only with Save disabled", async () => {
    const hold = deferred<Response>();
    const calls = setup(state({ sales: draft("sales"), rd: draft("rd") }), {}, (key) =>
      key === "sales" ? hold.promise : json(200, { reader: reader(key, draft(key)), warnings: [] }),
    );
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "產生四份電子報" }));
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    await userEvent.click(screen.getByRole("tab", { name: /研發（R&D）/ }));
    const box = screen.getByLabelText("編輯內容") as HTMLTextAreaElement;
    expect(box).toHaveAttribute("readonly");
    await userEvent.type(box, "abc");
    expect(box).toHaveValue(md("rd"));
    expect(screen.getByRole("button", { name: "儲存修改" })).toBeDisabled();
    hold.resolve(json(200, { reader: reader("sales", draft("sales")), warnings: [] }));
    await waitFor(() => expect(puts(calls)).toHaveLength(4));
    await waitFor(() => expect(screen.getAllByText("完成").length).toBe(4));
    // the run is over: typing works again
    await waitFor(() => expect(screen.getByLabelText("編輯內容")).not.toHaveAttribute("readonly"));
  });

  it("a reader outside the run stays editable and what was typed there survives the run", async () => {
    const hold = deferred<Response>();
    const calls = setup(state({ sales: draft("sales"), rd: draft("rd") }), {}, (key) =>
      hold.promise.then(() => json(200, { reader: reader(key, draft(key)), warnings: [] })),
    );
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "重新產生這份" })); // sales only
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    await userEvent.click(screen.getByRole("tab", { name: /研發（R&D）/ }));
    const box = screen.getByLabelText("編輯內容");
    expect(box).not.toHaveAttribute("readonly");
    fireEvent.change(box, { target: { value: "研發的修改" } });
    hold.resolve(json(200, {}));
    await waitFor(() => expect(screen.getAllByText("完成").length).toBe(1));
    expect(screen.getByLabelText("編輯內容")).toHaveValue("研發的修改");
    expect(screen.getByRole("tab", { name: /研發（R&D）/ })).toHaveTextContent("已修改");
    expect(screen.getByRole("button", { name: "儲存修改" })).toBeEnabled();
  });

  it("while a save is on its way the same reader cannot be regenerated, and generate-all is off", async () => {
    const hold = deferred<Response>();
    setup(state({ sales: draft("sales") }), { "PUT /api/newsletter/sales": () => hold.promise });
    renderApp("/newsletter");
    fireEvent.change(await screen.findByLabelText("編輯內容"), { target: { value: "新的" } });
    await userEvent.click(screen.getByRole("button", { name: "儲存修改" }));
    expect(screen.getByRole("button", { name: "重新產生這份" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "產生四份電子報" })).toBeDisabled();
    hold.resolve(savedSales());
    await waitFor(() => expect(screen.getByRole("button", { name: "重新產生這份" })).toBeEnabled());
    expect(screen.getByRole("button", { name: "產生四份電子報" })).toBeEnabled();
  });

  it("the confirm button is off while a save is in flight, and the bar goes away once a run starts", async () => {
    const hold = deferred<Response>();
    const calls = setup(state({ sales: draft("sales"), rd: draft("rd", { edited: true }) }), {
      "PUT /api/newsletter/sales": () => hold.promise,
    });
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "產生四份電子報" }));
    expect(screen.getByText(/重新產生會蓋掉你的修改/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("編輯內容"), { target: { value: "新的" } });
    await userEvent.click(screen.getByRole("button", { name: "儲存修改" }));
    expect(screen.getByRole("button", { name: "確定重新產生" })).toBeDisabled();
    hold.resolve(savedSales());
    await waitFor(() => expect(screen.getByRole("button", { name: "確定重新產生" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "確定重新產生" }));
    await waitFor(() => expect(screen.queryByText(/重新產生會蓋掉你的修改/)).toBeNull());
    await waitFor(() => expect(puts(calls).filter((c) => GENERATE_PATH.test(c.url.pathname))).toHaveLength(4));
  });

  it("shows generate warnings on screen under that reader", async () => {
    setup(state(), {}, (key) =>
      json(200, { reader: reader(key, draft(key)), warnings: key === "rd" ? ["第 2 篇數字已改寫"] : [] }),
    );
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "產生四份電子報" }));
    const w = await screen.findByTestId("gen-warning");
    expect(w).toHaveTextContent("第 2 篇數字已改寫");
    expect(w.closest("li")).toHaveTextContent("研發");
  });
});

describe("NewsletterPage tabs and links", () => {
  it("arrow keys move between tabs; only the active tab is focusable and controls the panel", async () => {
    setup(state({ sales: draft("sales"), rd: draft("rd") }));
    renderApp("/newsletter");
    const sales = await tab(/業務/);
    const rd = screen.getByRole("tab", { name: /研發（R&D）/ });
    expect(sales).toHaveAttribute("tabindex", "0");
    expect(rd).toHaveAttribute("tabindex", "-1");
    expect(sales).toHaveAttribute("aria-controls", "panel-sales");
    expect(rd).not.toHaveAttribute("aria-controls");
    sales.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(rd).toHaveAttribute("aria-selected", "true");
    expect(rd).toHaveFocus();
    expect(rd).toHaveAttribute("aria-controls", "panel-rd");
    await userEvent.keyboard("{ArrowLeft}");
    expect(sales).toHaveAttribute("aria-selected", "true");
    expect(sales).toHaveFocus();
    await userEvent.keyboard("{ArrowLeft}"); // wraps to the last
    expect(screen.getByRole("tab", { name: /高階主管/ })).toHaveAttribute("aria-selected", "true");
  });

  it("report links inside the page open in a new tab so unsaved edits stay", async () => {
    setup(state({}, [{ id: 7, title: "重複的報告", reason: "近似重複（和 #6 重複）", reader: null }]));
    renderApp("/newsletter");
    for (const name of ["報告 sales", "重複的報告"]) {
      const link = await screen.findByRole("link", { name });
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
    }
  });
});

describe("NewsletterPage standalone", () => {
  it("renders inside a router", async () => {
    installFetch({ "GET /api/newsletter": () => json(200, state()) });
    render(
      <MemoryRouter>
        <NewsletterPage />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("tab", { name: /業務/ })).toBeInTheDocument();
  });
});

// ---------- motion.feature ----------
describe("NewsletterPage motion", () => {
  const toastTexts = () => screen.queryAllByTestId("toast").map((el) => el.textContent);

  it("M-08 generating all four: one merged toast 已產生 4 份電子報", async () => {
    setup(state());
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "產生四份電子報" }));
    await waitFor(() => expect(screen.getAllByText("完成").length).toBe(4));
    expect(toastTexts()).toEqual(["已產生 4 份電子報"]);
  });

  it("M-08 one generate names the reader; save, copy and download each have a toast and the panel's check", async () => {
    setup(state({ sales: draft("sales") }), {
      "PUT /api/newsletter/sales": () =>
        json(200, { reader: reader("sales", draft("sales", { edited: true, updated_at: "2026-12-01T02:00:00.456Z" })) }),
    });
    renderApp("/newsletter");
    fireEvent.change(await screen.findByLabelText("編輯內容"), { target: { value: md("sales", "\n加一行") } });
    await userEvent.click(screen.getByRole("button", { name: "儲存修改" }));
    await waitFor(() => expect(toastTexts()).toEqual(["電子報已儲存"]));
    expect(screen.getByTestId("saved-tick")).toBeInTheDocument();
    copyRich.mockResolvedValueOnce("rich");
    await userEvent.click(screen.getByRole("button", { name: "複製" }));
    await waitFor(() => expect(toastTexts()).toEqual(["電子報已儲存", "複製完成"]));
    await userEvent.click(screen.getByRole("button", { name: "下載 Markdown" }));
    await waitFor(() => expect(toastTexts()).toEqual(["電子報已儲存", "複製完成", "已下載"]));
  });

  it("M-08 a single generate: 電子報已產生：業務", async () => {
    setup(state({ sales: draft("sales") }));
    renderApp("/newsletter");
    await userEvent.click(await screen.findByRole("button", { name: "重新產生這份" }));
    await waitFor(() => expect(toastTexts()).toEqual(["電子報已產生：業務"]));
  });

  it("M-06 a failed save or copy has no toast", async () => {
    setup(state({ sales: draft("sales") }), { "PUT /api/newsletter/sales": () => json(409, { detail: "x" }) });
    renderApp("/newsletter");
    fireEvent.change(await screen.findByLabelText("編輯內容"), { target: { value: "我的修改" } });
    await userEvent.click(screen.getByRole("button", { name: "儲存修改" }));
    await screen.findByRole("alert");
    copyRich.mockRejectedValueOnce(new Error("denied"));
    await userEvent.click(screen.getByRole("button", { name: "複製" }));
    await waitFor(() => expect(screen.getAllByRole("alert")).toHaveLength(2));
    expect(toastTexts()).toEqual([]);
  });
});
