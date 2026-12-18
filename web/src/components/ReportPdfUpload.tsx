import { useEffect, useId, useRef, useState } from "react";
import { ApiError, isTimeoutError, uploadReportPdf } from "../lib/api";
import { translate, useT, type MessageKey } from "../lib/i18n";
import type { ReportUploadStatus } from "../lib/types";
import { ALERT_DANGER, BTN, INPUT } from "../lib/ui";
import { MAX_UPLOAD_BYTES } from "../lib/uploadLimit";
import SavedTick from "./SavedTick";

/** A message of this block: a catalog text (made when drawn, so it follows the language) or the reason the server gave. */
type Msg = { key: MessageKey } | { text: string };

/** What is wrong with the chosen file, checked in the browser before anything is sent; null = it can be sent. */
function fileProblem(file: File): MessageKey | null {
  if (!file.name.toLowerCase().endsWith(".pdf")) return "detail.upload_pdf_not_pdf";
  if (file.size === 0) return "upload.file_empty";
  if (file.size > MAX_UPLOAD_BYTES) return "upload.file_too_large";
  return null;
}

/**
 * Full report C, on the report's own page: the client downloaded the PDF by hand (the system never fills in a form)
 * and sends it to THIS report. The server answers at once and reads the PDF in the background; the page then follows
 * `status` (it reads the report again while it is "processing"). A refusal, a failed reading and the checks made here
 * are shown in the one alert of this block; a failure never makes a toast.
 */
export function ReportPdfUpload({
  reportId,
  status,
  failure,
  doneSignal,
  onAccepted,
  onTimedOut,
}: {
  reportId: number;
  /** `report_upload_status` of the report. */
  status: ReportUploadStatus | null;
  /** Why the last uploaded PDF could not be read (`report_upload_error`); shown while `status` is "failed". */
  failure: string | null;
  /** Goes up each time the page saw a PDF finish while it was open: the check next to the heading. */
  doneSignal: number;
  /** The server took the file (202): the report is now being processed. */
  onAccepted: (reportId: number) => void;
  /** The upload got no answer in time: the server may have taken the file all the same (the page reads the report again). */
  onTimedOut?: (reportId: number) => void;
}) {
  const t = useT();
  const headingId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0); // a new key empties the file input after an accepted upload
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<Msg | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const choose = (chosen: File | null) => {
    setFile(chosen);
    const problem = chosen ? fileProblem(chosen) : null;
    setError(problem ? { key: problem } : null);
  };

  const send = () => {
    if (!file || sending) return;
    const problem = fileProblem(file);
    if (problem) {
      setError({ key: problem });
      return;
    }
    setSending(true);
    setError(null);
    uploadReportPdf(reportId, file)
      .then(() => {
        onAccepted(reportId);
        if (!mounted.current) return;
        setFile(null);
        setFileKey((k) => k + 1);
      })
      .catch((err) => {
        // logged first: a failure that comes after the page was left must still be in the console
        console.error("[report-pdf]", reportId, "upload failed", err);
        if (!mounted.current) return;
        if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
        setError({ text: err instanceof ApiError ? err.message : translate("upload.failed") });
        if (isTimeoutError(err)) onTimedOut?.(reportId);
      })
      .finally(() => {
        if (mounted.current) setSending(false);
      });
  };

  // what the browser or the server said about this try comes first; else why the last reading failed
  const shown = error ? ("key" in error ? t(error.key) : error.text) : status === "failed" ? failure || t("upload.failed") : null;
  const blocked = !file || sending || fileProblem(file) !== null;

  return (
    <section data-testid="report-pdf-upload" aria-labelledby={headingId} className="mt-3 rounded-xl border border-line bg-surface px-4 py-3">
      <div className="flex items-center gap-2">
        <h2 id={headingId} className="text-sm font-semibold">
          {t("detail.upload_pdf_title")}
        </h2>
        <SavedTick signal={doneSignal} />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input
          key={fileKey}
          type="file"
          data-testid="report-pdf-file"
          accept=".pdf,application/pdf"
          autoComplete="off"
          aria-labelledby={headingId}
          className={`${INPUT} min-w-0 max-w-full px-3 py-1.5 text-sm`}
          onChange={(e) => choose(e.target.files?.[0] ?? null)}
        />
        <button type="button" data-testid="report-pdf-submit" disabled={blocked} onClick={send} className={`${BTN} px-3 py-1.5 text-sm`}>
          {t("detail.upload_pdf_submit")}
        </button>
      </div>
      {status === "processing" && (
        <p role="status" data-testid="report-pdf-processing" className="mt-2 text-sm text-fg-sub">
          {t("detail.upload_pdf_processing")}
        </p>
      )}
      {shown && (
        <p role="alert" data-testid="report-pdf-upload-error" className={`${ALERT_DANGER} mt-2 break-words`}>
          {shown}
        </p>
      )}
    </section>
  );
}
