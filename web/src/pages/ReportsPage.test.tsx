import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { OPTIONS, listItem, page } from "../test/samples";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

function setup(reports: FakeHandler, filters: FakeHandler = () => json(200, OPTIONS)): FakeCall[] {
  return installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": filters,
    "GET /api/reports": reports,
  });
}

const reportCalls = (calls: FakeCall[]) => calls.filter((c) => c.url.pathname === "/api/reports");

describe("ReportsPage", () => {
  it("default view asks for 高 and 中, hides excluded/duplicates/insufficient, shows rows and labels", async () => {
    const calls = setup(() =>
      json(200, page([listItem(1, { title: "第一篇", snippet_only: true }), listItem(2, { title: "第二篇" })], 2)),
    );
    renderApp("/reports");
    expect(await screen.findByRole("link", { name: "第一篇" })).toHaveAttribute("href", "/reports/1");
    expect(screen.getAllByTestId("report-row")).toHaveLength(2);
    expect(screen.getByTestId("report-total")).toHaveTextContent("共 2 篇，第 1 / 1 頁");
    expect(screen.getByText("僅依搜尋摘要")).toBeInTheDocument();
    const q = reportCalls(calls)[0].url.searchParams;
    expect(q.getAll("relevance")).toEqual(["高", "中"]);
    expect(q.has("include_hidden")).toBe(false);
    expect(screen.getByLabelText("相關度：高")).toBeChecked();
    expect(screen.getByLabelText("相關度：低")).not.toBeChecked();
  });

  it("changing filters updates the URL and the API query, and goes back to page 1", async () => {
    const calls = setup(() => json(200, page([listItem(1)], 45, 1)));
    renderApp("/reports?page=3");
    await screen.findAllByTestId("report-row");
    await userEvent.click(screen.getByLabelText("相關度：低"));
    await waitFor(() =>
      expect(screen.getByTestId("where")).toHaveTextContent(
        "/reports?relevance=%E9%AB%98&relevance=%E4%B8%AD&relevance=%E4%BD%8E",
      ),
    );
    await userEvent.selectOptions(screen.getByLabelText("類別"), "Competitors");
    await userEvent.click(screen.getByLabelText("也顯示排除、近似重複、內容不足"));
    await waitFor(() => {
      const q = reportCalls(calls).at(-1)!.url.searchParams;
      expect(q.getAll("relevance")).toEqual(["高", "中", "低"]);
      expect(q.get("category")).toBe("Competitors");
      expect(q.get("include_hidden")).toBe("true");
      expect(q.get("page")).toBe("1");
    });
    expect(screen.getByTestId("where")).toHaveTextContent("category=Competitors");
    expect(screen.getByTestId("where")).toHaveTextContent("hidden=1");
  });

  it("topic names come from the filters API; a warning from it is shown", async () => {
    setup(
      () => json(200, page([listItem(1)])),
      () => json(200, { ...OPTIONS, warning: "讀不到關鍵字清單" }),
    );
    renderApp("/reports");
    expect(await screen.findByRole("option", { name: "MT-08 工業交換器市場" })).toBeInTheDocument();
    expect(screen.getByText("讀不到關鍵字清單")).toBeInTheDocument();
  });

  it("a bad source domain is not applied", async () => {
    const calls = setup(() => json(200, page([listItem(1)])));
    renderApp("/reports");
    await screen.findAllByTestId("report-row");
    await userEvent.type(screen.getByLabelText("來源網域"), "bad domain!{Enter}");
    expect(await screen.findByText("來源網域格式不對")).toBeInTheDocument();
    expect(reportCalls(calls).every((c) => !c.url.searchParams.has("source"))).toBe(true);
  });

  it("empty: message, clear button, hint about hidden reports", async () => {
    setup(() => json(200, page([], 0)));
    renderApp("/reports?category=Exhibition");
    const empty = await screen.findByTestId("empty");
    expect(empty).toHaveTextContent("沒有符合條件的報告");
    expect(empty).toHaveTextContent("也可以打開「也顯示排除、近似重複、內容不足」");
    await userEvent.click(within(empty).getByRole("button", { name: "清除篩選" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/^\/reports$/));
  });

  it("error: backend message and a retry button that loads again", async () => {
    let fail = true;
    setup(() =>
      fail ? json(422, { detail: "參數錯誤：date_from 不能晚於 date_to" }) : json(200, page([listItem(1)])),
    );
    renderApp("/reports?from=2026-05-01&to=2026-01-01");
    expect(await screen.findByRole("alert")).toHaveTextContent("參數錯誤：date_from 不能晚於 date_to");
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "重試" }));
    expect(await screen.findAllByTestId("report-row")).toHaveLength(1);
  });

  it("logged in but the report API answers 401: back to /login remembering the filtered page", async () => {
    setup(() => json(401, { detail: "請先登入" }));
    renderApp("/reports?category=Competitors&relevance=%E4%BD%8E");
    await waitFor(() =>
      expect(screen.getByTestId("where")).toHaveTextContent(
        "/login?next=%2Freports%3Fcategory%3DCompetitors%26relevance%3D%25E4%25BD%258E",
      ),
    );
    expect(screen.getByText("登入已過期，請重新登入")).toBeInTheDocument();
  });
});
