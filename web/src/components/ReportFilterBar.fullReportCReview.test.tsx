import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DEFAULT_CURATE_FILTERS } from "../lib/curateFilters";
import { en } from "../lib/i18n/en";
import { zh } from "../lib/i18n/zh";
import { LIST_ROUTE, fixedCounts, installCurateFetch, listCalls } from "../test/curateFetch";
import { ME, json } from "../test/fakeFetch";
import { fgItem } from "../test/fullReportCSamples";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curationPage } from "../test/samples";
import { ReportFilterBar } from "./ReportFilterBar";

/**
 * R7 (review of full report C): after 待下載 in the count row is clicked (FG-08) the list is filtered by
 * `download=pending`. The filter bar shows that filter as a select of its own, so it can be seen and taken away.
 */

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

function renderBar(download: "pending" | null, curate = true) {
  const onChange = vi.fn();
  render(
    <ReportFilterBar
      filters={{ ...DEFAULT_CURATE_FILTERS, download }}
      options={OPTIONS}
      warning={null}
      onChange={onChange}
      onClear={vi.fn()}
      curate={curate}
    />,
  );
  return onChange;
}

const downloadSelect = () => screen.getByRole("combobox", { name: zh["curate.filter_download"] });

describe("R7 the download filter in the filter bar", () => {
  it("R7 shows 待下載 while the list is filtered by it", () => {
    renderBar("pending");
    expect(downloadSelect()).toHaveValue("pending");
    expect(screen.getByRole("option", { name: zh["curate.download_pending"] })).toBeInTheDocument();
  });

  it("R7 choosing 全部 takes the filter away", async () => {
    const onChange = renderBar("pending");
    await userEvent.selectOptions(downloadSelect(), "");
    expect(onChange).toHaveBeenCalledWith({ download: null });
  });

  it("R7 it can be chosen too", async () => {
    const onChange = renderBar(null);
    expect(downloadSelect()).toHaveValue("");
    await userEvent.selectOptions(downloadSelect(), "pending");
    expect(onChange).toHaveBeenCalledWith({ download: "pending" });
  });

  it("R7 the bar without curate has no download filter", () => {
    renderBar("pending", false);
    expect(screen.queryByRole("combobox", { name: zh["curate.filter_download"] })).toBeNull();
  });

  it("R7 the label and the option are in English too", () => {
    localStorage.setItem("mir.lang", "en");
    try {
      renderBar("pending");
      expect(screen.getByRole("combobox", { name: en["curate.filter_download"] })).toHaveValue("pending");
    } finally {
      localStorage.setItem("mir.lang", "zh-Hant");
    }
  });

  it("R7 on the curation page the filter from the address is shown and can be taken away", async () => {
    localStorage.setItem("mir.lang", "zh-Hant");
    const calls = installCurateFetch(
      {
        "GET /api/auth/me": () => json(200, ME),
        "GET /api/reports/filters": () => json(200, OPTIONS),
        [LIST_ROUTE]: () => json(200, curationPage([fgItem(1, "pending", { title: "Waiting report" })])),
      },
      fixedCounts(14, 21, 5),
    );
    renderApp("/curate?download=pending");
    await screen.findByRole("link", { name: "Waiting report" });
    expect(downloadSelect()).toHaveValue("pending");
    await userEvent.selectOptions(downloadSelect(), "");
    await waitFor(() => expect(screen.getByTestId("where")).not.toHaveTextContent("download"));
    await waitFor(() => expect(listCalls(calls).at(-1)?.url.searchParams.get("download")).toBeNull());
  });
});
