import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { OPTIONS, detail, listItem, page } from "../test/samples";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

function setup(handler: FakeHandler) {
  return installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/reports": () => json(200, page([listItem(1, { title: "第一篇" })])),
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
      expect(cell(i).querySelector("span")).toHaveClass("text-slate-500");
      expect(cell(i).querySelector(".text-red-700")).toBeNull();
    }
    for (const i of [3, 4]) {
      expect(cell(i).textContent).toBe("原文找不到這個數字");
      expect(cell(i).querySelector("span")).toHaveClass("text-red-700");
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

  it("back link returns to the filtered list", async () => {
    setup(() => json(200, detail(1)));
    renderApp("/reports?category=Competitors");
    await userEvent.click(await screen.findByRole("link", { name: "第一篇" }));
    await screen.findByTestId("number-evidence");
    await userEvent.click(screen.getByRole("link", { name: "← 回到報告清單" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/reports?category=Competitors"));
  });
});
