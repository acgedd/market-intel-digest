import { describe, expect, it } from "vitest";

/**
 * full_report.feature FP-23: the address of a saved PDF. `reportPdfUrl(id, download?)` in lib/api.ts gives
 * `/api/reports/<id>/pdf` (shown in the browser) or `/api/reports/<id>/pdf?download=1` (saved as a file).
 * Imported at run time so this file compiles before the function exists.
 */

type PdfUrl = (id: number, download?: boolean) => string;

async function reportPdfUrl(): Promise<PdfUrl> {
  const api = (await import("./api")) as unknown as { reportPdfUrl?: PdfUrl };
  expect(typeof api.reportPdfUrl, "lib/api.ts exports reportPdfUrl").toBe("function");
  return api.reportPdfUrl as PdfUrl;
}

describe("reportPdfUrl", () => {
  it("FP-23 without a second argument it is the address that shows the PDF", async () => {
    const url = await reportPdfUrl();
    expect(url(7)).toBe("/api/reports/7/pdf");
    expect(url(7, false)).toBe("/api/reports/7/pdf");
    expect(url(123456)).toBe("/api/reports/123456/pdf");
  });

  it("FP-23 with download it is the address that saves the PDF", async () => {
    const url = await reportPdfUrl();
    expect(url(7, true)).toBe("/api/reports/7/pdf?download=1");
    expect(url(123456, true)).toBe("/api/reports/123456/pdf?download=1");
  });
});
