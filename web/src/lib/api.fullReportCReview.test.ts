import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFetch, json } from "../test/fakeFetch";
import { pdfFile } from "../test/fullReportCSamples";
import { CJK } from "../test/i18nContract";
import { ApiError, errorMessage, uploadReportPdf } from "./api";
import { en } from "./i18n/en";
import { zh } from "./i18n/zh";
import { REPORT_PDF_TIMEOUT_MS } from "./timeout";
import { UPLOAD_TIMEOUT_MS } from "./uploadLimit";
import { UPLOAD_TIMEOUT_MS as PAGE_UPLOAD_TIMEOUT_MS } from "../pages/UploadPage";

/** Review fixes of full report C in lib/: the shared upload timeout (R1) and the two new refusals (R6, R9). */

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.setItem("mir.lang", "zh-Hant");
});

describe("R1 one upload timeout for both upload routes", () => {
  it("R1 the timeout of an upload lives in lib/uploadLimit and the upload page uses the same one", () => {
    expect(UPLOAD_TIMEOUT_MS).toBe(120_000);
    expect(PAGE_UPLOAD_TIMEOUT_MS).toBe(UPLOAD_TIMEOUT_MS);
  });

  it("R1 the report PDF upload waits as long as the upload page", () => {
    expect(REPORT_PDF_TIMEOUT_MS).toBe(UPLOAD_TIMEOUT_MS);
  });
});

const REFUSALS = [
  ["R6", "report_pdf.excluded", "這篇報告的來源已被排除，不能上傳 PDF"],
  ["R9", "report_pdf.already_done", "這份 PDF 已經是這篇報告的全文，不用再上傳"],
] as const;

describe("R6 R9 the new refusals of the report PDF upload", () => {
  it.each(REFUSALS)("%s %s has a text in both languages", (_id, code) => {
    expect(zh[code].trim()).not.toBe("");
    expect(en[code].trim()).not.toBe("");
    expect(en[code]).not.toMatch(CJK);
  });

  it.each(REFUSALS)("%s %s: the server's own reason in Chinese", (_id, code, detail) => {
    localStorage.setItem("mir.lang", "zh-Hant");
    expect(errorMessage(409, { detail, code })).toBe(detail);
  });

  it.each(REFUSALS)("%s %s: the catalog text in English", (_id, code, detail) => {
    localStorage.setItem("mir.lang", "en");
    expect(errorMessage(409, { detail, code })).toBe(en[code]);
  });

  it.each(REFUSALS)("%s %s reaches the page as an ApiError with its code", async (_id, code, detail) => {
    installFetch({ "POST /api/reports/7/report-pdf": () => json(409, { detail, code }) });
    const err = await uploadReportPdf(7, pdfFile()).then(
      () => null,
      (e: unknown) => e,
    );
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(409);
    expect((err as ApiError).code).toBe(code);
    expect((err as ApiError).message).toBe(detail);
  });
});
