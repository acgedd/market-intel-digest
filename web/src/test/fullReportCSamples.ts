import type { Curation, CurationListItem, ReportDetail } from "../lib/types";
import { json, type FakeHandler } from "./fakeFetch";
import { fpCuration, fpDetail, fpItem } from "./fullReportBSamples";

/**
 * Sample data of full_report.feature part C (FG-xx): a report that asks for personal data. The client downloads the
 * PDF by hand and uploads it to the same report.
 * New fields of the API: list items and the detail have `download_pending`, `skip_download` and
 * `report_upload_status`; the detail also has `form_page_url`, `form_fields`, `form_signals`, `report_upload_error`
 * and `registration_obtained`; the curation state has `skip_download`.
 * Written as plain objects so these tests run before the application types know the fields.
 */

export type UploadStatus = "processing" | "done" | "failed" | null;

export const FORM_PAGE_URL = "https://example.com/reports/market-report";
export const FORM_FIELDS = ["First Name", "Email", "Company"];

export const TEXT_ZH = {
  countDownload: "待下載",
  pendingChip: "待下載",
  skipChip: "不下載",
  skipToggle: "不下載",
  notice: "這份報告要填個人資料才能取得。系統不會代填或送出表單。",
  formPage: "申請頁",
  fieldsNone: "無法辨識要求填寫的欄位",
  uploadTitle: "上傳完整報告 PDF",
  uploadSubmit: "上傳",
  processing: "處理中…",
  registration: "註冊取得",
  notPdf: "只能上傳 PDF 檔",
} as const;

export const TEXT_EN = {
  countDownload: "To download",
  pendingChip: "To download",
  skipChip: "Skipped",
  skipToggle: "Skip download",
  notice: "This report asks for personal data. The system never fills in or sends the form.",
  formPage: "Application page",
  fieldsNone: "Could not recognize the requested fields",
  uploadTitle: "Upload the full report PDF",
  uploadSubmit: "Upload",
  processing: "Processing…",
  registration: "Obtained by registration",
  notPdf: "Only PDF files can be uploaded.",
} as const;

/** 要求填寫：A、B、C */
export const fieldsZh = (fields: string[]) => `要求填寫：${fields.join("、")}`;
/** Asks for: A, B, C */
export const fieldsEn = (fields: string[]) => `Asks for: ${fields.join(", ")}`;
/** The text of a refused upload whose PDF is already saved for another report. */
export const duplicateZh = (id: number) => `這份 PDF 已經在報告 #${id}`;
export const duplicateEn = (id: number) => `This PDF is already saved for report #${id}`;

/** The saved curation state of a Full Report with the given access, plus `skip_download`. */
export function fgCuration(id: number, skip: boolean | undefined = false, access: string | null = "form_required", kind: string | null = "full_report"): Curation {
  const state = { ...fpCuration(id, kind, access) } as unknown as Record<string, unknown>;
  if (skip !== undefined) state.skip_download = skip;
  return state as unknown as Curation;
}

/** A fake server that keeps the curation state of one report: a saved 不下載 is in every later GET, as on the real one. */
export function curationServer(initial: Curation): { get: FakeHandler; put: FakeHandler } {
  let state = initial;
  return {
    get: () => json(200, { curation: state, history: [] }),
    put: (_url, init) => {
      state = { ...state, ...(JSON.parse(String(init.body)) as Partial<Curation>) };
      return json(200, { curation: state, changed: true, warnings: [] });
    },
  };
}

/**
 * A list item (curate page) of a Full Report that asks for personal data and has no PDF:
 * "pending" = waiting for download, "skipped" = the client marked it 不下載.
 */
export function fgItem(id: number, state: "pending" | "skipped", change: Record<string, unknown> = {}): CurationListItem {
  return fpItem(id, "full_report", "web_intro", "form_required", {
    download_pending: state === "pending",
    skip_download: state === "skipped",
    report_upload_status: null,
    curation: fgCuration(id, state === "skipped"),
    ...change,
  });
}

/** The detail fields of a report that is waiting for download. */
export const WAITING = {
  content_type: "full_report",
  report_access: "form_required",
  has_pdf: false,
  summary_source: "web_intro",
  summary_basis: "full_text",
  access_evidence: "form service: HubSpot; button: Get Your Copy Now",
  download_pending: true,
  skip_download: false,
  report_upload_status: null as UploadStatus,
  form_page_url: FORM_PAGE_URL as string | null,
  form_fields: FORM_FIELDS as string[],
  form_signals: ["HubSpot"] as string[],
  report_upload_error: null as string | null,
  registration_obtained: false,
};

export const OLD_SUMMARY = "Summary written from the public web page.";
export const NEW_SUMMARY = "Summary written from the whole uploaded PDF.";

/** The same report after the client's PDF was read: summary from the PDF, the PDF saved, 註冊取得. */
export const UPLOADED = {
  ...WAITING,
  download_pending: false,
  has_pdf: true,
  summary_source: "report_pdf",
  summary_basis: "report_pdf",
  summary: NEW_SUMMARY,
  pdf_pages: 12,
  pdf_bytes: 482113,
  pdf_source: "upload",
  pdf_url: null,
  report_text_cut: false,
  report_text_used_chars: 48211,
  report_upload_status: "done" as UploadStatus,
  registration_obtained: true,
};

/** The report detail (default: a Full Report that is waiting for download, with the old web summary). */
export function fgDetail(id: number, change: Record<string, unknown> = {}): ReportDetail {
  return fpDetail(id, { ...WAITING, summary: OLD_SUMMARY, ...change });
}

export const pdfFile = (name = "report.pdf") => new File(["%PDF-1.4 fake"], name, { type: "application/pdf" });

/** A file that says it has `size` bytes (nothing that large is really made). */
export function sizedFile(name: string, size: number, type = "application/pdf"): File {
  const file = new File(["%PDF-1.4 fake"], name, { type });
  Object.defineProperty(file, "size", { value: size });
  return file;
}
