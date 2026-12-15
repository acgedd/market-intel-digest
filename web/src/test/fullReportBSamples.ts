import type { CurationListItem, ReportDetail } from "../lib/types";
import { field, frCuration, frItem } from "./fullReportSamples";
import { detail } from "./samples";

/**
 * Sample data of full_report.feature part B (FP-xx): a free PDF that was downloaded and read in full.
 * New fields of the API: list items and the detail have `has_pdf` and `summary_source`; the detail also has
 * `pdf_pages`, `pdf_bytes`, `pdf_source`, `pdf_url`, `access_evidence`, `report_error`, `report_text_cut` and
 * `report_text_used_chars`. Written as plain objects so these tests run before the application types know the fields.
 */

export type SummarySource = "report_pdf" | "web_intro" | null;

export const SOURCE_LABEL_ZH = { report_pdf: "全文", web_intro: "僅網頁介紹" } as const;
export const SOURCE_LABEL_EN = { report_pdf: "Full text", web_intro: "Web intro only" } as const;

/** A list item (curate page) with the effective type, the access and the summary source. */
export function fpItem(
  id: number,
  kind: string | null,
  source: SummarySource,
  access: string | null = null,
  change: Record<string, unknown> = {},
): CurationListItem {
  return frItem(id, kind, access, {
    has_pdf: source === "report_pdf",
    summary_source: source,
    ...change,
  } as unknown as Partial<CurationListItem>);
}

/** The detail fields of part B for a report that has no PDF and no label. */
export const NO_PDF = {
  has_pdf: false,
  summary_source: null as SummarySource,
  pdf_pages: null as number | null,
  pdf_bytes: null as number | null,
  pdf_source: null as string | null,
  pdf_url: null as string | null,
  access_evidence: null as string | null,
  report_error: null as string | null,
  report_text_cut: false,
  report_text_used_chars: null as number | null,
};

export const PDF_URL = "https://example.com/files/market-report.pdf";

/** A Full Report whose PDF was saved and whose summary was written from the whole text. */
export const SAVED_PDF = {
  content_type: "full_report",
  report_access: "free",
  has_pdf: true,
  summary_source: "report_pdf" as SummarySource,
  summary_basis: "report_pdf",
  pdf_pages: 12,
  pdf_bytes: 482113,
  pdf_source: "download",
  pdf_url: PDF_URL,
  access_evidence: `下載成功：${PDF_URL}`,
  report_error: null,
  report_text_cut: false,
  report_text_used_chars: 48211,
};

export const DOWNLOAD_ERROR = `HTTP 404：${PDF_URL}`;

/** A Full Report whose download failed: summary from the web page, the reason is kept. */
export const FAILED_DOWNLOAD = {
  content_type: "full_report",
  report_access: "failed",
  has_pdf: false,
  summary_source: "web_intro" as SummarySource,
  summary_basis: "full_text",
  access_evidence: "取得失敗：HTTP 404",
  report_error: DOWNLOAD_ERROR,
};

/** The report detail (default: a Full Report without a PDF and without a label). */
export function fpDetail(id: number, change: Record<string, unknown> = {}): ReportDetail {
  return {
    ...detail(id),
    content_type: "full_report",
    report_access: "unknown",
    ...NO_PDF,
    ...change,
  } as unknown as ReportDetail;
}

/** The saved curation state that goes with `fpDetail` (the type and access the controls show). */
export function fpCuration(id: number, kind: string | null = "full_report", access: string | null = "unknown") {
  return frCuration(id, {
    content_type: field(kind),
    report_access: kind === "full_report" ? field(access, access === "unknown" ? null : access) : field(null),
  });
}
