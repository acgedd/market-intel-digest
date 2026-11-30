import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curation, curationItem, curationPage } from "../test/samples";
import CuratePage from "./CuratePage";

const { saveBlob } = vi.hoisted(() => ({ saveBlob: vi.fn() }));
vi.mock("../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/api")>()),
  saveBlob,
}));

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  saveBlob.mockReset();
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

function setup(list: FakeHandler, filters: FakeHandler = () => json(200, OPTIONS)): FakeCall[] {
  return installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": filters,
    "GET /api/curation/reports": list,
  });
}

const listCalls = (calls: FakeCall[]) => calls.filter((c) => c.url.pathname === "/api/curation/reports");

describe("CuratePage (list)", () => {
  it("default view asks for 高 and 中, shows rows, the total and the 子資料夾 filter", async () => {
    const calls = setup(() =>
      json(200, curationPage([curationItem(1, { title: "第一篇" }), curationItem(2, { title: "第二篇" })], 2, 1)),
    );
    renderApp("/curate");
    expect(await screen.findByRole("heading", { name: "挑選與歸類" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "第一篇" })).toHaveAttribute("href", "/reports/1");
    expect(screen.getAllByTestId("curate-row")).toHaveLength(2);
    expect(screen.getByTestId("curate-total")).toHaveTextContent("共 2 篇，第 1 / 1 頁");
    const q = listCalls(calls)[0].url.searchParams;
    expect(q.getAll("relevance")).toEqual(["高", "中"]);
    expect(q.has("decision")).toBe(false);
    expect(q.has("library")).toBe(false);
    expect(q.has("include_hidden")).toBe(false);
    expect(screen.getByLabelText("子資料夾")).toBeInTheDocument();
    expect(screen.queryByLabelText("類別")).toBeNull();
    expect(screen.getByLabelText("決定")).toHaveValue("");
    expect(screen.getByLabelText("文件庫")).toHaveValue("");
    expect(screen.getByLabelText("相關度：高")).toBeChecked();
    // the filter options come from the shared filters API
    expect(await screen.findByRole("option", { name: "MT-08 工業交換器市場" })).toBeInTheDocument();
  });

  it("the sidebar has the menu item and it is open", async () => {
    setup(() => json(200, curationPage([curationItem(1)])));
    renderApp("/curate");
    await screen.findAllByTestId("curate-row");
    expect(screen.getByRole("link", { name: "挑選與歸類" })).toHaveAttribute("href", "/curate");
  });

  it("filters come from the URL and go to the API; changing one updates both and goes back to page 1", async () => {
    const calls = setup(() => json(200, curationPage([curationItem(1)], 45, 0, 2)));
    renderApp("/curate?decision=undecided&library=Internal+Insight&category=Technology&page=2");
    await screen.findAllByTestId("curate-row");
    const q = listCalls(calls)[0].url.searchParams;
    expect(q.get("decision")).toBe("undecided");
    expect(q.get("library")).toBe("Internal Insight");
    expect(q.get("category")).toBe("Technology");
    expect(q.get("page")).toBe("2");
    expect(screen.getByLabelText("決定")).toHaveValue("undecided");
    expect(screen.getByLabelText("文件庫")).toHaveValue("Internal Insight");
    expect(screen.getByLabelText("子資料夾")).toHaveValue("Technology");

    await userEvent.selectOptions(screen.getByLabelText("決定"), "adopted");
    await waitFor(() => {
      const last = listCalls(calls).at(-1)!.url.searchParams;
      expect(last.get("decision")).toBe("adopted");
      expect(last.get("page")).toBe("1");
    });
    expect(screen.getByTestId("where")).toHaveTextContent("decision=adopted");
    expect(screen.getByTestId("where")).not.toHaveTextContent("page=");
    await userEvent.selectOptions(screen.getByLabelText("決定"), "");
    await waitFor(() => expect(screen.getByTestId("where")).not.toHaveTextContent("decision="));
  });

  it("odd decision or library values in the URL are ignored", async () => {
    const calls = setup(() => json(200, curationPage([curationItem(1)])));
    renderApp("/curate?decision=maybe&library=Other");
    await screen.findAllByTestId("curate-row");
    const q = listCalls(calls)[0].url.searchParams;
    expect(q.has("decision")).toBe(false);
    expect(q.has("library")).toBe(false);
  });

  it("paging: 20 per page, next and previous go through the URL", async () => {
    const calls = setup((url) =>
      json(200, curationPage([curationItem(1)], 45, 0, Number(url.searchParams.get("page") ?? "1"))),
    );
    renderApp("/curate");
    await screen.findAllByTestId("curate-row");
    expect(screen.getByTestId("curate-total")).toHaveTextContent("共 45 篇，第 1 / 3 頁");
    expect(screen.getByRole("button", { name: "上一頁" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 2 / 3 頁"));
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("2");
    expect(screen.getByTestId("where")).toHaveTextContent("page=2");
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 3 / 3 頁"));
    expect(screen.getByRole("button", { name: "下一頁" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "上一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 2 / 3 頁"));
  });

  it("empty: message, clear button, hint about hidden reports", async () => {
    setup(() => json(200, curationPage([], 0, 0)));
    renderApp("/curate?decision=adopted");
    const empty = await screen.findByTestId("empty");
    expect(empty).toHaveTextContent("沒有符合條件的報告");
    expect(empty).toHaveTextContent("也可以打開「也顯示排除、近似重複、內容不足」");
    await userEvent.click(within(empty).getByRole("button", { name: "清除篩選" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/^\/curate$/));
  });

  it("error: backend message on screen, console.error, and a retry button that loads again", async () => {
    let fail = true;
    setup(() => (fail ? json(500, { detail: "資料庫讀取失敗" }) : json(200, curationPage([curationItem(1)]))));
    renderApp("/curate");
    expect(await screen.findByRole("alert")).toHaveTextContent("資料庫讀取失敗");
    expect(errorSpy).toHaveBeenCalled();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "重試" }));
    expect(await screen.findAllByTestId("curate-row")).toHaveLength(1);
  });

  it("a failed filter-options call shows a warning but the list still works", async () => {
    setup(
      () => json(200, curationPage([curationItem(1)])),
      () => json(500, { detail: "選項壞了" }),
    );
    renderApp("/curate");
    expect(await screen.findAllByTestId("curate-row")).toHaveLength(1);
    expect(await screen.findByRole("status")).toHaveTextContent("篩選選項載入失敗：選項壞了");
    expect(errorSpy).toHaveBeenCalled();
  });

  it("401 from the list: back to /login remembering the filtered page", async () => {
    setup(() => json(401, { detail: "請先登入" }));
    renderApp("/curate?decision=adopted");
    await waitFor(() =>
      expect(screen.getByTestId("where")).toHaveTextContent("/login?next=%2Fcurate%3Fdecision%3Dadopted"),
    );
  });
});

describe("CuratePage (rows)", () => {
  it("title link, a small line with domain, date and topics, and the status labels", async () => {
    setup(() =>
      json(
        200,
        curationPage([
          curationItem(1, {
            title: "交換器報告",
            source_domain: "research.example.org",
            published_at: "2026-10-05",
            topic_ids: ["MT-08", "CP-02"],
            snippet_only: true,
            newsletter_eligible: false,
          }),
        ]),
      ),
    );
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    expect(within(row).getByRole("link", { name: "交換器報告" })).toHaveAttribute("href", "/reports/1");
    expect(row).toHaveTextContent("research.example.org · 2026-10-05 · MT-08, CP-02");
    expect(within(row).getByText("僅依搜尋摘要")).toBeInTheDocument();
    expect(within(row).queryByText("僅限內部使用")).toBeNull();
  });

  it("a report without a title shows its number; missing date and domain are not shown as dashes between dots", async () => {
    setup(() =>
      json(
        200,
        curationPage([curationItem(5, { title: null, source_domain: null, published_at: null, topic_ids: [] })]),
      ),
    );
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    expect(within(row).getByRole("link", { name: "（沒有標題）#5" })).toBeInTheDocument();
    expect(row).not.toHaveTextContent("· —");
  });

  it("internal-only reports get 僅限內部使用; excluded ones get 已排除", async () => {
    setup(() =>
      json(
        200,
        curationPage([
          curationItem(1, {
            title: "內部報告",
            curation: curation(1, {
              internal_only: true,
              library: { value: "Internal Insight", auto: "Internal Insight", user: null },
            }),
          }),
          curationItem(2, { title: "被排除", status: "excluded" }),
        ]),
      ),
    );
    renderApp("/curate?hidden=1");
    const rows = await screen.findAllByTestId("curate-row");
    expect(within(rows[0]).getByText("僅限內部使用")).toBeInTheDocument();
    expect(within(rows[0]).queryByText("已排除")).toBeNull();
    expect(within(rows[1]).getByText("已排除")).toBeInTheDocument();
    expect(within(rows[1]).queryByText("僅限內部使用")).toBeNull();
  });

  it("readers in a fixed order with the primary reader in bold", async () => {
    setup(() =>
      json(
        200,
        curationPage([
          curationItem(1, {
            primary_reader: "主管",
            readers: [
              { reader: "主管", score: 3, reason: "r" },
              { reader: "PM", score: 2, reason: "r" },
              { reader: "研發", score: 2, reason: "r" },
              { reader: "業務", score: 1, reason: "r" },
            ],
          }),
        ]),
      ),
    );
    renderApp("/curate");
    const cell = await screen.findByTestId("reader-scores");
    expect(cell).toHaveTextContent("業務 1 · 研發 2 · PM 2 · 主管 3");
    expect(within(cell).getByText("主管 3")).toHaveClass("font-bold");
    for (const text of ["業務 1", "研發 2", "PM 2"]) expect(within(cell).getByText(text)).not.toHaveClass("font-bold");
  });

  it("missing readers show a dash, no readers at all shows one dash, an unknown reader name is kept", async () => {
    setup(() =>
      json(
        200,
        curationPage([
          curationItem(1, { primary_reader: null, readers: [{ reader: "PM", score: 3, reason: null }] }),
          curationItem(2, { primary_reader: null, readers: [] }),
          curationItem(3, {
            primary_reader: null,
            readers: [
              { reader: "業務", score: null, reason: null },
              { reader: "法務", score: 2, reason: null },
            ],
          }),
        ]),
      ),
    );
    renderApp("/curate");
    const cells = await screen.findAllByTestId("reader-scores");
    expect(cells[0]).toHaveTextContent("業務 — · 研發 — · PM 3 · 主管 —");
    expect(cells[1]).toHaveTextContent(/^—$/);
    expect(cells[2]).toHaveTextContent("業務 — · 研發 — · PM — · 主管 — · 法務 2");
    for (const cell of cells) expect(cell.querySelector(".font-bold")).toBeNull();
  });

  it("warnings of a row are shown in orange (for example broken reader data)", async () => {
    setup(() =>
      json(200, curationPage([curationItem(1, { readers: [], warnings: ["readers 格式錯誤，無法讀取"] })])),
    );
    renderApp("/curate");
    const warning = await screen.findByText("readers 格式錯誤，無法讀取");
    expect(warning).toHaveClass("text-orange-700");
  });

  it("decision, library and category are shown read-only; a manual value is marked 人工 with the automatic one in the tooltip", async () => {
    setup(() =>
      json(
        200,
        curationPage([
          curationItem(1),
          curationItem(2, {
            curation: curation(2, {
              decision: "adopted",
              library: { value: "Internal Insight", auto: "Public source", user: "Internal Insight" },
              category: { value: "Technology", auto: "Competitors", user: "Technology" },
            }),
          }),
          curationItem(3, { curation: curation(3, { decision: "rejected" }) }),
        ]),
      ),
    );
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    const cell = (i: number, name: string) => within(rows[i]).getByTestId(`cell-${name}`);

    expect(cell(0, "decision")).toHaveTextContent("未決定");
    expect(cell(0, "library")).toHaveTextContent(/^Public source$/);
    expect(cell(0, "category")).toHaveTextContent(/^Competitors$/);
    expect(within(rows[0]).queryByText("人工")).toBeNull();

    expect(cell(1, "decision")).toHaveTextContent("已採用");
    expect(cell(1, "library")).toHaveTextContent("Internal Insight");
    expect(within(cell(1, "library")).getByText("人工")).toHaveAttribute("title", "自動值：Public source");
    expect(cell(1, "category")).toHaveTextContent("Technology");
    expect(within(cell(1, "category")).getByText("人工")).toHaveAttribute("title", "自動值：Competitors");

    expect(cell(2, "decision")).toHaveTextContent("不採用");
    // read-only for now: no buttons or dropdowns inside the cells
    expect(within(rows[0]).queryByRole("button")).toBeNull();
    expect(within(rows[0]).queryByRole("combobox")).toBeNull();
  });

  it("a missing library or category value shows a dash", async () => {
    setup(() =>
      json(
        200,
        curationPage([
          curationItem(1, {
            curation: curation(1, {
              library: { value: null, auto: null, user: null },
              category: { value: null, auto: null, user: null },
            }),
          }),
        ]),
      ),
    );
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    expect(within(row).getByTestId("cell-library")).toHaveTextContent(/^—$/);
    expect(within(row).getByTestId("cell-category")).toHaveTextContent(/^—$/);
  });

  it("the title link carries the exact list URL so the detail page can go back to it", async () => {
    setup(() => json(200, curationPage([curationItem(7, { title: "第七篇" })])));
    function Probe() {
      const loc = useLocation();
      return <div data-testid="state">{JSON.stringify(loc.state)}</div>;
    }
    render(
      <MemoryRouter initialEntries={["/curate?decision=undecided&page=2"]}>
        <Routes>
          <Route path="/curate" element={<CuratePage />} />
          <Route path="/reports/:id" element={<Probe />} />
        </Routes>
      </MemoryRouter>,
    );
    await userEvent.click(await screen.findByRole("link", { name: "第七篇" }));
    expect(JSON.parse((await screen.findByTestId("state")).textContent ?? "")).toEqual({
      from: "/curate?decision=undecided&page=2",
    });
  });
});

describe("CuratePage (export)", () => {
  const zip = () =>
    new Response("PK-fake-zip", {
      status: 200,
      headers: {
        "content-type": "application/zip",
        "Content-Disposition": 'attachment; filename="mir-export-20261130-101500Z.zip"',
        "X-MIR-Export-Count": "4",
      },
    });

  it("the button shows adopted_total (not the number on this page or in the filter) and the note", async () => {
    setup(() => json(200, curationPage([curationItem(1)], 1, 4)));
    renderApp("/curate?decision=rejected");
    expect(await screen.findByRole("button", { name: "匯出已採用的 4 篇（zip）" })).toBeEnabled();
    expect(screen.getByText("匯出全部已採用的報告，不受篩選影響")).toBeInTheDocument();
  });

  it("no adopted reports: disabled with the reason", async () => {
    setup(() => json(200, curationPage([curationItem(1)], 1, 0)));
    renderApp("/curate");
    expect(await screen.findByRole("button", { name: /匯出已採用的 0 篇/ })).toBeDisabled();
    expect(screen.getByText("還沒有採用任何報告")).toBeInTheDocument();
  });

  it("the button stays (disabled) while the list is loading and keeps the last number after a failed reload", async () => {
    let fail = false;
    setup(() => (fail ? json(500, { detail: "壞了" }) : json(200, curationPage([curationItem(1)], 1, 4))));
    renderApp("/curate");
    await screen.findByRole("heading", { name: "挑選與歸類" });
    expect(screen.getByRole("button", { name: /^匯出已採用的/ })).toBeDisabled();
    await screen.findByRole("button", { name: "匯出已採用的 4 篇（zip）" });
    fail = true;
    await userEvent.click(screen.getByLabelText("相關度：低"));
    expect(await screen.findByRole("alert")).toHaveTextContent("壞了");
    expect(screen.getByRole("button", { name: "匯出已採用的 4 篇（zip）" })).toBeEnabled();
  });

  it("click: downloads /api/curation/export, saves it, says 已下載 N 篇", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/curation/reports": () => json(200, curationPage([curationItem(1)], 1, 4)),
      "GET /api/curation/export": zip,
    });
    renderApp("/curate");
    await userEvent.click(await screen.findByRole("button", { name: "匯出已採用的 4 篇（zip）" }));
    expect(await screen.findByTestId("export-done")).toHaveTextContent("已下載 4 篇");
    expect(saveBlob).toHaveBeenCalledTimes(1);
    expect(saveBlob.mock.calls[0][1]).toBe("mir-export-20261130-101500Z.zip");
  });

  it("export failing shows red text on the page and the list stays", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/curation/reports": () => json(200, curationPage([curationItem(1)], 1, 4)),
      "GET /api/curation/export": () => json(413, { detail: "已採用的報告超過 1,000 篇，無法一次匯出" }),
    });
    renderApp("/curate");
    await userEvent.click(await screen.findByRole("button", { name: "匯出已採用的 4 篇（zip）" }));
    expect(await screen.findByTestId("export-error")).toHaveTextContent("已採用的報告超過 1,000 篇");
    expect(screen.getAllByTestId("curate-row")).toHaveLength(1);
    expect(saveBlob).not.toHaveBeenCalled();
  });
});
