import { ApiError } from "./api";

/** A save (and the check after a lost answer) that has not answered after this long counts as a lost answer. */
export const SAVE_TIMEOUT_MS = 30_000;
export const TIMEOUT_MESSAGE = "伺服器太久沒有回應";
/** A quiet (background) request that has not answered after this long is given up and shown as a failure. */
export const QUIET_REFRESH_TIMEOUT_MS = 15_000;

/**
 * Run a request with a timer. On timeout it aborts and fails as `ApiError(0)` (no answer at all), which
 * pages treat as a lost connection. A flag of its own marks the timeout, because browsers that cannot
 * abort with a reason (Safari before 15.4) reject with a plain AbortError.
 * `label` only names the caller in the console message.
 */
export async function withTimeout<T>(
  run: (signal: AbortSignal) => Promise<T>,
  ms: number,
  label: string,
): Promise<T> {
  const ac = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    ac.abort(new DOMException("request timed out", "TimeoutError"));
  }, ms);
  try {
    return await run(ac.signal);
  } catch (err) {
    if (timedOut) {
      console.error(`[${label}] request timed out`, err);
      throw new ApiError(0, TIMEOUT_MESSAGE);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}
