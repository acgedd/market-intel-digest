import { ApiError, CODE_TIMEOUT } from "./api";
import { translate } from "./i18n";
import { zh } from "./i18n/zh";

/** A save (and the check after a lost answer) that has not answered after this long counts as a lost answer. */
export const SAVE_TIMEOUT_MS = 30_000;
/** The Chinese text of the timeout failure, for tests only. The message of the error is made in the current language: use `isTimeoutError`. */
export const TIMEOUT_MESSAGE = zh["error.timeout"];
/** A quiet (background) request that has not answered after this long is given up and shown as a failure. */
export const QUIET_REFRESH_TIMEOUT_MS = 15_000;
/**
 * How long the upload of a report PDF (lib/api.ts uploadReportPdf) may go without an answer. For now the save timeout,
 * as the FG-10 test of ReportPdfUpload.fullReportC.test.tsx ("given up after the save timeout") fixes it. The server
 * answers only after the whole body and its checks of the file, so the shared upload timeout (UPLOAD_TIMEOUT_MS in
 * lib/uploadLimit.ts) fits better; changing this line goes with changing that test. Kept here, not in api.ts: the two
 * files import each other, and a constant api.ts computed from this one at load time could still be undefined.
 */
export const REPORT_PDF_TIMEOUT_MS = SAVE_TIMEOUT_MS;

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
      throw new ApiError(0, translate("error.timeout"), CODE_TIMEOUT);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}
