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
  return `伺服器暫時沒有回應（HTTP ${status}），請確認後端已啟動`;
}

export function isAbort(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

export async function apiFetch<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  let body: string | undefined;
  if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.json);
  }
  if (options.method === "PUT") headers.set("X-MIR-Request", "1");
  let response: Response;
  try {
    response = await fetch(path, {
      method: options.method ?? (body === undefined ? "GET" : "POST"),
      headers,
      body,
      credentials: "same-origin",
      signal: options.signal,
    });
  } catch (err) {
    if (isAbort(err)) throw err;
    console.error("[api]", path, "network error", err);
    throw new ApiError(0, NETWORK_ERROR);
  }

  if (response.status === 204) return undefined as T;
  const isJson = (response.headers.get("content-type") ?? "").includes("application/json");
  let data: unknown;
  if (isJson) {
    try {
      data = await response.json();
    } catch {
      data = undefined;
    }
  }
  if (response.ok) {
    if (!isJson || data === undefined) {
      console.error("[api]", path, "response is not JSON", response.status);
      throw new ApiError(response.status, `伺服器回應格式不對（HTTP ${response.status}）`);
    }
    return data as T;
  }

  const error = new ApiError(response.status, errorMessage(response.status, isJson ? data : undefined));
  if (response.status === 401 && !options.skipAuthRedirect) {
    unauthorizedHandler?.();
  }
  if (response.status >= 500) console.error("[api]", path, response.status, error.message);
  else console.warn("[api]", path, response.status, error.message);
  throw error;
}
