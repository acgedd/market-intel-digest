import { screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json } from "../test/fakeFetch";
import { DOWNLOAD_ERROR, FAILED_DOWNLOAD, PDF_URL, SAVED_PDF, fpCuration, fpDetail } from "../test/fullReportBSamples";
import { CJK } from "../test/i18nContract";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curationItem, curationPage } from "../test/samples";
import { ALERT_WARN, BTN, LINK } from "../lib/ui";

/**
 * full_report.feature part B, the report detail page.
 *   detail-summary-source  what the summary was written from (全文 / 僅網頁介紹 / 全文前 N 字), only when
 *                          `summary_source` is not null
 *   report-pdf             the block of a saved PDF (heading, page count, pdf-open, pdf-download), only when `has_pdf`
 *   access-evidence        why the access has its value, for a Full Report that has one
 *   report-error           the reason the full report could not be got or read, in the warning style
 */

const TITLE = "Market Report";
const ID = 7;

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

async function open(change: Record<string, unknown>, lang: "zh-Hant" | "en" = "zh-Hant") {
  localStorage.setItem("mir.lang", lang);
  const report = fpDetail(ID, { title: TITLE, ...change }) as unknown as Record<string, unknown>;
  installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": () => json(200, curationPage([curationItem(ID)])),
    [`GET /api/reports/${ID}/curation`]: () =>
      json(200, {
        curation: fpCuration(ID, report.content_type as string | null, (report.report_access as string | null) ?? "unknown"),
        history: [],
      }),
    [`GET /api/reports/${ID}`]: () => json(200, report),
  });
  renderApp(`/reports/${ID}`);
  await screen.findByRole("heading", { name: TITLE });
}

const classes = (group: string) => group.split(" ");
/** A neutral button or a link from lib/ui.ts (no colour of its own). */
const usesSharedStyle = (el: HTMLElement) => [BTN, LINK].some((group) => classes(group).every((c) => el.classList.contains(c)));

describe("report detail page: summary source", () => {
  it("FP-17 a Full Report summarized from its PDF says 全文", async () => {
    await open(SAVED_PDF);
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^全文$/);
  });

  it("FP-17 the reason of the access value is shown for a Full Report", async () => {
    await open(SAVED_PDF);
    expect(screen.getByTestId("access-evidence")).toHaveTextContent(`下載成功：${PDF_URL}`);
    expect(screen.getByTestId("detail-report-access")).toHaveTextContent("免費下載");
  });

  it("FP-18 a Full Report summarized from the web page says 僅網頁介紹", async () => {
    await open({ summary_source: "web_intro", summary_basis: "full_text" });
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^僅網頁介紹$/);
    expect(screen.queryByTestId("report-pdf")).toBeNull();
  });

  it.each(["news", "short_article"] as const)("FP-18 a %s report has no summary source label, no PDF block and no evidence", async (kind) => {
    await open({ content_type: kind, report_access: null, summary_source: null, access_evidence: "不是完整報告的判斷依據" });
    expect(screen.queryByTestId("detail-summary-source")).toBeNull();
    expect(screen.queryByTestId("report-pdf")).toBeNull();
    expect(screen.queryByTestId("access-evidence")).toBeNull();
    expect(screen.queryByTestId("report-error")).toBeNull();
  });

  it("FP-18 a Full Report without an evidence text has no evidence line", async () => {
    await open({ summary_source: "web_intro", access_evidence: null });
    expect(screen.queryByTestId("access-evidence")).toBeNull();
  });

  it("FP-20 a summary written from a cut text says 全文前 N 字 with thousands separators", async () => {
    await open({ ...SAVED_PDF, report_text_cut: true, report_text_used_chars: 300000 });
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^全文前 300,000 字$/);
  });

  it("FP-20 the number is the one the server sends, not a fixed 300,000", async () => {
    await open({ ...SAVED_PDF, report_text_cut: true, report_text_used_chars: 1234567 });
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^全文前 1,234,567 字$/);
  });

  it("FP-20 a text that was not cut says 全文 only, whatever its length", async () => {
    await open({ ...SAVED_PDF, report_text_cut: false, report_text_used_chars: 299999 });
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^全文$/);
  });

  it("FP-22 a Full Report with a saved PDF and no summary yet has no label: nothing says 全文", async () => {
    await open({ ...SAVED_PDF, summary_source: null, summary: null, summary_basis: null, summary_pending: true, report_text_used_chars: null });
    expect(screen.queryByTestId("detail-summary-source")).toBeNull();
  });
});

describe("report detail page: saved PDF", () => {
  it("FP-23 a saved PDF has a block with the heading, the page count and the two links", async () => {
    await open(SAVED_PDF);
    const block = screen.getByTestId("report-pdf");
    expect(within(block).getByRole("heading", { name: "完整報告 PDF" })).toBeInTheDocument();
    expect(block).toHaveTextContent("12 頁");

    const openLink = within(block).getByTestId("pdf-open");
    expect(openLink.tagName).toBe("A");
    expect(openLink).toHaveTextContent(/^新分頁開啟$/);
    expect(openLink.getAttribute("href")).toBe(`/api/reports/${ID}/pdf`);
    expect(openLink).toHaveAttribute("target", "_blank");
    expect(openLink.getAttribute("rel") ?? "").toContain("noopener");
    expect(openLink).not.toHaveAttribute("download");

    const download = within(block).getByTestId("pdf-download");
    expect(download.tagName).toBe("A");
    expect(download).toHaveTextContent(/^下載$/);
    expect(download.getAttribute("href")).toBe(`/api/reports/${ID}/pdf?download=1`);
    expect(download).toHaveAttribute("download");
  });

  it("FP-23 both links use a shared neutral style of lib/ui.ts", async () => {
    await open(SAVED_PDF);
    expect(usesSharedStyle(screen.getByTestId("pdf-open"))).toBe(true);
    expect(usesSharedStyle(screen.getByTestId("pdf-download"))).toBe(true);
  });

  it("FP-23 the page count follows the report", async () => {
    await open({ ...SAVED_PDF, pdf_pages: 248 });
    expect(screen.getByTestId("report-pdf")).toHaveTextContent("248 頁");
  });

  it("FP-23 a report without a saved PDF has no block and no links", async () => {
    await open({ summary_source: "web_intro" });
    expect(screen.queryByTestId("report-pdf")).toBeNull();
    expect(screen.queryByTestId("pdf-open")).toBeNull();
    expect(screen.queryByTestId("pdf-download")).toBeNull();
  });

  it("FP-23 the links never point at the address the PDF came from", async () => {
    await open(SAVED_PDF);
    for (const id of ["pdf-open", "pdf-download"]) {
      expect(screen.getByTestId(id).getAttribute("href")).toMatch(/^\/api\/reports\/7\/pdf/);
    }
  });
});

describe("report detail page: the full report could not be got or read", () => {
  it("FP-19 a failed download shows 取得失敗 and the reason in the warning style", async () => {
    await open(FAILED_DOWNLOAD);
    const alert = screen.getByTestId("report-error");
    expect(alert).toHaveTextContent(`取得失敗：${DOWNLOAD_ERROR}`);
    expect(alert).toHaveClass(...classes(ALERT_WARN));
    expect(screen.getByTestId("detail-report-access")).toHaveTextContent("取得失敗");
    expect(screen.getByTestId("access-evidence")).toHaveTextContent("取得失敗：HTTP 404");
  });

  it("FP-19 the original link is still on the page when the download failed", async () => {
    await open(FAILED_DOWNLOAD);
    const url = `https://example.com/${ID}`;
    const link = screen.getByRole("link", { name: url });
    expect(link).toHaveAttribute("href", url);
  });

  it("FP-19 a failed download says 僅網頁介紹, not 全文, and has no PDF block", async () => {
    await open(FAILED_DOWNLOAD);
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^僅網頁介紹$/);
    expect(screen.queryByTestId("report-pdf")).toBeNull();
    expect(screen.queryByTestId("pdf-open")).toBeNull();
  });

  it("FP-19 a report without an error has no error line", async () => {
    await open(SAVED_PDF);
    expect(screen.queryByTestId("report-error")).toBeNull();
  });

  it("FP-21 a PDF that was not read (too costly): 僅網頁介紹, the reason, and the PDF can still be opened", async () => {
    const reason = "預估費用 US$0.62 超過單份上限 US$0.50，沒有讀全文";
    await open({ ...SAVED_PDF, summary_source: "web_intro", summary_basis: "full_text", report_error: reason, report_text_used_chars: null });
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^僅網頁介紹$/);
    const alert = screen.getByTestId("report-error");
    expect(alert).toHaveTextContent(reason);
    expect(alert).toHaveClass(...classes(ALERT_WARN));
    expect(alert.textContent).toBe(reason); // the PDF is there: the reason alone, not 取得失敗
    const block = screen.getByTestId("report-pdf");
    expect(within(block).getByTestId("pdf-open").getAttribute("href")).toBe(`/api/reports/${ID}/pdf`);
    expect(within(block).getByTestId("pdf-download").getAttribute("href")).toBe(`/api/reports/${ID}/pdf?download=1`);
  });
});

describe("report detail page: English (part B)", () => {
  it("FP-30 the summary source says Full text or Web intro only", async () => {
    await open({ ...SAVED_PDF, access_evidence: null }, "en");
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^Full text$/);
  });

  it("FP-30 a summary from the web page says Web intro only", async () => {
    await open({ summary_source: "web_intro" }, "en");
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^Web intro only$/);
  });

  it("FP-30 a cut text says First N characters of the full text", async () => {
    await open({ ...SAVED_PDF, access_evidence: null, report_text_cut: true, report_text_used_chars: 300000 }, "en");
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^First 300,000 characters of the full text$/);
  });

  it("FP-30 the PDF block says Full report PDF, the page count, Open in new tab and Download", async () => {
    await open({ ...SAVED_PDF, access_evidence: null }, "en");
    const block = screen.getByTestId("report-pdf");
    expect(within(block).getByRole("heading", { name: "Full report PDF" })).toBeInTheDocument();
    expect(block).toHaveTextContent("12 pages");
    expect(within(block).getByTestId("pdf-open")).toHaveTextContent(/^Open in new tab$/);
    expect(within(block).getByTestId("pdf-download")).toHaveTextContent(/^Download$/);
    expect(block.textContent).not.toMatch(CJK);
  });

  it("FP-30 the error line says Could not get the full report", async () => {
    await open({ ...FAILED_DOWNLOAD, access_evidence: null, report_error: "HTTP 404: file not found" }, "en");
    const alert = screen.getByTestId("report-error");
    expect(alert).toHaveTextContent("Could not get the full report: HTTP 404: file not found");
    expect(alert.textContent).not.toMatch(CJK);
    expect(screen.getByTestId("detail-summary-source").textContent).not.toMatch(CJK);
  });

  it("FP-30 the reasons the server stores in Chinese are in English on the English page (URL and AI reason kept)", async () => {
    await open(
      {
        ...FAILED_DOWNLOAD,
        access_evidence: "取得失敗：PDF 與報告不符：https://a.example/r.pdf（這是產品型錄）",
        report_error: "PDF 與報告不符：https://a.example/r.pdf（這是產品型錄）；逾時（8 秒）：https://b.example/b",
      },
      "en",
    );
    expect(screen.getByTestId("report-error").textContent).toBe(
      "Could not get the full report: The PDF does not match the report: https://a.example/r.pdf (這是產品型錄); Timed out (8 s): https://b.example/b",
    );
    expect(screen.getByTestId("access-evidence").textContent).toBe(
      "Download failed: The PDF does not match the report: https://a.example/r.pdf (這是產品型錄)",
    );
  });

  it("FP-30 the same reasons stay as stored on the Chinese page", async () => {
    const stored = "PDF 與報告不符：https://a.example/r.pdf（這是產品型錄）";
    await open({ ...FAILED_DOWNLOAD, access_evidence: `取得失敗：${stored}`, report_error: stored });
    expect(screen.getByTestId("report-error").textContent).toBe(`取得失敗：${stored}`);
    expect(screen.getByTestId("access-evidence").textContent).toBe(`取得失敗：${stored}`);
  });

  it("FP-30 with a saved PDF the error line is the reason alone", async () => {
    await open({ ...SAVED_PDF, access_evidence: null, summary_source: "web_intro", report_error: "Not read: too long" }, "en");
    const alert = screen.getByTestId("report-error");
    expect(alert.textContent).toBe("Not read: too long");
    expect(alert).toHaveClass(...classes(ALERT_WARN));
  });
});
