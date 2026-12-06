import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { LIST_ROUTE, countCalls, fixedCounts, installCurateFetch, listCalls } from "../test/curateFetch";
import { renderApp } from "../test/renderApp";
import { curationServer } from "../test/fakeCurationServer";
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
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

// The page also asks the list endpoint for the two numbers of the count row (page_size=1). `installCurateFetch`
// answers those separately (see ../test/curateFetch), so the handlers below and `listCalls` see the list requests only.
function setup(list: FakeHandler, filters: FakeHandler = () => json(200, OPTIONS)): FakeCall[] {
  return installCurateFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": filters,
    "GET /api/curation/reports": list,
  });
}

/** The filter bar; the rows have controls with the same names (決定, 文件庫, 子資料夾). */
const filterBar = () => within(screen.getByRole("group", { name: "篩選" }));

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
    expect(filterBar().getByLabelText("子資料夾")).toBeInTheDocument();
    expect(screen.queryByLabelText("類別")).toBeNull();
    expect(filterBar().getByLabelText("決定")).toHaveValue("");
    expect(filterBar().getByLabelText("文件庫")).toHaveValue("");
    expect(screen.getByLabelText("相關度：高")).toBeChecked();
    // the filter options come from the shared filters API
    expect(await screen.findByRole("option", { name: "MT-08 工業交換器市場" })).toBeInTheDocument();
  });

  it("a row shows the summary preview and the relevance tag", async () => {
    setup(() =>
      json(200, curationPage([curationItem(1, { title: "第一篇", summary_preview: "這是摘要開頭", relevance_level: "高" })])),
    );
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    expect(within(row).getByText("這是摘要開頭")).toBeInTheDocument();
    expect(within(row).getByText("高")).toBeInTheDocument();
  });

  it("a row with no summary shows no empty preview and an unfiltered report is tagged 未篩選", async () => {
    setup(() => json(200, curationPage([curationItem(1, { summary_preview: null, relevance_level: null })])));
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    expect(within(row).getByText("未篩選")).toBeInTheDocument();
    expect(within(row).queryByText("摘要開頭")).toBeNull();
  });

  it("the old /reports address goes to /curate and keeps the filters", async () => {
    const calls = setup(() => json(200, curationPage([curationItem(1)])));
    renderApp("/reports?relevance=低");
    await screen.findAllByTestId("curate-row");
    expect(screen.getByTestId("where")).toHaveTextContent("/curate?relevance=");
    expect(screen.getByTestId("where")).not.toHaveTextContent("/reports");
    expect(listCalls(calls)[0].url.searchParams.getAll("relevance")).toEqual(["低"]);
    expect(screen.getByLabelText("相關度：低")).toBeChecked();
    expect(screen.getByLabelText("相關度：高")).not.toBeChecked();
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
    expect(filterBar().getByLabelText("決定")).toHaveValue("undecided");
    expect(filterBar().getByLabelText("文件庫")).toHaveValue("Internal Insight");
    expect(filterBar().getByLabelText("子資料夾")).toHaveValue("Technology");

    await userEvent.selectOptions(filterBar().getByLabelText("決定"), "adopted");
    await waitFor(() => {
      const last = listCalls(calls).at(-1)!.url.searchParams;
      expect(last.get("decision")).toBe("adopted");
      expect(last.get("page")).toBe("1");
    });
    expect(screen.getByTestId("where")).toHaveTextContent("decision=adopted");
    expect(screen.getByTestId("where")).not.toHaveTextContent("page=");
    await userEvent.selectOptions(filterBar().getByLabelText("決定"), "");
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
    expect(await filterBar().findByRole("status")).toHaveTextContent("篩選選項載入失敗：選項壞了");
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
  it("title link, a small line with domain and topics, the date, and the status labels", async () => {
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
    // card layout (design 7.2): the date sits next to the title, the second line is 來源 · 主題
    expect(row).toHaveTextContent("research.example.org · MT-08, CP-02");
    expect(row).toHaveTextContent("2026-10-05");
    expect(within(row).getByText("僅依搜尋摘要")).toBeInTheDocument();
    expect(within(row).queryByText("內部購買，僅限內部使用")).toBeNull();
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

  it("U-01 internal-only reports get 內部購買，僅限內部使用; excluded ones get 已排除", async () => {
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
    expect(within(rows[0]).getByText("內部購買，僅限內部使用")).toBeInTheDocument();
    expect(within(rows[0]).queryByText("已排除")).toBeNull();
    expect(within(rows[1]).getByText("已排除")).toBeInTheDocument();
    expect(within(rows[1]).queryByText("內部購買，僅限內部使用")).toBeNull();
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
    expect(within(cell).getByText("主管 3")).toHaveClass("font-semibold");
    for (const text of ["業務 1", "研發 2", "PM 2"]) expect(within(cell).getByText(text)).not.toHaveClass("font-semibold");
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
    for (const cell of cells) expect(cell.querySelector(".font-semibold")).toBeNull();
  });

  it("warnings of a row are shown in the warning colour (for example broken reader data)", async () => {
    setup(() =>
      json(200, curationPage([curationItem(1, { readers: [], warnings: ["readers 格式錯誤，無法讀取"] })])),
    );
    renderApp("/curate");
    const warning = await screen.findByText("readers 格式錯誤，無法讀取");
    expect(warning).toHaveClass("text-warn");
  });

  it("each row has the controls: decision pressed, library and 子資料夾 selects, 人工 marks with the automatic value", async () => {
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
    const decision = (i: number, name: string) => within(rows[i]).getByRole("button", { name });

    expect(decision(0, "未決定")).toHaveAttribute("aria-pressed", "true");
    expect(within(rows[0]).getByRole("combobox", { name: "文件庫" })).toHaveValue("auto");
    expect(within(rows[0]).getByRole("combobox", { name: "子資料夾" })).toHaveValue("auto");
    expect(within(rows[0]).getByRole("option", { name: "自動（Public source）" })).toBeInTheDocument();
    expect(within(rows[0]).queryByText("人工")).toBeNull();

    expect(decision(1, "採用")).toHaveAttribute("aria-pressed", "true");
    expect(within(rows[1]).getByRole("combobox", { name: "文件庫" })).toHaveValue("Internal Insight");
    expect(within(rows[1]).getByRole("combobox", { name: "子資料夾" })).toHaveValue("Technology");
    const marks = within(rows[1]).getAllByText("人工");
    expect(marks.map((m) => m.getAttribute("title"))).toEqual(["自動值：Public source", "自動值：Competitors"]);

    expect(decision(2, "不採用")).toHaveAttribute("aria-pressed", "true");
    // one controls block per card (the table's 決定與分類 column is gone with the table: UC-08)
    expect(screen.getAllByTestId("curation-controls")).toHaveLength(3);
    expect(screen.queryByRole("columnheader")).toBeNull();
  });

  it("a missing automatic value shows 自動（無） and no 人工 mark", async () => {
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
    expect(within(row).getAllByRole("option", { name: "自動（無）" })).toHaveLength(2);
    expect(within(row).queryByText("人工")).toBeNull();
  });

  it("an excluded report cannot be adopted from its row", async () => {
    setup(() => json(200, curationPage([curationItem(1, { status: "excluded" })])));
    renderApp("/curate?hidden=1");
    const row = await screen.findByTestId("curate-row");
    expect(within(row).getByRole("button", { name: "採用" })).toBeDisabled();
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
    // The first answer is held back by hand, so "still loading" is a fact and not a matter of timing.
    let release: (r: Response) => void = () => {};
    const first = new Promise<Response>((resolve) => (release = resolve));
    let n = 0;
    setup(() => (++n === 1 ? first : json(500, { detail: "壞了" })));
    renderApp("/curate");
    await screen.findByRole("heading", { name: "挑選與歸類" });
    expect(screen.getByRole("button", { name: /^匯出已採用的/ })).toBeDisabled();
    release(json(200, curationPage([curationItem(1)], 1, 4)));
    expect(await screen.findByRole("button", { name: "匯出已採用的 4 篇（zip）" })).toBeEnabled();
    await userEvent.click(screen.getByLabelText("相關度：低"));
    expect(await screen.findByRole("alert")).toHaveTextContent("壞了");
    expect(screen.getByRole("button", { name: "匯出已採用的 4 篇（zip）" })).toBeEnabled();
  });

  it("click: downloads /api/curation/export, saves it, says 已下載 N 篇", async () => {
    installCurateFetch({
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
    installCurateFetch({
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

// ---------- C3: saving from the rows ----------

function deferred() {
  const box: { release: (r: Response) => void } = { release: () => {} };
  const promise = new Promise<Response>((resolve) => (box.release = resolve));
  return { box, promise };
}

const adoptButton = (row: HTMLElement) => within(row).getByRole("button", { name: "採用" });
const exportButton = (n: number) => screen.findByRole("button", { name: `匯出已採用的 ${n} 篇（zip）` });

describe("CuratePage (saving in the rows)", () => {
  it("a saved row changes in place: same element, no loading; the quiet refresh then brings N from the server", async () => {
    const server = curationServer([curationItem(1, { title: "第一篇" }), curationItem(2, { title: "第二篇" })], {
      baseAdopted: 4,
    });
    const calls = installCurateFetch(server.routes);
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    await exportButton(4);
    await userEvent.click(adoptButton(rows[0]));
    await waitFor(() => expect(adoptButton(rows[0])).toHaveAttribute("aria-pressed", "true"));
    // the same DOM element is still on the page (not unmounted), the other row is untouched
    expect(screen.getAllByTestId("curate-row")[0]).toBe(rows[0]);
    expect(screen.queryByTestId("loading")).toBeNull();
    await exportButton(5); // from the server's adopted_total after the save
    expect(listCalls(calls)).toHaveLength(2);
    expect(screen.getAllByTestId("curate-row")[0]).toBe(rows[0]);
    expect(within(rows[1]).getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true");
    // no filter on 決定: the row still matches, so no fade and no label
    expect(rows[0]).not.toHaveAttribute("data-off-filter");
    expect(screen.queryByTestId("off-filter-note")).toBeNull();
  });

  it("a row that no longer matches the filter stays, faded, with its new decision, until the filters change", async () => {
    const server = curationServer([curationItem(1, { title: "第一篇" }), curationItem(2, { title: "第二篇" })]);
    const calls = installCurateFetch(server.routes);
    renderApp("/curate?decision=undecided");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(adoptButton(rows[0]));
    expect(await within(rows[0]).findByTestId("off-filter-note")).toHaveTextContent("已採用");
    expect(rows[0]).toHaveClass("opacity-85");
    expect(rows[0]).toHaveAttribute("data-off-filter", "true");
    expect(rows[1]).not.toHaveClass("opacity-85");
    // the quiet refresh after the save no longer lists it, but it stays (same element), faded
    await exportButton(1);
    expect(screen.getAllByTestId("curate-row")).toHaveLength(2);
    expect(screen.getAllByTestId("curate-row")[0]).toBe(rows[0]);
    expect(rows[0]).toHaveAttribute("data-off-filter", "true");

    // changing the decision again updates the label; going back to a matching value removes the fade
    await userEvent.click(within(rows[0]).getByRole("button", { name: "不採用" }));
    await waitFor(() => expect(within(rows[0]).getByTestId("off-filter-note")).toHaveTextContent("不採用"));
    await userEvent.click(within(rows[0]).getByRole("button", { name: "未決定" }));
    await waitFor(() => expect(rows[0]).not.toHaveAttribute("data-off-filter"));
    expect(rows[0]).not.toHaveClass("opacity-85");

    // adopt again, then change a filter: the list loads again and the fade is gone
    await userEvent.click(adoptButton(rows[0]));
    await within(rows[0]).findByTestId("off-filter-note");
    const before = listCalls(calls).length;
    await userEvent.click(screen.getByLabelText("相關度：低"));
    await waitFor(() => expect(listCalls(calls).length).toBeGreaterThan(before));
    await waitFor(() => expect(screen.queryByTestId("off-filter-note")).toBeNull());
    // the server's list (undecided only) now has just the other report
    await waitFor(() => expect(screen.getAllByTestId("curate-row")).toHaveLength(1));
    for (const row of screen.getAllByTestId("curate-row")) expect(row).not.toHaveClass("opacity-85");
  });

  it("with a library or 子資料夾 filter, a row saved to another value is faded with that value as the label", async () => {
    installCurateFetch(curationServer([curationItem(1), curationItem(2)]).routes);
    renderApp("/curate?library=Public+source&category=Competitors");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.selectOptions(within(rows[0]).getByRole("combobox", { name: "文件庫" }), "Internal Insight");
    expect(await within(rows[0]).findByTestId("off-filter-note")).toHaveTextContent("文件庫：Internal Insight");
    await userEvent.selectOptions(within(rows[1]).getByRole("combobox", { name: "子資料夾" }), "Technology");
    expect(await within(rows[1]).findByTestId("off-filter-note")).toHaveTextContent("子資料夾：Technology");
  });

  it("the export number is the server's: up on adopt, down on adopt -> reject, unchanged by a classification save", async () => {
    installCurateFetch(curationServer([curationItem(1), curationItem(2)], { baseAdopted: 1 }).routes);
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    await exportButton(1);

    await userEvent.click(adoptButton(rows[0]));
    await exportButton(2);
    // a classification save of an adopted report does not count it twice
    await userEvent.selectOptions(within(rows[0]).getByRole("combobox", { name: "子資料夾" }), "Technology");
    await waitFor(() => expect(within(rows[0]).getByText("人工")).toBeInTheDocument());
    await exportButton(2);
    // adopted -> rejected takes it away again
    await userEvent.click(within(rows[0]).getByRole("button", { name: "不採用" }));
    await exportButton(1);
    // undecided -> rejected does not change N
    await userEvent.click(within(rows[1]).getByRole("button", { name: "不採用" }));
    await waitFor(() => expect(within(rows[1]).getByRole("button", { name: "不採用" })).toHaveAttribute("aria-pressed", "true"));
    await exportButton(1);
  });

  it("N shows what the server says, even when the list said 0 adopted but the row showed one", async () => {
    // the server has 0 adopted outside the list and one adopted row; un-adopting it gives 0 (never below)
    installCurateFetch(
      curationServer([curationItem(1, { curation: curation(1, { decision: "adopted" }) })], { baseAdopted: 0 }).routes,
    );
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    await exportButton(1);
    await userEvent.click(within(row).getByRole("button", { name: "不採用" }));
    await waitFor(() => expect(within(row).getByRole("button", { name: "不採用" })).toHaveAttribute("aria-pressed", "true"));
    await waitFor(() => expect(screen.getByRole("button", { name: /匯出已採用的 0 篇/ })).toBeDisabled());
  });

  it("a late resync (the answer was lost, then the server turned out to have saved) updates the row and N once", async () => {
    const server = curationServer([curationItem(1)], { baseAdopted: 4 });
    installCurateFetch({
      ...server.routes,
      "PUT /api/reports/1/decision": () => {
        server.set(1, { decision: "adopted" }); // the server saved, but the answer is lost
        throw new TypeError("down");
      },
    });
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    await exportButton(4);
    await userEvent.click(adoptButton(row));
    await exportButton(5);
    expect(adoptButton(row)).toHaveAttribute("aria-pressed", "true");
    expect(within(row).getByRole("alert")).toHaveTextContent("連不到後端");
    await new Promise((r) => setTimeout(r, 30));
    await exportButton(5);
  });

  it("a failed save is red in the row and also a dismissible notice with the report number", async () => {
    installCurateFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/curation/reports": () => json(200, curationPage([curationItem(7)], 1, 4)),
      "PUT /api/reports/7/decision": () => json(409, { detail: "報告已被排除" }),
    });
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    await userEvent.click(adoptButton(row));
    const notice = await screen.findByTestId("app-notice");
    expect(notice).toHaveTextContent("報告 #7 儲存失敗：報告已被排除");
    expect(within(row).getByRole("alert")).toHaveTextContent("報告已被排除");
    expect(adoptButton(row)).toHaveAttribute("aria-pressed", "false");
    await exportButton(4);
    await userEvent.click(within(notice).getByRole("button", { name: "關閉報告 #7 的通知" }));
    expect(screen.queryByTestId("app-notice")).toBeNull();
    // the row's own message stays
    expect(within(row).getByRole("alert")).toBeInTheDocument();
  });

  it("a failure that arrives after the row was left (previous page) still shows as a notice", async () => {
    const hold = deferred();
    installCurateFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/curation/reports": (url) =>
        json(200, curationPage([curationItem(Number(url.searchParams.get("page") ?? "1") * 10)], 45, 4, Number(url.searchParams.get("page") ?? "1"))),
      "PUT /api/reports/20/decision": () => hold.promise,
    });
    renderApp("/curate?page=2");
    const row = await screen.findByTestId("curate-row");
    await userEvent.click(adoptButton(row));
    await userEvent.click(screen.getByRole("button", { name: "上一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("第 1 / 3 頁"));
    expect(screen.queryByTestId("app-notice")).toBeNull();
    hold.box.release(json(503, { detail: "x" }));
    const notice = await screen.findByTestId("app-notice");
    expect(notice).toHaveTextContent("報告 #20 儲存失敗：系統忙碌");
    // the notice is app-wide: it is still there on another page of the app
    await userEvent.click(screen.getByRole("link", { name: "電子報" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/newsletter");
    expect(screen.getByTestId("app-notice")).toBeInTheDocument();
  });
});

describe("CuratePage (past the last page)", () => {
  it("a page after the end goes to the last page (the URL is replaced, no empty message)", async () => {
    const calls = setup((url) => {
      const page = Number(url.searchParams.get("page") ?? "1");
      return json(200, curationPage(page > 3 ? [] : [curationItem(page)], 45, 0, page));
    });
    renderApp("/curate?page=9");
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 45 篇，第 3 / 3 頁"));
    expect(screen.getByTestId("where")).toHaveTextContent("page=3");
    expect(screen.queryByTestId("empty")).toBeNull();
    expect(listCalls(calls).map((c) => c.url.searchParams.get("page"))).toEqual(["9", "3"]);
    expect(screen.getByRole("button", { name: "下一頁" })).toBeDisabled();
  });

  it("no reports at all still shows the empty message", async () => {
    const calls = setup(() => json(200, curationPage([], 0, 0)));
    renderApp("/curate?page=2");
    expect(await screen.findByTestId("empty")).toHaveTextContent("沒有符合條件的報告");
    expect(listCalls(calls)).toHaveLength(1);
  });
});

// ---------- ui_curate.feature: the count row and the cards ----------

const items = (count: number) => Array.from({ length: count }, (_, i) => curationItem(i + 1));
const shownIds = () =>
  screen
    .getAllByTestId("curate-row")
    .map((row) => Number(within(row).getByRole("link").getAttribute("href")?.split("/").pop()));
const pressedOf = (row: HTMLElement, name: string) => within(row).getByRole("button", { name });
const undecidedCount = () => screen.getByTestId("count-undecided");
const thisWeekCount = () => screen.getByTestId("count-this-week");
/** Wednesday 12:00 in Taipei: the Monday of the week is 2026-11-30. */
const WEDNESDAY = new Date("2026-12-02T04:00:00Z");

/** The list answers by what it is asked: 14 undecided reports, 21 found this week, or 3 of 30 otherwise. */
const countsList: FakeHandler = (url) => {
  if (url.searchParams.get("decision") === "undecided") return json(200, curationPage(items(14), 14, 0));
  if (url.searchParams.get("date_field") === "found") return json(200, curationPage(items(20), 21, 0));
  return json(200, curationPage(items(3), 30, 0));
};

function setupCounts(undecided = 14, thisWeek = 21, list: FakeHandler = countsList): FakeCall[] {
  return installCurateFetch(
    {
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      [LIST_ROUTE]: list,
    },
    fixedCounts(undecided, thisWeek),
  );
}

describe("CuratePage (count row)", () => {
  it("UC-01 under the title: 待挑選 14 and 本週新增 21, above the filter bar, with the list total still above the list", async () => {
    setupCounts();
    renderApp("/curate");
    const heading = await screen.findByRole("heading", { name: "挑選與歸類" });
    await waitFor(() => expect(undecidedCount()).toHaveTextContent(/待挑選\s*14/));
    expect(thisWeekCount()).toHaveTextContent(/本週新增\s*21/);
    const follows = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(follows(heading, undecidedCount())).toBe(true);
    expect(follows(undecidedCount(), thisWeekCount())).toBe(true);
    expect(follows(thisWeekCount(), screen.getByRole("group", { name: "篩選" }))).toBe(true);
    // the old line stays with the list
    await screen.findAllByTestId("curate-row");
    expect(screen.getByTestId("curate-total")).toHaveTextContent("共 30 篇，第 1 / 2 頁");
  });

  it("UC-02 the numbers ignore the filters of the list: a topic filter changes the list, not the count row", async () => {
    const calls = setupCounts();
    renderApp("/curate?topic=MT-01&source=news.example.com&relevance=低&hidden=1");
    await waitFor(() => expect(undecidedCount()).toHaveTextContent(/待挑選\s*14/));
    expect(thisWeekCount()).toHaveTextContent(/本週新增\s*21/);
    const asked = countCalls(calls).map((c) => c.url.searchParams);
    expect(asked.length).toBeGreaterThanOrEqual(3);
    for (const q of asked) {
      expect(q.has("topic")).toBe(false);
      expect(q.has("source")).toBe(false);
      expect(q.has("include_hidden")).toBe(false);
      // 已採用 has no relevance filter at all (UC-14); the other two are 高 and 中, never the list's 低
      expect(q.getAll("relevance")).toEqual(q.get("decision") === "adopted" ? [] : ["高", "中"]);
    }
    // the list itself does carry the filters
    const list = listCalls(calls)[0].url.searchParams;
    expect(list.get("topic")).toBe("MT-01");
    expect(list.getAll("relevance")).toEqual(["低"]);
  });

  it("UC-02 changing a filter does not make the numbers load again or change", async () => {
    const calls = setupCounts();
    renderApp("/curate");
    await waitFor(() => expect(undecidedCount()).toHaveTextContent(/待挑選\s*14/));
    const asked = countCalls(calls).length;
    await userEvent.selectOptions(filterBar().getByLabelText("主題"), "MT-08");
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("topic=MT-08"));
    await screen.findAllByTestId("curate-row");
    expect(countCalls(calls).length).toBe(asked);
    expect(undecidedCount()).toHaveTextContent(/待挑選\s*14/);
    expect(thisWeekCount()).toHaveTextContent(/本週新增\s*21/);
  });

  it("UC-03 clicking 待挑選 sets 決定 = 還沒決定 and puts every other filter back to the default", async () => {
    const calls = setupCounts();
    renderApp("/curate?topic=MT-01&relevance=低&category=Technology&hidden=1&page=2");
    await waitFor(() => expect(undecidedCount()).toHaveTextContent(/待挑選\s*14/));
    await screen.findAllByTestId("curate-row");
    await userEvent.click(undecidedCount());
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/^\/curate\?decision=undecided$/));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 14 篇，第 1 / 1 頁"));
    const last = listCalls(calls).at(-1)!.url.searchParams;
    expect(last.get("decision")).toBe("undecided");
    expect(last.getAll("relevance")).toEqual(["高", "中"]);
    for (const name of ["topic", "category", "include_hidden"]) expect(last.has(name), name).toBe(false);
    expect(last.get("page")).toBe("1");
    expect(filterBar().getByLabelText("決定")).toHaveValue("undecided");
    expect(filterBar().getByLabelText("主題")).toHaveValue("");
    expect(screen.getByLabelText("相關度：高")).toBeChecked();
    expect(screen.getByLabelText("相關度：中")).toBeChecked();
    expect(screen.getByLabelText("相關度：低")).not.toBeChecked();
    const rows = screen.getAllByTestId("curate-row");
    expect(rows).toHaveLength(14);
    for (const row of rows) expect(pressedOf(row, "未決定")).toHaveAttribute("aria-pressed", "true");
  });

  it("UC-14 clicking 已採用 sets 決定 = 已採用 with every relevance level and puts every other filter back to the default", async () => {
    const adoptedRows = (count: number) =>
      Array.from({ length: count }, (_, i) =>
        curationItem(i + 1, {
          relevance_level: i === 0 ? "低" : "高",
          curation: curation(i + 1, { decision: "adopted" }),
        }),
      );
    const list: FakeHandler = (url) =>
      url.searchParams.get("decision") === "adopted"
        ? json(200, curationPage(adoptedRows(5), 5, 5))
        : countsList(url, {});
    const calls = installCurateFetch(
      {
        "GET /api/auth/me": () => json(200, ME),
        "GET /api/reports/filters": () => json(200, OPTIONS),
        [LIST_ROUTE]: list,
      },
      fixedCounts(14, 21, 5),
    );
    renderApp("/curate?topic=MT-01&category=Technology&hidden=1&page=2");
    const adoptedCount = () => screen.getByTestId("count-adopted");
    await waitFor(() => expect(adoptedCount()).toHaveTextContent(/已採用\s*5/));
    await screen.findAllByTestId("curate-row");
    await userEvent.click(adoptedCount());
    await waitFor(() =>
      expect(screen.getByTestId("where")).toHaveTextContent(/^\/curate\?relevance=any&decision=adopted$/),
    );
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 5 篇，第 1 / 1 頁"));
    const last = listCalls(calls).at(-1)!.url.searchParams;
    expect(last.get("decision")).toBe("adopted");
    expect(last.has("relevance")).toBe(false);
    for (const name of ["topic", "category", "include_hidden"]) expect(last.has(name), name).toBe(false);
    expect(last.get("page")).toBe("1");
    expect(filterBar().getByLabelText("決定")).toHaveValue("adopted");
    for (const level of ["高", "中", "低"]) expect(screen.getByLabelText(`相關度：${level}`)).not.toBeChecked();
    const rows = screen.getAllByTestId("curate-row");
    expect(rows).toHaveLength(5);
    for (const row of rows) expect(pressedOf(row, "採用")).toHaveAttribute("aria-pressed", "true");
  });

  it("UC-04 clicking 本週新增 sets 找到日期 from this Monday (Taipei) and puts every other filter back to the default", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(WEDNESDAY);
    const calls = setupCounts();
    renderApp("/curate?topic=MT-01&decision=adopted&category=Technology");
    await waitFor(() => expect(thisWeekCount()).toHaveTextContent(/本週新增\s*21/));
    await userEvent.click(thisWeekCount());
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/date_field=found/));
    const shown = screen.getByTestId("where").textContent ?? "";
    expect(shown.startsWith("/curate?")).toBe(true);
    // nothing but the two parameters of the shortcut (their order does not matter)
    expect([...new URLSearchParams(shown.split("?")[1]).entries()].sort()).toEqual([
      ["date_field", "found"],
      ["from", "2026-11-30"],
    ]);
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 21 篇，第 1 / 2 頁"));
    const last = listCalls(calls).at(-1)!.url.searchParams;
    expect(last.get("date_field")).toBe("found");
    expect(last.get("date_from")).toBe("2026-11-30");
    expect(last.getAll("relevance")).toEqual(["高", "中"]);
    for (const name of ["topic", "decision", "category", "date_to"]) expect(last.has(name), name).toBe(false);
    expect(filterBar().getByLabelText("日期依據")).toHaveValue("found");
    expect(filterBar().getByLabelText("從")).toHaveValue("2026-11-30");
    expect(filterBar().getByLabelText("決定")).toHaveValue("");
  });

  it.each([
    ["Sunday 23:59 in Taipei", "2026-12-06T15:59:00Z", "2026-11-30"],
    ["Monday 00:00 in Taipei", "2026-12-06T16:00:00Z", "2026-12-07"],
  ])("UC-05 the week used by 本週新增 starts on the Taipei Monday (%s)", async (_name, now, monday) => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(now));
    const calls = setupCounts();
    renderApp("/curate");
    await waitFor(() => expect(thisWeekCount()).toHaveTextContent(/本週新增\s*21/));
    const week = countCalls(calls).find((c) => c.url.searchParams.get("date_field") === "found");
    expect(week!.url.searchParams.get("date_from")).toBe(monday);
    await userEvent.click(thisWeekCount());
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(`from=${monday}`));
  });

  it("UC-06 when the numbers cannot be loaded the row shows 「—」 and the list works as usual", async () => {
    installCurateFetch(
      {
        "GET /api/auth/me": () => json(200, ME),
        "GET /api/reports/filters": () => json(200, OPTIONS),
        [LIST_ROUTE]: () => json(200, curationPage([curationItem(1, { title: "第一篇" }), curationItem(2)], 2, 0)),
      },
      () => json(500, { detail: "數字壞了" }),
    );
    renderApp("/curate");
    expect(await screen.findAllByTestId("curate-row")).toHaveLength(2);
    await waitFor(() => expect(undecidedCount()).toHaveTextContent("—"));
    expect(thisWeekCount()).toHaveTextContent("—");
    expect(screen.queryByText("0")).toBeNull();
    expect(errorSpy).toHaveBeenCalled();
    expect(screen.getByTestId("curate-total")).toHaveTextContent("共 2 篇，第 1 / 1 頁");
    // no red alert for the numbers: it would be read as a failure of the list
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("link", { name: "第一篇" })).toBeInTheDocument();
  });

  it("UC-06 a slow count never holds the list back", async () => {
    installCurateFetch(
      {
        "GET /api/auth/me": () => json(200, ME),
        "GET /api/reports/filters": () => json(200, OPTIONS),
        [LIST_ROUTE]: () => json(200, curationPage([curationItem(1)])),
      },
      () => new Promise<Response>(() => {}), // never answers
    );
    renderApp("/curate");
    expect(await screen.findAllByTestId("curate-row")).toHaveLength(1);
    expect(screen.queryByText("0")).toBeNull();
  });

  it("UC-07 saving a report in a card refreshes 待挑選 (N becomes N-1) and stays in step with the server", async () => {
    const server = curationServer(items(3), { baseAdopted: 0 });
    const calls = installCurateFetch(server.routes, server.routes[LIST_ROUTE]);
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    await waitFor(() => expect(undecidedCount()).toHaveTextContent(/待挑選\s*3/));
    const asked = countCalls(calls).length;
    await userEvent.click(within(rows[0]).getByRole("button", { name: "採用" }));
    await waitFor(() => expect(pressedOf(rows[0], "採用")).toHaveAttribute("aria-pressed", "true"));
    await waitFor(() => expect(undecidedCount()).toHaveTextContent(/待挑選\s*2/));
    expect(countCalls(calls).length).toBeGreaterThan(asked);
    // un-doing it brings the number back
    await userEvent.click(pressedOf(rows[0], "未決定"));
    await waitFor(() => expect(undecidedCount()).toHaveTextContent(/待挑選\s*3/));
    // reject: not undecided any more
    await userEvent.click(pressedOf(rows[1], "不採用"));
    await waitFor(() => expect(undecidedCount()).toHaveTextContent(/待挑選\s*2/));
  });

  it("UC-07 a failed save does not change the numbers", async () => {
    const calls = installCurateFetch(
      {
        "GET /api/auth/me": () => json(200, ME),
        "GET /api/reports/filters": () => json(200, OPTIONS),
        [LIST_ROUTE]: () => json(200, curationPage([curationItem(7)], 1, 4)),
        "PUT /api/reports/7/decision": () => json(409, { detail: "報告已被排除" }),
      },
      fixedCounts(14, 21),
    );
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    await waitFor(() => expect(undecidedCount()).toHaveTextContent(/待挑選\s*14/));
    const asked = countCalls(calls).length;
    await userEvent.click(within(row).getByRole("button", { name: "採用" }));
    await screen.findByTestId("app-notice");
    expect(undecidedCount()).toHaveTextContent(/待挑選\s*14/);
    expect(countCalls(calls).length).toBe(asked);
  });
});

describe("CuratePage (cards)", () => {
  it("UC-08 every report is a card (an article), and the page has no table at all", async () => {
    setup(() => json(200, curationPage([curationItem(1), curationItem(2), curationItem(3)])));
    const { container } = renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    expect(rows).toHaveLength(3);
    for (const row of rows) expect(row.tagName).toBe("ARTICLE");
    expect(container.querySelector("table")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByRole("row")).toBeNull();
    expect(screen.queryByRole("columnheader")).toBeNull();
    expect(screen.getByTestId("curate-total")).toHaveTextContent("共 3 篇，第 1 / 1 頁");
  });

  it("UC-08 each card keeps everything the four table columns had", async () => {
    setup(() =>
      json(
        200,
        curationPage([
          curationItem(1, {
            title: "交換器報告",
            source_domain: "research.example.org",
            published_at: "2026-10-05",
            topic_ids: ["MT-08", "CP-02"],
            summary_preview: "這是摘要開頭",
            warnings: ["readers 格式錯誤，無法讀取"],
            relevance_level: "高",
            snippet_only: true,
            primary_reader: "主管",
            readers: [
              { reader: "業務", score: 1, reason: "r" },
              { reader: "研發", score: 2, reason: "r" },
              { reader: "PM", score: 2, reason: "r" },
              { reader: "主管", score: 3, reason: "r" },
            ],
          }),
        ]),
      ),
    );
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    // column 1 (標題)
    expect(within(row).getByRole("link", { name: "交換器報告" })).toHaveAttribute("href", "/reports/1");
    expect(row).toHaveTextContent("2026-10-05");
    expect(row).toHaveTextContent("research.example.org · MT-08, CP-02");
    expect(within(row).getByText("這是摘要開頭")).toBeInTheDocument();
    expect(within(row).getByText("readers 格式錯誤，無法讀取")).toHaveClass("text-warn");
    // column 2 (狀態)
    expect(within(row).getByText("高")).toBeInTheDocument();
    expect(within(row).getByText("僅依搜尋摘要")).toBeInTheDocument();
    // column 3 (讀者)
    expect(within(row).getByTestId("reader-scores")).toHaveTextContent("業務 1 · 研發 2 · PM 2 · 主管 3");
    expect(within(within(row).getByTestId("reader-scores")).getByText("主管 3")).toHaveClass("font-semibold");
    // column 4 (決定與分類)
    for (const name of ["採用", "不採用", "未決定"]) expect(within(row).getByRole("button", { name })).toBeInTheDocument();
    expect(within(row).getByRole("combobox", { name: "文件庫" })).toBeInTheDocument();
    expect(within(row).getByRole("combobox", { name: "子資料夾" })).toBeInTheDocument();
  });

  it("UC-09 adopting in a card saves it: the button becomes the light solid one; a new 子資料夾 is kept", async () => {
    const server = curationServer(items(2));
    installCurateFetch(server.routes);
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(within(rows[0]).getByRole("button", { name: "採用" }));
    await waitFor(() => expect(pressedOf(rows[0], "採用")).toHaveAttribute("aria-pressed", "true"));
    expect(pressedOf(rows[0], "採用")).toHaveClass("bg-fg", "text-canvas");
    expect(pressedOf(rows[0], "未決定")).not.toHaveClass("bg-fg");
    expect(server.get(1).decision).toBe("adopted");
    expect(screen.getAllByTestId("curate-row")[0]).toBe(rows[0]); // saved in place, the card is not rebuilt

    await userEvent.selectOptions(within(rows[0]).getByRole("combobox", { name: "子資料夾" }), "Technology");
    await waitFor(() => expect(within(rows[0]).getByText("人工")).toBeInTheDocument());
    expect(server.get(1).category.user).toBe("Technology");
    expect(within(rows[0]).getByRole("combobox", { name: "子資料夾" })).toHaveValue("Technology");
    // the other card did not change
    expect(pressedOf(rows[1], "未決定")).toHaveAttribute("aria-pressed", "true");
  });

  it("UC-09 rejecting in a card saves it too", async () => {
    const server = curationServer(items(1));
    installCurateFetch(server.routes);
    renderApp("/curate");
    const row = await screen.findByTestId("curate-row");
    await userEvent.click(within(row).getByRole("button", { name: "不採用" }));
    await waitFor(() => expect(pressedOf(row, "不採用")).toHaveAttribute("aria-pressed", "true"));
    expect(pressedOf(row, "不採用")).toHaveClass("bg-fg");
    expect(server.get(1).decision).toBe("rejected");
  });

  it("UC-10 with the filter 決定：還沒決定, rejecting a card leaves it in place, faded to 85%, with the note", async () => {
    installCurateFetch(curationServer(items(2)).routes);
    renderApp("/curate?decision=undecided");
    const rows = await screen.findAllByTestId("curate-row");
    await userEvent.click(within(rows[0]).getByRole("button", { name: "不採用" }));
    const note = await within(rows[0]).findByTestId("off-filter-note");
    expect(note).toHaveTextContent("不採用");
    expect(rows[0]).toHaveClass("opacity-85");
    expect(rows[0]).not.toHaveClass("opacity-60");
    expect(rows[0]).toHaveAttribute("data-off-filter", "true");
    expect(screen.getAllByTestId("curate-row")[0]).toBe(rows[0]);
    expect(rows[1]).not.toHaveClass("opacity-85");
    expect(within(rows[0]).getByRole("link")).toBeInTheDocument(); // still readable and usable
  });

  it("UC-11 下一頁 shows the cards of page 2 and the total line follows", async () => {
    const calls = installCurateFetch(curationServer(items(45)).routes);
    renderApp("/curate");
    await screen.findAllByTestId("curate-row");
    expect(shownIds()).toEqual(Array.from({ length: 20 }, (_, i) => i + 1));
    expect(screen.getByTestId("curate-total")).toHaveTextContent("共 45 篇，第 1 / 3 頁");
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(screen.getByTestId("curate-total")).toHaveTextContent("共 45 篇，第 2 / 3 頁"));
    await waitFor(() => expect(shownIds()).toEqual(Array.from({ length: 20 }, (_, i) => i + 21)));
    expect(screen.getByTestId("where")).toHaveTextContent("page=2");
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("2");
    for (const row of screen.getAllByTestId("curate-row")) expect(row.tagName).toBe("ARTICLE");
    await userEvent.click(screen.getByRole("button", { name: "下一頁" }));
    await waitFor(() => expect(shownIds()).toEqual(Array.from({ length: 5 }, (_, i) => i + 41)));
    expect(screen.getByRole("button", { name: "下一頁" })).toBeDisabled();
  });
});
