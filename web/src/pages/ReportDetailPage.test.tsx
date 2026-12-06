import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curation, curationItem, curationPage, detail } from "../test/samples";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

/** The 挑選與歸類 panel's own GET (every report page loads it). */
const CURATION_ROUTES: Record<string, FakeHandler> = {
  "GET /api/reports/1/curation": () => json(200, { curation: curation(1), history: [] }),
  "GET /api/reports/2/curation": () => json(200, { curation: curation(2), history: [] }),
};

function setup(handler: FakeHandler) {
  return installFetch({
    ...CURATION_ROUTES,
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": () => json(200, curationPage([curationItem(1, { title: "第一篇" })])),
    "GET /api/reports/1": handler,
    "GET /api/reports/2": handler,
  });
}

describe("ReportDetailPage", () => {
  it("shows summary, link in a new tab, readers, and the number table with highlights", async () => {
    setup(() => json(200, detail(1, { title: "市場報告" })));
    renderApp("/reports/1");
    expect(await screen.findByRole("heading", { name: "市場報告" })).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "https://example.com/1" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText("全球市場規模達 12.5 億美元，預估年成長 8.2%。")).toBeInTheDocument();
    expect(screen.getByText("（主要讀者）")).toBeInTheDocument();
    const table = screen.getByTestId("number-evidence");
    expect(within(table).getByRole("heading")).toHaveTextContent("數字對照（2）");
    const rows = within(table).getAllByTestId("evidence-row");
    expect(rows).toHaveLength(2);
    expect(rows[0].querySelector("mark")?.textContent).toBe("12.5");
    expect(rows[1]).toHaveTextContent("原文找不到這個數字");
    expect(screen.queryByTestId("warnings")).toBeNull();
  });

  it("number table: an omitted sentence is grey text, a missing number stays red, others are unchanged", async () => {
    const shown = detail(1).number_evidence[0];
    const gone = { ...shown, source_sentence: null, ai_quote: null };
    const omitted = { omitted: true, omitted_reason: "對照省略：請看原文連結" };
    setup(() =>
      json(200, detail(1, {
        number_evidence: [
          shown,
          { ...gone, number: "99", ...omitted },
          { ...gone, number: "98", omitted: true, omitted_reason: null },
          { ...gone, number: "7", found: false },
          { ...gone, number: "5", found: false, ...omitted },
          { ...shown, ai_quote: null, ...omitted },
        ],
      })),
    );
    renderApp("/reports/1");
    const table = await screen.findByTestId("number-evidence");
    const rows = within(table).getAllByTestId("evidence-row");
    const cell = (i: number) => rows[i].querySelectorAll("td")[3];
    for (const i of [0, 5]) {
      // the sentence is there (in row 5 only the AI's quote was left out): shown as before
      expect(cell(i)).toHaveTextContent("全球市場規模達 12.5 億美元。");
      expect(cell(i).querySelector("mark")?.textContent).toBe("12.5");
      expect(cell(i)).not.toHaveTextContent("對照省略");
    }
    for (const i of [1, 2]) {
      expect(cell(i).textContent).toBe("對照省略：請看原文連結");
      expect(cell(i).querySelector("span")).toHaveClass("text-fg-sub");
      expect(cell(i).querySelector(".text-danger")).toBeNull();
    }
    for (const i of [3, 4]) {
      expect(cell(i).textContent).toBe("原文找不到這個數字");
      expect(cell(i).querySelector("span")).toHaveClass("text-danger");
    }
  });

  it("number table: the reason from the API is the grey text", async () => {
    const row = { ...detail(1).number_evidence[0], source_sentence: null, omitted: true, omitted_reason: "其他原因" };
    setup(() => json(200, detail(1, { number_evidence: [row] })));
    renderApp("/reports/1");
    const table = await screen.findByTestId("number-evidence");
    expect(within(table).getByTestId("evidence-row")).toHaveTextContent("其他原因");
  });

  it("warning area for snippet only, needs review, duplicate, insufficient, excluded and API warnings", async () => {
    setup(() =>
      json(
        200,
        detail(1, {
          snippet_only: true,
          needs_review: true,
          summary_check_note: "數字 3 在原文找不到",
          duplicate_of: 7,
          duplicate_reason: "與 #7 內容相同",
          content_insufficient: true,
          status: "excluded",
          status_reason: "社群網站排除",
          warnings: ["readers 格式錯誤，無法讀取"],
        }),
      ),
    );
    renderApp("/reports/1");
    const warnings = await screen.findByTestId("warnings");
    for (const text of [
      "僅依搜尋摘要",
      "需人工確認",
      "數字 3 在原文找不到",
      "近似重複",
      "與 #7 內容相同",
      "內容不足",
      "已排除",
      "社群網站排除",
      "readers 格式錯誤，無法讀取",
    ]) {
      expect(warnings).toHaveTextContent(text);
    }
    expect(within(warnings).getByRole("link", { name: "原報告 #7" })).toHaveAttribute("href", "/reports/7");
  });

  it("an unsafe source address is shown as text, not a link", async () => {
    setup(() => json(200, detail(1, { url: "javascript:alert(1)" })));
    renderApp("/reports/1");
    expect(await screen.findByText("javascript:alert(1)")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "javascript:alert(1)" })).toBeNull();
  });

  it("404: not found message with a way back", async () => {
    setup(() => json(404, { detail: "找不到這篇報告" }));
    renderApp("/reports/2");
    expect(await screen.findByTestId("empty")).toHaveTextContent("找不到這篇報告（#2）");
    expect(screen.getByRole("link", { name: "回到挑選與歸類" })).toHaveAttribute("href", "/curate");
  });

  it("a bad id is not sent to the API", async () => {
    const calls = setup(() => json(200, detail(1)));
    renderApp("/reports/abc");
    expect(await screen.findByTestId("empty")).toHaveTextContent("找不到這篇報告（#abc）");
    expect(calls.some((c) => c.url.pathname.startsWith("/api/reports/"))).toBe(false);
  });

  it("server error: message and retry", async () => {
    let fail = true;
    setup(() => (fail ? json(500, { detail: "伺服器內部錯誤，已記錄。請稍後再試" }) : json(200, detail(1))));
    renderApp("/reports/1");
    expect(await screen.findByRole("alert")).toHaveTextContent("伺服器內部錯誤，已記錄。請稍後再試");
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "重試" }));
    expect(await screen.findByTestId("number-evidence")).toBeInTheDocument();
  });

  it("back link returns to the filtered curate list", async () => {
    setup(() => json(200, detail(1)));
    renderApp("/curate?category=Competitors");
    await userEvent.click(await screen.findByRole("link", { name: "第一篇" }));
    await screen.findByTestId("number-evidence");
    await userEvent.click(screen.getByRole("link", { name: "← 回到挑選與歸類" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/curate?category=Competitors"));
  });
});

const EN = {
  summary: "Example Research puts the market at USD 1.25 billion, growing 8.2% a year.",
  key_points: ["Market size USD 1.25 billion.", "Growth 8.2% a year.", "PM gets a planning input."],
  readers: [
    { reader: "PM", reason: "Product planning input from the 8.2% growth." },
    { reader: "主管", reason: "Market growth for budget decisions." },
  ],
  check: "ok",
  check_note: null,
  generated_at: "2026-11-30T12:00:00Z",
  prompt_version: "summarize_en_v1",
};

describe("ReportDetailPage English version", () => {
  it("writes the English version on request and shows it; the language stays in the URL", async () => {
    const calls = installFetch({
      ...CURATION_ROUTES,
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1, { primary_reader: "PM" })),
      "PUT /api/reports/1/english": () => json(200, { english: EN, generated: true, cost_usd: 0.03, warnings: [] }),
    });
    renderApp("/reports/1");
    await screen.findByText("全球市場規模達 12.5 億美元，預估年成長 8.2%。");
    await userEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/reports/1?lang=en");
    expect(screen.queryByText("全球市場規模達 12.5 億美元，預估年成長 8.2%。")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "產生英文版" }));
    expect(await screen.findByText(EN.summary)).toBeInTheDocument();
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.init.body).toBe("{}");
    expect(new Headers(put?.init.headers).get("X-MIR-Request")).toBe("1");
    const english = screen.getByTestId("english");
    expect(within(english).getByText("PM")).toBeInTheDocument();
    expect(within(english).getByText("(primary)")).toBeInTheDocument();
    expect(within(english).getByText("Executive")).toBeInTheDocument();
    // the number table (Chinese summary) is still there
    expect(screen.getByTestId("number-evidence")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "中文" }));
    expect(screen.getByText("全球市場規模達 12.5 億美元，預估年成長 8.2%。")).toBeInTheDocument();
    expect(screen.getByTestId("where")).toHaveTextContent(/^\/reports\/1$/);
  });

  it("opens in English from the URL and shows a saved version that needs review in red", async () => {
    setup(() => json(200, detail(1, { english: { ...EN, check: "needs_review", check_note: "數字「9.9」不在原文中" } })));
    renderApp("/reports/1?lang=en");
    expect(await screen.findByText(EN.summary)).toBeInTheDocument();
    expect(screen.getByText("數字「9.9」不在原文中")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "產生英文版" })).toBeNull();
  });

  it("shows the reason when the English version cannot be written", async () => {
    installFetch({
      ...CURATION_ROUTES,
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1)),
      "PUT /api/reports/1/english": () => json(429, { detail: "過去 24 小時英文版已花 US$1.02，達到上限 US$1" }),
    });
    renderApp("/reports/1?lang=en");
    await userEvent.click(await screen.findByRole("button", { name: "產生英文版" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("英文版產生失敗：過去 24 小時英文版已花 US$1.02，達到上限 US$1");
    expect(console.error).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "產生英文版" })).toBeEnabled();
  });

  it("no Chinese summary: no button", async () => {
    setup(() => json(200, detail(1, { summary: null, english_available: false })));
    renderApp("/reports/1?lang=en");
    expect(await screen.findByText("這篇還沒有中文摘要，無法產生英文版。")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "產生英文版" })).toBeNull();
  });
});

describe("ReportDetailPage language switch and back link", () => {
  it("switching language keeps the way back to the filtered curate list", async () => {
    setup(() => json(200, detail(1)));
    renderApp("/curate?category=Competitors");
    await userEvent.click(await screen.findByRole("link", { name: "第一篇" }));
    await screen.findByTestId("number-evidence");
    await userEvent.click(screen.getByRole("button", { name: "English" }));
    await userEvent.click(screen.getByRole("button", { name: "中文" }));
    await userEvent.click(screen.getByRole("link", { name: "← 回到挑選與歸類" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/curate?category=Competitors"));
  });
});

describe("ReportDetailPage English request in progress", () => {
  it("keeps 產生中 when switching to 中文 and back, and ignores an answer for a report no longer shown", async () => {
    let finish: (r: Response) => void = () => {};
    installFetch({
      ...CURATION_ROUTES,
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1, { title: "第一篇報告", duplicate_of: 2 })),
      "GET /api/reports/2": () => json(200, detail(2, { title: "第二篇報告" })),
      "PUT /api/reports/1/english": () => new Promise<Response>((resolve) => (finish = resolve)),
    });
    renderApp("/reports/1?lang=en");
    await userEvent.click(await screen.findByRole("button", { name: "產生英文版" }));
    await userEvent.click(screen.getByRole("button", { name: "中文" }));
    await userEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByRole("button", { name: "產生中…" })).toBeDisabled();
    // go to another report, then the first report's answer arrives
    await userEvent.click(screen.getByRole("link", { name: "原報告 #2" }));
    expect(await screen.findByRole("heading", { name: "第二篇報告" })).toBeInTheDocument();
    finish(json(200, { english: EN, generated: true, cost_usd: 0.03, warnings: [] }));
    await userEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.queryByText(EN.summary)).toBeNull();
    expect(screen.getByRole("button", { name: "產生英文版" })).toBeEnabled();
  });
});

describe("ReportDetailPage English version motion", () => {
  it("M-11 a written English version shows the toast 英文版已產生; a refused one shows none", async () => {
    installFetch({
      ...CURATION_ROUTES,
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1)),
      "PUT /api/reports/1/english": () => json(200, { english: EN, generated: true, cost_usd: 0.03, warnings: [] }),
    });
    renderApp("/reports/1?lang=en");
    await userEvent.click(await screen.findByRole("button", { name: "產生英文版" }));
    expect(await screen.findByText(EN.summary)).toBeInTheDocument();
    expect(screen.getAllByTestId("toast").map((el) => el.textContent)).toEqual(["英文版已產生"]);
  });

  it("M-06 a refused English version (429) has no toast", async () => {
    installFetch({
      ...CURATION_ROUTES,
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/1": () => json(200, detail(1)),
      "PUT /api/reports/1/english": () => json(429, { detail: "過去 24 小時英文版已花 US$1.02，達到上限 US$1" }),
    });
    renderApp("/reports/1?lang=en");
    await userEvent.click(await screen.findByRole("button", { name: "產生英文版" }));
    await screen.findByRole("alert");
    expect(screen.queryAllByTestId("toast")).toHaveLength(0);
  });
});
