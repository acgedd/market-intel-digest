/**
 * The one place that calls the backend. Same origin only (/api/...), cookie sent automatically.
 * Every failure becomes an ApiError with a message in the language chosen now; nothing fails silently.
 * The message comes from the answer's `code` (and `params`) when the catalog knows it, else from the backend's own
 * `detail` text, else from a generic text (docs/planning/i18n_plan.md 3.4).
 */
import { backendText, translate } from "./i18n";
import { zh } from "./i18n/zh";
import { REPORT_PDF_TIMEOUT_MS, withTimeout } from "./timeout";

/**
 * The Chinese texts of these generic failures, for tests and old comparisons only. The message an ApiError really
 * carries is made in the current language: compare with `error.code` (below), not with these texts.
 */
export const NETWORK_ERROR = zh["error.network"];
export const BUSY = zh["error.busy"];

/** Catalog keys the browser side uses as `ApiError.code` for failures it makes itself. */
export const CODE_NETWORK = "error.network";
export const CODE_TIMEOUT = "error.timeout";

export class ApiError extends Error {
  readonly status: number;
  /** The code of the failure, when there is one: from the backend's answer, or one of CODE_* above. */
  readonly code: string | null;
  /** The `params` of the backend's answer (display values for the code), when it sent any. */
  readonly params: Record<string, unknown> | null;

  constructor(status: number, message: string, code: string | null = null, params: Record<string, unknown> | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.params = params;
  }
}

/** True for the failure `withTimeout` makes when a request has not answered in time. */
export function isTimeoutError(err: unknown): boolean {
  return err instanceof ApiError && err.status === 0 && err.code === CODE_TIMEOUT;
}

export interface ApiOptions {
  /** PUT is a data write: it also sends X-MIR-Request: 1 (the backend's cross-site check). */
  method?: "GET" | "POST" | "PUT";
  /** Sent as JSON with Content-Type: application/json (login and logout accept JSON only). */
  json?: unknown;
  /** A multipart upload (POST /api/uploads, POST /api/reports/{id}/report-pdf). The browser sets Content-Type with its boundary; never set it here. */
  form?: FormData;
  signal?: AbortSignal;
  /** The login call itself: a 401 there means a wrong password, not an expired session. */
  skipAuthRedirect?: boolean;
}

type UnauthorizedHandler = () => void;
let unauthorizedHandler: UnauthorizedHandler | null = null;

/** The auth provider registers what to do when any call gets 401 (go to the login page). */
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler;
}

/**
 * Message for a failed response, in the current language. 503 is the busy text. Else `backendText`: in Chinese the
 * backend's own `detail` (no paths or SQL), in English the catalog entry of the answer's `code` + `params`, falling
 * back to `detail`. Without any of them a generic text.
 */
export function errorMessage(status: number, data: unknown): string {
  if (status === 503) return translate("error.busy");
  if (data && typeof data === "object") {
    const body = data as { code?: unknown; params?: unknown; detail?: unknown; report_id?: unknown };
    // the one answer whose display value is outside `params`: the message names the report that already has this PDF
    if (body.code === "report_pdf.duplicate" && typeof body.report_id === "number" && Number.isSafeInteger(body.report_id)) {
      return translate("report_pdf.duplicate", { id: body.report_id });
    }
    const known = backendText(body.code, body.params, body.detail);
    if (known !== null) return known;
  }
  if (status === 401) return translate("auth.not_logged_in");
  if (status === 404) return translate("error.not_found");
  if (status === 413) return translate("error.file_too_large");
  return translate("error.server_unavailable", { status });
}

/** The `code` an answer carries, if it is a plain string (kept on the ApiError). */
function codeOf(data: unknown): string | null {
  const code = data && typeof data === "object" ? (data as { code?: unknown }).code : undefined;
  return typeof code === "string" ? code : null;
}

/** The `params` an answer carries, if it is a plain object (kept on the ApiError). */
function paramsOf(data: unknown): Record<string, unknown> | null {
  const params = data && typeof data === "object" ? (data as { params?: unknown }).params : undefined;
  return params && typeof params === "object" && !Array.isArray(params) ? (params as Record<string, unknown>) : null;
}

export function isAbort(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

export async function apiFetch<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  let body: string | FormData | undefined;
  if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.json);
  } else if (options.form !== undefined) {
    body = options.form;
  }
  if (options.method === "PUT" || options.form !== undefined) headers.set("X-MIR-Request", "1");
  const response = await sendRequest(path, {
    method: options.method ?? (body === undefined ? "GET" : "POST"),
    headers,
    body,
    signal: options.signal,
  });

  if (response.status === 204) return undefined as T;
  if (!response.ok) return failWith(path, response, options);
  const isJson = (response.headers.get("content-type") ?? "").includes("application/json");
  let data: unknown;
  if (isJson) {
    try {
      data = await response.json();
    } catch {
      data = undefined;
    }
  }
  if (!isJson || data === undefined) {
    console.error("[api]", path, "response is not JSON", response.status);
    throw new ApiError(response.status, translate("error.bad_response", { status: response.status }), "error.bad_response");
  }
  return data as T;
}

async function sendRequest(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(path, { ...init, credentials: "same-origin" });
  } catch (err) {
    if (isAbort(err)) throw err;
    console.error("[api]", path, "network error", err);
    throw new ApiError(0, translate("error.network"), CODE_NETWORK);
  }
}

/** A non-OK response becomes an ApiError (401 also calls the unauthorized handler), is logged, and is thrown. */
async function failWith(path: string, response: Response, options: Pick<ApiOptions, "skipAuthRedirect">): Promise<never> {
  const isJson = (response.headers.get("content-type") ?? "").includes("application/json");
  let data: unknown;
  if (isJson) {
    try {
      data = await response.json();
    } catch {
      data = undefined;
    }
  }
  const body = isJson ? data : undefined;
  const error = new ApiError(response.status, errorMessage(response.status, body), codeOf(body), paramsOf(body));
  if (response.status === 401 && !options.skipAuthRedirect) {
    unauthorizedHandler?.();
  }
  if (response.status >= 500) console.error("[api]", path, response.status, error.message);
  else console.warn("[api]", path, response.status, error.message);
  throw error;
}

/** PUT /api/reports/{id}/newsletter-use: 加回, a report used in an earlier issue counts as unused again. The page adds the 30 s limit (withTimeout). */
export function returnToNewsletter(reportId: number, signal?: AbortSignal): Promise<{ report_id: number; newsletter_used: null }> {
  return apiFetch(`/api/reports/${reportId}/newsletter-use`, { method: "PUT", json: { returned: true }, signal });
}

/** GET /api/reports/{id}/pdf: the saved PDF of a report, shown in the browser, or saved as a file with `download`. */
export function reportPdfUrl(id: number, download = false): string {
  return `/api/reports/${id}/pdf${download ? "?download=1" : ""}`;
}

/**
 * POST /api/reports/{id}/report-pdf (full report C): the PDF the client downloaded by hand, sent to the SAME report.
 * Multipart with the one part `file`. Answers 202 after its checks of the file; the PDF is then read in the background
 * (`report_upload_status` of the report). No answer within REPORT_PDF_TIMEOUT_MS (the upload timeout) fails as a lost connection (the page
 * then reads the report again: the server may have taken the file).
 */
export function uploadReportPdf(id: number, file: File): Promise<{ id: number; report_upload_status: string }> {
  const form = new FormData();
  form.append("file", file);
  return withTimeout((signal) => apiFetch(`/api/reports/${id}/report-pdf`, { method: "POST", form, signal }), REPORT_PDF_TIMEOUT_MS, "report-pdf");
}

export const DEFAULT_DOWNLOAD_NAME = "mir-export.zip";

export interface DownloadResult {
  blob: Blob;
  /** Safe to use as a download name: no path, only A-Z a-z 0-9 . _ - and it ends with .zip. */
  filename: string;
  /** X-MIR-Export-Count, or null when the header is missing or not a number. */
  count: number | null;
  /** X-MIR-Warning (for example "activity-log-failed"), or null. */
  warning: string | null;
}

/** The file name from a Content-Disposition header, made safe. Anything odd gives mir-export.zip. */
export function safeFilename(disposition: string | null): string {
  if (!disposition) return DEFAULT_DOWNLOAD_NAME;
  const star = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(disposition);
  const plain = /filename\s*=\s*(?:"([^"]*)"|([^;]+))/i.exec(disposition);
  let name = star?.[1] ?? plain?.[1] ?? plain?.[2] ?? "";
  if (star) {
    try {
      name = decodeURIComponent(name);
    } catch {
      return DEFAULT_DOWNLOAD_NAME;
    }
  }
  name = (name.trim().split(/[\\/]/).pop() ?? "").replace(/[^A-Za-z0-9._-]/g, "_").replace(/^\.+/, "");
  if (!name || name.length > 100 || !/\.zip$/i.test(name)) return DEFAULT_DOWNLOAD_NAME;
  return name;
}

/**
 * Download a file (the zip export). Same error handling as apiFetch: 503 -> BUSY, the backend's own
 * `detail`, 401 -> the unauthorized handler, network errors. Every failure is logged and thrown as ApiError.
 */
export async function apiDownload(
  path: string,
  options: Pick<ApiOptions, "signal" | "skipAuthRedirect"> = {},
): Promise<DownloadResult> {
  const response = await sendRequest(path, {
    method: "GET",
    headers: new Headers({ Accept: "application/zip, application/json" }),
    signal: options.signal,
  });
  if (!response.ok) return failWith(path, response, options);
  const type = response.headers.get("content-type") ?? "";
  if (!/application\/(zip|octet-stream)/i.test(type)) {
    console.error("[api]", path, "response is not a zip", response.status, type);
    throw new ApiError(response.status, translate("error.bad_response", { status: response.status }), "error.bad_response");
  }
  let blob: Blob;
  try {
    blob = await response.blob();
  } catch (err) {
    if (isAbort(err)) throw err;
    console.error("[api]", path, "download interrupted", err);
    throw new ApiError(0, translate("error.network"), CODE_NETWORK);
  }
  const countText = (response.headers.get("X-MIR-Export-Count") ?? "").trim();
  return {
    blob,
    filename: safeFilename(response.headers.get("Content-Disposition")),
    count: /^\d{1,9}$/.test(countText) ? Number(countText) : null,
    warning: response.headers.get("X-MIR-Warning") || null,
  };
}

/** How long the temporary object URL lives. Safari can cancel the save if it is revoked right away. */
export const REVOKE_DELAY_MS = 4000;

/** Save a Blob as a file: temporary object URL + <a download> (Safari 14+). The URL is revoked afterwards. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  const base = (filename.split(/[\\/]/).pop() ?? "").replace(/[^A-Za-z0-9._-]/g, "_").replace(/^\.+/, "");
  link.download = base || DEFAULT_DOWNLOAD_NAME;
  link.style.display = "none";
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), REVOKE_DELAY_MS);
  }
}
