import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LIST_ROUTE, fixedCounts } from "../test/curateFetch";
import { installFetch, json } from "../test/fakeFetch";
import { TEXT_EN, TEXT_ZH } from "../test/fullReportCSamples";
import { CJK } from "../test/i18nContract";
import { curationPage } from "../test/samples";
import { CurateCounts } from "./CurateCounts";

/**
 * full_report.feature part C: the fourth number of the count row, 「待下載 N」 / "To download N", after 已採用
 * (data-testid="count-download"). Its query is the default filters plus `download=pending`, one report per page;
 * clicking it tells the page `download`; it looks and fails like the other three (FG-06, FG-08, FG-25).
 */

const ALL = "/api/curation/reports";

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

const download = () => screen.getByTestId("count-download");
const adopted = () => screen.getByTestId("count-adopted");
const undecided = () => screen.getByTestId("count-undecided");
const isDownload = (url: URL) => url.searchParams.get("download") === "pending";

describe("CurateCounts (待下載)", () => {
  it("FG-06 shows 待下載 3 after 已採用; only the number is bold, nothing is coloured", async () => {
    installFetch({ [LIST_ROUTE]: fixedCounts(14, 21, 5, 3) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(download()).toHaveTextContent(new RegExp(`^\\s*${TEXT_ZH.countDownload}\\s*3\\s*$`)));
    expect(undecided()).toHaveTextContent(/待挑選\s*14/);
    expect(adopted()).toHaveTextContent(/已採用\s*5/);
    expect(Boolean(adopted().compareDocumentPosition(download()) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
    expect(screen.getByRole("button", { name: /待下載\s*3/ })).toBe(download());

    // same look as the other numbers: the same classes on the button, a bold number, plain text
    expect(download().className).toBe(undecided().className);
    const num = within(download()).getByText("3");
    expect(num).toHaveClass("font-semibold", "text-fg", "tabular-nums");
    const text = within(download()).getByText(TEXT_ZH.countDownload);
    expect(text).not.toHaveClass("font-semibold");
    for (const el of [num, text, download()]) {
      expect(el.className, `${el.tagName} ${el.className}`).not.toMatch(/\btext-(sage|sand|danger|warn)\b/);
      expect(el.className).not.toMatch(/\btext-(xs|sm|base|lg|xl|[2-9]xl)\b/);
      expect(el.className).not.toMatch(/\b(border|bg-[a-z]+)\b/);
    }
  });

  it("FG-06 the count is a real button", async () => {
    installFetch({ [LIST_ROUTE]: fixedCounts(14, 21, 5, 3) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(download()).toHaveTextContent("3"));
    expect(download().tagName).toBe("BUTTON");
    expect(download()).toHaveAttribute("type", "button");
  });

  it("FG-06 asks for the number once: the default filters plus download=pending, one report per page", async () => {
    const calls = installFetch({ [LIST_ROUTE]: fixedCounts(14, 21, 5, 3) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(download()).toHaveTextContent("3"));
    await waitFor(() => expect(adopted()).toHaveTextContent("5"));
    const all = calls.filter((c) => c.url.pathname === ALL);
    expect(all).toHaveLength(4); // 待挑選, 本週新增, 已採用, 待下載
    const asked = all.filter((c) => isDownload(c.url)).map((c) => c.url.searchParams);
    expect(asked).toHaveLength(1);
    const q = asked[0];
    expect(q.get("page_size")).toBe("1");
    expect(q.get("page")).toBe("1");
    expect(q.getAll("relevance")).toEqual(["高", "中"]);
    for (const name of ["decision", "topic", "source", "date_field", "date_from", "include_hidden", "library", "content_type", "access"])
      expect(q.has(name), name).toBe(false);
    // the other three never carry the condition
    expect(all.filter((c) => c.url.searchParams.has("download"))).toHaveLength(1);
  });

  it("FG-06 the number is the total the server gives, also 0", async () => {
    installFetch({ [LIST_ROUTE]: fixedCounts(14, 21, 5, 0) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(download()).toHaveTextContent(/待下載\s*0/));
  });

  it("FG-08 clicking 待下載 tells the page download, and nothing else", async () => {
    installFetch({ [LIST_ROUTE]: fixedCounts(14, 21, 5, 3) });
    const onPick = vi.fn();
    render(<CurateCounts refreshKey={0} onPick={onPick} />);
    await waitFor(() => expect(download()).toHaveTextContent("3"));
    await userEvent.click(download());
    expect(onPick).toHaveBeenCalledExactlyOnceWith("download");
  });

  it("FG-06 a failed 待下載 query shows 「—」 (never 0), is logged, and leaves the other numbers alone", async () => {
    installFetch({
      [LIST_ROUTE]: (url) => (isDownload(url) ? json(500, { detail: "x" }) : fixedCounts(14, 21, 5)(url, {})),
    });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(adopted()).toHaveTextContent(/已採用\s*5/));
    await waitFor(() => expect(errorSpy.mock.calls.some((c: unknown[]) => String(c[0]).includes("curate-counts"))).toBe(true));
    expect(download()).toHaveTextContent(new RegExp(`^\\s*${TEXT_ZH.countDownload}\\s*—\\s*$`));
    expect(download()).not.toHaveTextContent(/\b0\b/);
    expect(undecided()).toHaveTextContent(/待挑選\s*14/);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("FG-06 while the number is still loading there is no 0", async () => {
    let release: (r: Response) => void = () => {};
    installFetch({
      [LIST_ROUTE]: (url) => (isDownload(url) ? new Promise<Response>((resolve) => (release = resolve)) : fixedCounts(14, 21, 5)(url, {})),
    });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(adopted()).toHaveTextContent("5"));
    expect(download()).toHaveTextContent("—");
    expect(download()).not.toHaveTextContent(/\b0\b/);
    release(json(200, curationPage([], 3)));
    await waitFor(() => expect(download()).toHaveTextContent(/待下載\s*3/));
  });

  it("FG-09 a new refreshKey reads the number again (after 不下載 it is one lower)", async () => {
    let waiting = 3;
    installFetch({ [LIST_ROUTE]: (url) => fixedCounts(14, 21, 5, waiting)(url, {}) });
    const view = render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(download()).toHaveTextContent(/待下載\s*3/));
    waiting = 2;
    view.rerender(<CurateCounts refreshKey={1} onPick={() => {}} />);
    await waitFor(() => expect(download()).toHaveTextContent(/待下載\s*2/));
  });

  it("FG-25 in English the count says To download N", async () => {
    localStorage.setItem("mir.lang", "en");
    installFetch({ [LIST_ROUTE]: fixedCounts(14, 21, 5, 3) });
    render(<CurateCounts refreshKey={0} onPick={() => {}} />);
    await waitFor(() => expect(download()).toHaveTextContent(new RegExp(`^\\s*${TEXT_EN.countDownload}\\s*3\\s*$`)));
    expect(download().textContent).not.toMatch(CJK);
  });
});
