/**
 * s20: the report detail page of an uploaded (内部購買) report. Scenario ids U-xx from docs/features/s20_upload.feature.
 * The new fields (source_type, license_scope, sharepoint_url) are not in lib/types.ts yet, so the fixtures are built
 * with a cast; the implementation adds the fields to ReportDetail.
 */
import { screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReportDetail } from "../lib/types";
import { ME, installFetch, json, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curation, curationItem, curationPage, detail } from "../test/samples";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

const LICENSE = "僅限公司內部閱讀，不得轉寄給外部";
const HASH_URL = "upload://3f5a9c1e7b2d4a6f8c0e1d3b5a7c9e2f4b6d8a0c1e3f5a7b9c2d4e6f8a0b1c3d";

function uploadDetail(id: number, extra: Record<string, unknown>): ReportDetail {
  return {
    ...detail(id, { title: "2027 工業乙太網路市場報告", url: HASH_URL, source_domain: "", library: "Internal Insight" }),
    source_type: "upload",
    license_scope: LICENSE,
    sharepoint_url: null,
    ...extra,
  } as unknown as ReportDetail;
}

function setup(handler: FakeHandler) {
  return installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": () => json(200, curationPage([curationItem(7, { title: "上一頁" })])),
    "GET /api/reports/7/curation": () =>
      json(200, { curation: curation(7, { internal_only: true, library: { value: "Internal Insight", auto: "Internal Insight", user: null } }), history: [] }),
    "GET /api/reports/7": handler,
  });
}

const rowOf = (label: string) => {
  const row = screen.getByText(label, { selector: "dt" }).parentElement;
  if (!row) throw new Error(`no row for ${label}`);
  return row;
};

describe("ReportDetailPage for an upload", () => {
  it("U-03 without a SharePoint link: 來源類型 內部購買, the license scope, and 內部購買（無公開連結） where the link goes", async () => {
    setup(() => json(200, uploadDetail(7, { sharepoint_url: null })));
    renderApp("/reports/7");
    expect(await screen.findByRole("heading", { name: "2027 工業乙太網路市場報告" })).toBeInTheDocument();

    expect(within(rowOf("來源類型")).getByText("內部購買")).toBeInTheDocument();
    expect(within(rowOf("授權範圍")).getByText(LICENSE)).toBeInTheDocument();
    const linkRow = rowOf("原文連結");
    expect(linkRow).toHaveTextContent("內部購買（無公開連結）");
    expect(within(linkRow).queryByRole("link")).toBeNull();
    // the internal upload:// address is never shown or linked
    expect(screen.queryByText(HASH_URL)).toBeNull();
    expect(screen.queryByRole("link", { name: /upload:\/\// })).toBeNull();
  });

  it("U-04 with a SharePoint link: the 原文連結 is that link, in a new tab", async () => {
    const url = "https://contoso.sharepoint.com/sites/research/2027-report.pdf";
    setup(() => json(200, uploadDetail(7, { sharepoint_url: url })));
    renderApp("/reports/7");
    await screen.findByRole("heading", { name: "2027 工業乙太網路市場報告" });

    const link = within(rowOf("原文連結")).getByRole("link");
    expect(link).toHaveAttribute("href", url);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(rowOf("原文連結")).not.toHaveTextContent("內部購買（無公開連結）");
    expect(within(rowOf("來源類型")).getByText("內部購買")).toBeInTheDocument();
  });

  it("U-04 a javascript: value in sharepoint_url (bad data) is never made a link", async () => {
    setup(() => json(200, uploadDetail(7, { sharepoint_url: "javascript:alert(1)" })));
    renderApp("/reports/7");
    await screen.findByRole("heading", { name: "2027 工業乙太網路市場報告" });
    expect(within(rowOf("原文連結")).queryByRole("link")).toBeNull();
  });

  it("U-03 an ordinary (collected) report has no 來源類型 or 授權範圍 row and keeps its link", async () => {
    setup(() => json(200, detail(7, { title: "一般報告", url: "https://example.com/7" })));
    renderApp("/reports/7");
    await screen.findByRole("heading", { name: "一般報告" });
    expect(screen.queryByText("來源類型", { selector: "dt" })).toBeNull();
    expect(screen.queryByText("授權範圍", { selector: "dt" })).toBeNull();
    expect(within(rowOf("原文連結")).getByRole("link", { name: "https://example.com/7" })).toBeInTheDocument();
  });
});

describe("omit-wording: omitted source sentences on the detail page", () => {
  // the API now chooses the text per report (see tests/test_api.py); the page shows it as it is
  const GENERIC = "對照省略：請看原文連結";
  const SHAREPOINT_TEXT = "對照省略：請看 SharePoint 上的原檔";
  const NO_PUBLIC_TEXT = "對照省略：內部購買報告，沒有公開原文";
  const evidence = (omitted_reason: string | null) => {
    const base = detail(7).number_evidence[0];
    return [{ ...base, number: "99", source_sentence: null, ai_quote: null, found: true, omitted: true, omitted_reason }];
  };
  const omittedCell = async () => {
    const table = await screen.findByTestId("number-evidence");
    return within(table).getAllByTestId("evidence-row")[0].querySelectorAll("td")[3];
  };

  it.each<[string, string]>([
    ["SharePoint reason", SHAREPOINT_TEXT],
    ["no-public-original reason", NO_PUBLIC_TEXT],
    ["any other reason", "對照省略：另一個原因"],
  ])("omit-wording the API's reason is shown verbatim for an upload (%s)", async (_name, reason) => {
    setup(() => json(200, uploadDetail(7, { sharepoint_url: null, number_evidence: evidence(reason) })));
    renderApp("/reports/7");
    const cell = await omittedCell();
    expect(cell.textContent).toBe(reason);
    expect(cell.querySelector("span")).toHaveClass("text-fg-sub");
  });

  it("omit-wording the API's reason wins over the page's own fallback (a SharePoint link is present, the API says otherwise)", async () => {
    setup(() =>
      json(200, uploadDetail(7, { sharepoint_url: "https://contoso.sharepoint.com/sites/r/a.pdf", number_evidence: evidence(GENERIC) })),
    );
    renderApp("/reports/7");
    expect((await omittedCell()).textContent).toBe(GENERIC);
  });

  it("omit-wording no reason + upload with a SharePoint link: fallback says to look at the original on SharePoint", async () => {
    setup(() =>
      json(200, uploadDetail(7, { sharepoint_url: "https://contoso.sharepoint.com/sites/r/a.pdf", number_evidence: evidence(null) })),
    );
    renderApp("/reports/7");
    const cell = await omittedCell();
    expect(cell.textContent).toBe(SHAREPOINT_TEXT);
    expect(cell.querySelector("span")).toHaveClass("text-fg-sub");
  });

  it("omit-wording no reason + upload without a SharePoint link: fallback says there is no public original", async () => {
    setup(() => json(200, uploadDetail(7, { sharepoint_url: null, number_evidence: evidence(null) })));
    renderApp("/reports/7");
    expect((await omittedCell()).textContent).toBe(NO_PUBLIC_TEXT);
  });

  it("omit-wording no reason + an unsafe SharePoint value counts as no link", async () => {
    setup(() => json(200, uploadDetail(7, { sharepoint_url: "javascript:alert(1)", number_evidence: evidence(null) })));
    renderApp("/reports/7");
    expect((await omittedCell()).textContent).toBe(NO_PUBLIC_TEXT);
  });

  it("omit-wording no reason + a collected report: fallback is 對照省略：請看原文連結", async () => {
    setup(() => json(200, detail(7, { title: "一般報告", url: "https://example.com/7", number_evidence: evidence(null) })));
    renderApp("/reports/7");
    expect((await omittedCell()).textContent).toBe(GENERIC);
  });
});
