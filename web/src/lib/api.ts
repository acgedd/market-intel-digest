/**
 * The one place that calls the backend. Same origin only (/api/...), cookie sent automatically.
 * Every failure becomes an ApiError with a Traditional Chinese message; nothing fails silently.
 */

export const NETWORK_ERROR = "連不到後端，請確認後端已啟動";
export const BUSY = "系統忙碌，請稍後再試";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export interface ApiOptions {
  /** PUT is a data write: it also sends X-MIR-Request: 1 (the backend's cross-site check). */
  method?: "GET" | "POST" | "PUT";
  /** Sent as JSON with Content-Type: application/json (login and logout accept JSON only). */
  json?: unknown;
  /** A multipart upload (POST /api/uploads). The browser sets Content-Type with its boundary; never set it here. */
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

/** Message for a failed response. Prefer the backend's own `detail` (already Chinese, no paths or SQL). */
export function errorMessage(status: number, data: unknown): string {
  if (status === 503) return BUSY;
  if (data && typeof data === "object" && typeof (data as { detail?: unknown }).detail === "string") {
    return (data as { detail: string }).detail;
  }
  if (status === 401) return "請先登入";
  if (status === 404) return "找不到資料";
  if (status === 413) return "檔案太大，上限 75 MB";
  return `伺服器暫時沒有回應（HTTP ${status}），請確認後端已啟動`;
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
    throw new ApiError(response.status, `伺服器回應格式不對（HTTP ${response.status}）`);
  }
  return data as T;
}

async function sendRequest(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(path, { ...init, credentials: "same-origin" });
  } catch (err) {
    if (isAbort(err)) throw err;
    console.error("[api]", path, "network error", err);
    throw new ApiError(0, NETWORK_ERROR);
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
  const error = new ApiError(response.status, errorMessage(response.status, isJson ? data : undefined));
  if (response.status === 401 && !options.skipAuthRedirect) {
    unauthorizedHandler?.();
  }
  if (response.status >= 500) console.error("[api]", path, response.status, error.message);
  else console.warn("[api]", path, response.status, error.message);
  throw error;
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
    throw new ApiError(response.status, `伺服器回應格式不對（HTTP ${response.status}）`);
  }
  let blob: Blob;
  try {
    blob = await response.blob();
  } catch (err) {
    if (isAbort(err)) throw err;
    console.error("[api]", path, "download interrupted", err);
    throw new ApiError(0, NETWORK_ERROR);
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
