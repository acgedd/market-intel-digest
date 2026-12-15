import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CurationListItem } from "../lib/types";
import { LIST_ROUTE, countCalls, fixedCounts, installCurateFetch, listCalls } from "../test/curateFetch";
import { ME, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { fpItem } from "../test/fullReportBSamples";
import { TEXT_EN, TEXT_ZH, fgCuration, fgItem } from "../test/fullReportCSamples";
import { CJK } from "../test/i18nContract";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curationPage } from "../test/samples";

/**
 * full_report.feature part C on the curation page: the number 「待下載 N」 in the count row (FG-06), clicking it
 * shows only the waiting reports and the address keeps `download=pending` (FG-08), and 不下載 on a card takes the
 * report out of the number and can be taken back (FG-09).
 * The fake server below keeps state: a saved `skip_download` changes what the list and the count answer afterwards.
 */

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

type Row = CurationListItem & { download_pending?: boolean; skip_download?: boolean };

const REFUSED = "後端說：不行";
const T = { a: "Waiting report A", b: "Waiting report B", c: "Waiting report C", free: "Free report" };

function server(refuse = false): FakeCall[] {
  const rows = new Map<number, Row>(
    (
      [
        fgItem(1, "pending", { title: T.a }),
        fgItem(2, "pending", { title: T.b }),
        fgItem(3, "pending", { title: T.c }),
        fpItem(4, "full_report", "report_pdf", "free", { title: T.free, download_pending: false, skip_download: false }),
      ] as Row[]
    ).map((row) => [row.id, row]),
  );
  let clock = 0;
  const stamp = () => new Date(Date.UTC(2026, 11, 16, 3, 0, 0) + ++clock * 1000).toISOString();
  const waiting = () => [...rows.values()].filter((row) => row.download_pending);

  const list: FakeHandler = (url) => {
    const hit = url.searchParams.get("download") === "pending" ? waiting() : [...rows.values()];
    return json(200, curationPage(hit));
  };
  const counts: FakeHandler = (url) =>
    url.searchParams.get("download") === "pending" ? json(200, curationPage([], waiting().length)) : fixedCounts(14, 21, 5)(url, {});
  const routes: Record<string, FakeHandler> = {
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    [LIST_ROUTE]: list,
  };
  for (const id of [1, 2, 3]) {
    routes[`PUT /api/reports/${id}/classification`] = (_url, init) => {
      if (refuse) return json(409, { detail: REFUSED });
      const skip = (JSON.parse(String(init.body)) as { skip_download: boolean }).skip_download;
      const curation = { ...fgCuration(id, skip), updated_at: stamp() };
      rows.set(id, { ...rows.get(id)!, skip_download: skip, download_pending: !skip, curation });
      return json(200, { curation, changed: true, warnings: [] });
    };
    routes[`GET /api/reports/${id}/curation`] = () => json(200, { curation: rows.get(id)!.curation, history: [] });
  }
  return installCurateFetch(routes, counts);
}

const where = () => screen.getByTestId("where");
const downloadCount = () => screen.getByTestId("count-download");
const rowOf = (title: string) => {
  const row = screen.getAllByTestId("curate-row").find((r) => within(r).queryByRole("link", { name: title }));
  if (!row) throw new Error(`no card titled ${title}`);
  return within(row);
};
const titles = () => screen.getAllByTestId("curate-row").map((r) => within(r).getAllByRole("link")[0].textContent);
const putBodies = (calls: FakeCall[]) => calls.filter((c) => c.method === "PUT").map((c) => JSON.parse(String(c.init.body)));

describe("curation page: the 待下載 number", () => {
  it("FG-06 with three waiting reports the count row says 待下載 3, after 已採用 and above the filter bar", async () => {
    server();
    renderApp("/curate");
    await screen.findAllByTestId("curate-row");
    await waitFor(() => expect(downloadCount()).toHaveTextContent(new RegExp(`^\\s*${TEXT_ZH.countDownload}\\s*3\\s*$`)));
    const follows = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(follows(screen.getByTestId("count-adopted"), downloadCount())).toBe(true);
    expect(follows(downloadCount(), screen.getByRole("group", { name: "篩選" }))).toBe(true);
    expect(screen.getByTestId("count-undecided")).toHaveTextContent(/待挑選\s*14/);
  });

  it("FG-06 the number ignores the filters of the list", async () => {
    const calls = server();
    renderApp("/curate?topic=MT-08&relevance=低&hidden=1");
    await waitFor(() => expect(downloadCount()).toHaveTextContent(/待下載\s*3/));
    const asked = countCalls(calls).filter((c) => c.url.searchParams.get("download") === "pending");
    expect(asked).toHaveLength(1);
    const q = asked[0].url.searchParams;
    expect(q.has("topic")).toBe(false);
    expect(q.has("include_hidden")).toBe(false);
    expect(q.getAll("relevance")).toEqual(["高", "中"]);
  });
});

describe("curation page: clicking 待下載", () => {
  it("FG-08 shows only the waiting reports, drops every other filter, and the address keeps download=pending", async () => {
    const calls = server();
    renderApp("/curate?topic=MT-08&relevance=低&category=Technology&decision=adopted&hidden=1&page=2");
    await waitFor(() => expect(downloadCount()).toHaveTextContent(/待下載\s*3/));
    await userEvent.click(downloadCount());
    await waitFor(() => expect(where()).toHaveTextContent(/^\/curate\?download=pending$/));
    await waitFor(() => expect(listCalls(calls).at(-1)!.url.searchParams.get("download")).toBe("pending"));
    const q = listCalls(calls).at(-1)!.url.searchParams;
    for (const name of ["topic", "category", "decision", "include_hidden", "content_type", "access"]) expect(q.has(name), name).toBe(false);
    expect(q.getAll("relevance")).toEqual(["高", "中"]);
    expect(q.get("page")).toBe("1");
    await waitFor(() => expect(titles()).toEqual([T.a, T.b, T.c]));
  });

  it("FG-08 an address with download=pending is sent to the server, so a reload keeps the filter", async () => {
    const calls = server();
    renderApp("/curate?download=pending");
    await screen.findAllByTestId("curate-row");
    expect(listCalls(calls)[0].url.searchParams.get("download")).toBe("pending");
    expect(titles()).toEqual([T.a, T.b, T.c]);
    expect(where()).toHaveTextContent("download=pending");
  });

  it("FG-08 a download value that is not `pending` in the address is ignored: nothing is sent", async () => {
    const calls = server();
    renderApp("/curate?download=all");
    await screen.findAllByTestId("curate-row");
    expect(listCalls(calls)[0].url.searchParams.has("download")).toBe(false);
    expect(titles()).toEqual([T.a, T.b, T.c, T.free]);
  });

  it("FG-08 going to the next page or changing another filter keeps download=pending in the address", async () => {
    server();
    renderApp("/curate?download=pending");
    await screen.findAllByTestId("curate-row");
    await userEvent.selectOptions(within(screen.getByRole("group", { name: "篩選" })).getByLabelText("主題"), "MT-08");
    await waitFor(() => expect(where()).toHaveTextContent("topic=MT-08"));
    expect(where()).toHaveTextContent("download=pending");
  });
});

describe("curation page: 不下載 on a card", () => {
  it("FG-09 the report is marked 不下載, leaves the number, and a second click takes it back", async () => {
    const calls = server();
    renderApp("/curate");
    await screen.findAllByTestId("curate-row");
    await waitFor(() => expect(downloadCount()).toHaveTextContent(/待下載\s*3/));
    expect(rowOf(T.b).getByTestId("download-pending-chip")).toHaveTextContent(TEXT_ZH.pendingChip);
    expect(rowOf(T.free).queryByTestId("skip-download-toggle")).toBeNull();

    await userEvent.click(rowOf(T.b).getByTestId("skip-download-toggle"));
    await waitFor(() => expect(rowOf(T.b).getByTestId("skip-download-toggle")).toHaveAttribute("aria-pressed", "true"));
    expect(putBodies(calls)).toEqual([{ skip_download: true }]);
    expect(calls.find((c) => c.method === "PUT")!.url.pathname).toBe("/api/reports/2/classification");
    await waitFor(() => expect(rowOf(T.b).getByTestId("skip-download-chip")).toHaveTextContent(TEXT_ZH.skipChip));
    expect(rowOf(T.b).queryByTestId("download-pending-chip")).toBeNull();
    await waitFor(() => expect(downloadCount()).toHaveTextContent(/待下載\s*2/));
    // a check next to the control and one success toast
    expect(rowOf(T.b).getByTestId("saved-tick")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByTestId("toast")).toHaveLength(1));
    // the other waiting reports are untouched
    expect(rowOf(T.a).getByTestId("download-pending-chip")).toBeInTheDocument();
    expect(rowOf(T.a).getByTestId("skip-download-toggle")).toHaveAttribute("aria-pressed", "false");

    await userEvent.click(rowOf(T.b).getByTestId("skip-download-toggle"));
    await waitFor(() => expect(rowOf(T.b).getByTestId("skip-download-toggle")).toHaveAttribute("aria-pressed", "false"));
    expect(putBodies(calls)).toEqual([{ skip_download: true }, { skip_download: false }]);
    await waitFor(() => expect(rowOf(T.b).getByTestId("download-pending-chip")).toBeInTheDocument());
    expect(rowOf(T.b).queryByTestId("skip-download-chip")).toBeNull();
    await waitFor(() => expect(downloadCount()).toHaveTextContent(/待下載\s*3/));
  });

  it("FG-09 a refused save shows the reason on the card and changes neither the chip nor the number", async () => {
    const calls = server(true);
    renderApp("/curate");
    await screen.findAllByTestId("curate-row");
    await waitFor(() => expect(downloadCount()).toHaveTextContent(/待下載\s*3/));
    const before = countCalls(calls).length;
    await userEvent.click(rowOf(T.c).getByTestId("skip-download-toggle"));
    expect(await rowOf(T.c).findByRole("alert")).toHaveTextContent(REFUSED);
    expect(rowOf(T.c).getByTestId("skip-download-toggle")).toHaveAttribute("aria-pressed", "false");
    expect(rowOf(T.c).getByTestId("download-pending-chip")).toBeInTheDocument();
    expect(rowOf(T.c).queryByTestId("skip-download-chip")).toBeNull();
    expect(screen.queryAllByTestId("toast")).toEqual([]);
    expect(downloadCount()).toHaveTextContent(/待下載\s*3/);
    expect(countCalls(calls).length).toBe(before); // nothing was saved: the numbers are not read again
  });
});

describe("curation page: English (part C)", () => {
  it("FG-25 the count row says To download N and the cards say To download and Skip download", async () => {
    localStorage.setItem("mir.lang", "en");
    server();
    renderApp("/curate");
    await screen.findAllByTestId("curate-row");
    await waitFor(() => expect(downloadCount()).toHaveTextContent(new RegExp(`^\\s*${TEXT_EN.countDownload}\\s*3\\s*$`)));
    expect(downloadCount().textContent).not.toMatch(CJK);
    expect(rowOf(T.a).getByTestId("download-pending-chip")).toHaveTextContent(new RegExp(`^${TEXT_EN.pendingChip}$`));
    expect(rowOf(T.a).getByTestId("skip-download-toggle")).toHaveTextContent(new RegExp(`^${TEXT_EN.skipToggle}$`));
    await userEvent.click(rowOf(T.a).getByTestId("skip-download-toggle"));
    await waitFor(() => expect(rowOf(T.a).getByTestId("skip-download-chip")).toHaveTextContent(new RegExp(`^${TEXT_EN.skipChip}$`)));
  });
});
