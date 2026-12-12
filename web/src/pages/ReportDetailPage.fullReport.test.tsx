import { screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json } from "../test/fakeFetch";
import { frCuration } from "../test/fullReportSamples";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curationItem, curationPage, detail } from "../test/samples";

/** full_report.feature, the report detail page shows the type and the access (FR-10). Test ids: detail-content-type, detail-report-access. */

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

function setup(extra: Record<string, unknown>) {
  installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": () => json(200, curationPage([curationItem(1)])),
    "GET /api/reports/1/curation": () => json(200, { curation: frCuration(1), history: [] }),
    "GET /api/reports/1": () => json(200, detail(1, { title: "市場報告", ...extra } as never)),
  });
}

describe("report detail page: type and access", () => {
  it("FR-10 a Full Report shows its type and its access", async () => {
    setup({ content_type: "full_report", report_access: "form_required" });
    renderApp("/reports/1");
    await screen.findByRole("heading", { name: "市場報告" });
    expect(screen.getByTestId("detail-content-type")).toHaveTextContent("Full Report");
    expect(screen.getByTestId("detail-report-access")).toHaveTextContent("需提供個人資料");
  });

  it("FR-10 a Full Report whose access was never checked shows 未確認", async () => {
    setup({ content_type: "full_report", report_access: "unknown" });
    renderApp("/reports/1");
    await screen.findByRole("heading", { name: "市場報告" });
    expect(screen.getByTestId("detail-report-access")).toHaveTextContent("未確認");
  });

  it("FR-10 a News report shows its type and no access", async () => {
    setup({ content_type: "news", report_access: null });
    renderApp("/reports/1");
    await screen.findByRole("heading", { name: "市場報告" });
    expect(screen.getByTestId("detail-content-type")).toHaveTextContent("News");
    expect(screen.queryByTestId("detail-report-access")).toBeNull();
  });

  it("FR-06 a report without a type shows no type and no access row with a value", async () => {
    setup({ content_type: null, report_access: null });
    renderApp("/reports/1");
    await screen.findByRole("heading", { name: "市場報告" });
    expect(screen.queryByTestId("detail-report-access")).toBeNull();
    const type = screen.queryByTestId("detail-content-type");
    if (type) expect(type.textContent).not.toMatch(/Full Report|News|Short Article/);
  });

  it("FR-19 in English the detail page says Personal data required", async () => {
    localStorage.setItem("mir.lang", "en");
    setup({ content_type: "full_report", report_access: "form_required" });
    renderApp("/reports/1");
    await screen.findByRole("heading", { name: "市場報告" });
    expect(screen.getByTestId("detail-content-type")).toHaveTextContent("Full Report");
    expect(screen.getByTestId("detail-report-access")).toHaveTextContent("Personal data required");
  });
});
