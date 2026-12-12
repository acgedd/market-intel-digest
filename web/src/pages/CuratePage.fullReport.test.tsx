import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installCurateFetch, listCalls } from "../test/curateFetch";
import { ME, json, type FakeCall } from "../test/fakeFetch";
import { frItem } from "../test/fullReportSamples";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curationPage } from "../test/samples";

/**
 * full_report.feature on the curation page: the filter is in the address and in the request (FR-07, FR-09), the
 * cards keep the order the server gives them (FR-08: Full Reports first), a report without a type shows no chip (FR-06).
 */

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

function setup(items = [frItem(1, "full_report"), frItem(2, "news")]): FakeCall[] {
  return installCurateFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": () => json(200, curationPage(items)),
  });
}

const where = () => screen.getByTestId("where");
const filterBar = () => within(screen.getByRole("group", { name: "篩選" }));

describe("curation page: type and access filters", () => {
  it("FR-07 a type in the address is sent to the server and shown in the filter, so a reload keeps it", async () => {
    const calls = setup();
    renderApp("/curate?content_type=full_report");
    await screen.findAllByTestId("curate-row");
    expect(listCalls(calls)[0].url.searchParams.get("content_type")).toBe("full_report");
    expect(filterBar().getByLabelText("類型")).toHaveValue("full_report");
  });

  it("FR-07 choosing a type puts it in the address, asks the server again and starts at page 1", async () => {
    const calls = setup();
    renderApp("/curate?page=3");
    await screen.findAllByTestId("curate-row");
    await userEvent.selectOptions(filterBar().getByLabelText("類型"), "full_report");
    await waitFor(() => expect(where()).toHaveTextContent("content_type=full_report"));
    expect(where()).not.toHaveTextContent("page=");
    await waitFor(() => expect(listCalls(calls).at(-1)!.url.searchParams.get("content_type")).toBe("full_report"));
    expect(listCalls(calls).at(-1)!.url.searchParams.get("page")).toBe("1");
    // 全部 takes it out of the address again
    await userEvent.selectOptions(filterBar().getByLabelText("類型"), "");
    await waitFor(() => expect(where()).not.toHaveTextContent("content_type"));
  });

  it("FR-07 a type that is not in the list in the address is ignored: nothing is sent", async () => {
    const calls = setup();
    renderApp("/curate?content_type=Webinar");
    await screen.findAllByTestId("curate-row");
    expect(listCalls(calls)[0].url.searchParams.has("content_type")).toBe(false);
    expect(filterBar().getByLabelText("類型")).toHaveValue("");
  });

  it("FR-09 an access in the address is sent to the server and shown; choosing one changes the address", async () => {
    const calls = setup();
    renderApp("/curate?access=form_required");
    await screen.findAllByTestId("curate-row");
    expect(listCalls(calls)[0].url.searchParams.get("access")).toBe("form_required");
    expect(filterBar().getByLabelText("取得方式")).toHaveValue("form_required");
    await userEvent.selectOptions(filterBar().getByLabelText("取得方式"), "paid");
    await waitFor(() => expect(where()).toHaveTextContent("access=paid"));
    await waitFor(() => expect(listCalls(calls).at(-1)!.url.searchParams.get("access")).toBe("paid"));
  });

  it("FR-08 the cards are shown in the order of the server (Full Report first, then newest first)", async () => {
    setup([frItem(3, "full_report", null, { title: "甲報告" }), frItem(1, "full_report", null, { title: "乙報告" }), frItem(2, "news", null, { title: "丙新聞" })]);
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    expect(rows.map((r) => within(r).getByRole("link").textContent)).toEqual(["甲報告", "乙報告", "丙新聞"]);
  });

  it("FR-06 a report from before the change shows no type chip in the list", async () => {
    setup([frItem(1, null), frItem(2, "news")]);
    renderApp("/curate");
    const rows = await screen.findAllByTestId("curate-row");
    expect(within(rows[0]).queryByTestId("content-type-chip")).toBeNull();
    expect(within(rows[1]).getByTestId("content-type-chip")).toHaveTextContent("News");
  });
});
