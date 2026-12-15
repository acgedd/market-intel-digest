import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFetch, json } from "../test/fakeFetch";
import { duplicateEn, duplicateZh, pdfFile } from "../test/fullReportCSamples";
import { CJK } from "../test/i18nContract";
import { ApiError, CODE_NETWORK } from "./api";

/**
 * full_report.feature part C: `uploadReportPdf(id, file)` in lib/api.ts sends the client's PDF to the SAME report:
 * POST /api/reports/<id>/report-pdf, multipart with the one part `file`, header `X-MIR-Request: 1`, no hand-set
 * Content-Type. It resolves with the 202 body `{id, report_upload_status}`; a refusal is an ApiError with the
 * server's status, code and reason. For 409 `report_pdf.duplicate` the body carries `report_id` (top level) and the
 * message names that report.
 * Imported at run time so this file compiles before the function exists.
 */

type Upload = (id: number, file: File) => Promise<{ id: number; report_upload_status: string }>;

async function uploadReportPdf(): Promise<Upload> {
  const api = (await import("./api")) as unknown as { uploadReportPdf?: Upload };
  expect(typeof api.uploadReportPdf, "lib/api.ts exports uploadReportPdf").toBe("function");
  return api.uploadReportPdf as Upload;
}

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

const ROUTE = "POST /api/reports/7/report-pdf";
const accepted = () => json(202, { id: 7, report_upload_status: "processing" });

async function refusal(status: number, body: Record<string, unknown>): Promise<ApiError> {
  installFetch({ [ROUTE]: () => json(status, body) });
  const upload = await uploadReportPdf();
  const err = await upload(7, pdfFile()).then(
    () => null,
    (e: unknown) => e,
  );
  expect(err, "the upload is refused").toBeInstanceOf(ApiError);
  return err as ApiError;
}

describe("uploadReportPdf", () => {
  it("FG-10 sends the file as multipart to the report's own address and gives back the 202 answer", async () => {
    const calls = installFetch({ [ROUTE]: accepted });
    const upload = await uploadReportPdf();
    const file = pdfFile("market-report.pdf");
    await expect(upload(7, file)).resolves.toEqual({ id: 7, report_upload_status: "processing" });

    expect(calls).toHaveLength(1);
    expect(calls[0].method).toBe("POST");
    expect(calls[0].url.pathname).toBe("/api/reports/7/report-pdf");
    expect(calls[0].url.search).toBe("");
    const body = calls[0].init.body;
    expect(body).toBeInstanceOf(FormData);
    const form = body as FormData;
    expect([...form.keys()]).toEqual(["file"]); // nothing else: no title, no confirm field, no report id
    expect((form.get("file") as File).name).toBe("market-report.pdf");
    expect((form.get("file") as File).size).toBe(file.size);
    expect(calls[0].init.credentials).toBe("same-origin");
  });

  it("FG-10 the report id is in the address, never a new report", async () => {
    const calls = installFetch({ "POST /api/reports/123456/report-pdf": () => json(202, { id: 123456, report_upload_status: "processing" }) });
    const upload = await uploadReportPdf();
    await expect(upload(123456, pdfFile())).resolves.toEqual({ id: 123456, report_upload_status: "processing" });
    expect(calls.map((c) => `${c.method} ${c.url.pathname}`)).toEqual(["POST /api/reports/123456/report-pdf"]);
  });

  it("FG-24 the upload carries the header of the cross-site check and leaves Content-Type to the browser", async () => {
    const calls = installFetch({ [ROUTE]: accepted });
    const upload = await uploadReportPdf();
    await upload(7, pdfFile());
    const headers = new Headers(calls[0].init.headers);
    expect(headers.get("X-MIR-Request")).toBe("1");
    expect(headers.get("Content-Type")).toBeNull(); // the browser adds multipart/form-data with its boundary
  });

  type Refusal = [number, string, string];
  const isApiError = async (status: number, code: string, detail: string) => {
    const err = await refusal(status, { detail, code });
    expect(err.status).toBe(status);
    expect(err.code).toBe(code);
    expect(err.message).toBe(detail);
  };

  it.each<Refusal>([
    [422, "confidential_filename", "檔名有標示機密（Confidential 或「機密」），已拒絕"],
    [422, "confidential_property", "文件屬性（標題）標示機密，已拒絕"],
  ])("FG-15 a file marked confidential (%i %s): an ApiError with the server's status, code and reason", isApiError);

  it.each<Refusal>([
    [415, "unsupported_type", "只收 PDF"],
    [415, "type_mismatch", "副檔名和檔案內容不符"],
  ])("FG-16 a file that is not a PDF (%i %s): an ApiError with the server's status, code and reason", isApiError);

  it.each<Refusal>([
    [422, "encrypted", "檔案有密碼保護，請先解除密碼再上傳"],
    [422, "too_many_pages", "PDF 超過 300 頁，已拒絕"],
  ])("FG-17 a protected or too long PDF (%i %s): an ApiError with the server's status, code and reason", isApiError);

  it.each<Refusal>([
    [413, "too_large", "檔案超過 75 MB 上限"],
  ])("FG-18 a file that is too large (%i %s): an ApiError with the server's status, code and reason", isApiError);

  it.each<Refusal>([
    [422, "report_pdf.not_full_report", "只有 Full Report 可以上傳完整報告 PDF"],
    [409, "report_pdf.internal_report", "內部購買的報告不能再上傳 PDF"],
  ])("FG-20 a report that cannot take a PDF (%i %s): an ApiError with the server's status, code and reason", isApiError);

  it.each<Refusal>([
    [409, "busy", "上一份還在處理，請稍候"],
  ])("FG-21 another upload still being processed (%i %s): an ApiError with the server's status, code and reason", isApiError);

  it.each<Refusal>([
    [429, "monthly_budget", "本月 AI 花費 US$10.00，已達上限 US$10.00，已停止 AI 呼叫"],
  ])("FG-22 the monthly AI limit (%i %s): an ApiError with the server's status, code and reason", isApiError);

  it("FG-19 a PDF that is already saved for another report: the message names that report", async () => {
    const err = await refusal(409, { detail: "這份 PDF 已經保存在另一篇報告", code: "report_pdf.duplicate", report_id: 12 });
    expect(err.status).toBe(409);
    expect(err.code).toBe("report_pdf.duplicate");
    expect(err.message).toContain(duplicateZh(12));
  });

  it("FG-19 the report named is the one the server sends", async () => {
    const err = await refusal(409, { detail: "這份 PDF 已經保存在另一篇報告", code: "report_pdf.duplicate", report_id: 3456 });
    expect(err.message).toContain(duplicateZh(3456));
    expect(err.message).not.toContain("#12");
  });

  it("FG-25 in English the duplicate message is English and still names the report", async () => {
    localStorage.setItem("mir.lang", "en");
    const err = await refusal(409, { detail: "這份 PDF 已經保存在另一篇報告", code: "report_pdf.duplicate", report_id: 12 });
    expect(err.message).toContain(duplicateEn(12));
    expect(err.message).not.toMatch(CJK);
  });

  it.each([
    [422, "confidential_filename", "檔名有標示機密（Confidential 或「機密」），已拒絕"],
    [422, "report_pdf.not_full_report", "只有 Full Report 可以上傳完整報告 PDF"],
    [409, "report_pdf.internal_report", "內部購買的報告不能再上傳 PDF"],
    [409, "busy", "上一份還在處理，請稍候"],
  ])("FG-25 in English a refusal (%i %s) has an English reason", async (status, code, detail) => {
    localStorage.setItem("mir.lang", "en");
    const err = await refusal(status, { detail, code });
    expect(err.code).toBe(code);
    expect(err.message.trim()).not.toBe("");
    expect(err.message).not.toMatch(CJK);
  });

  it("FG-10 a lost connection is an ApiError without a status (never a silent failure)", async () => {
    installFetch({});
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network down")));
    const upload = await uploadReportPdf();
    const err = await upload(7, pdfFile()).then(
      () => null,
      (e: unknown) => e,
    );
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(0);
    expect((err as ApiError).code).toBe(CODE_NETWORK);
    expect(console.error).toHaveBeenCalled();
  });
});
