import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import PageTitle from "../components/PageTitle";
import SavedTick from "../components/SavedTick";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { formatDateTime } from "../lib/format";
import { backendText, translate, useLang, useT, type MessageKey, type Params, type TFunction } from "../lib/i18n";
import { withTimeout } from "../lib/timeout";
import { MAX_UPLOAD_BYTES, UPLOAD_TIMEOUT_MS } from "../lib/uploadLimit";
import { useToasts } from "../lib/toasts";
import { ALERT_DANGER, BTN_STRONG, CARD, FADE_IN, INPUT, LINK } from "../lib/ui";

/** An upload that gets no answer for this long fails as a lost connection (lib/uploadLimit.ts, shared by both uploads). */
export { UPLOAD_TIMEOUT_MS };
const POLL_MS = 5_000;
const FILE_TYPES = ".pdf,.pptx,.docx,.xlsx";
// Same limit as the server (75 MiB). A bigger file is refused here before anything is sent.
export { MAX_UPLOAD_BYTES };
const ALLOWED_EXTENSIONS = ["pdf", "pptx", "docx", "xlsx"];
const OLD_FORMATS: Record<string, string> = { doc: "docx", ppt: "pptx", xls: "xlsx" };
const MACRO_FORMATS = ["docm", "pptm", "xlsm"];

/** A message the page shows: a catalog text (made at render time, in the language then chosen) or a text that came from the server. */
type Msg = { key: MessageKey; params?: Params } | { missing: MessageKey[] } | { text: string };

function show(t: TFunction, msg: Msg): string {
  if ("text" in msg) return msg.text;
  if ("missing" in msg) {
    const items = msg.missing.map((key) => t("upload.missing_item", { name: t(key) }));
    return t("upload.missing", { fields: items.join(t("upload.missing_sep")) });
  }
  return t(msg.key, msg.params);
}

/** What the server said about a failed upload, in the language chosen now. An invalid field gets its own sentence. */
function failureText(err: unknown): string {
  if (!(err instanceof ApiError)) return translate("upload.failed");
  const field = err.params?.field;
  const problem = err.params?.problem;
  if (err.code === "invalid_field" && typeof field === "string" && typeof problem === "string" && /^[a-z_]+$/.test(field + problem)) {
    return backendText(`upload.invalid_${field}_${problem}`, err.params, err.message) ?? err.message;
  }
  return err.message;
}

type UploadStatus = "processing" | "done" | "failed";

interface UploadItem {
  id: number;
  title: string | null;
  uploaded_at: string | null;
  upload_status: UploadStatus;
  upload_error: string | null;
}

interface UploadList {
  items: UploadItem[];
}

const STATUS_LABEL: Record<UploadStatus, MessageKey> = {
  processing: "upload.status_processing",
  done: "upload.status_done",
  failed: "upload.status_failed",
};

interface Fields {
  title: string;
  publisher: string;
  publishedAt: string;
  licenseScope: string;
  sharepointUrl: string;
  confirmed: boolean;
}

const EMPTY: Fields = { title: "", publisher: "", publishedAt: "", licenseScope: "", sharepointUrl: "", confirmed: false };

const FIELD = `${INPUT} mt-1 block w-full px-3 py-2 text-sm`;

function missingFields(file: File | null, f: Fields): MessageKey[] {
  const out: MessageKey[] = [];
  if (!file) out.push("upload.field_file");
  if (!f.title.trim()) out.push("upload.field_title");
  if (!f.publisher.trim()) out.push("upload.field_publisher");
  if (!f.publishedAt) out.push("upload.field_published");
  if (!f.licenseScope.trim()) out.push("upload.field_license");
  return out;
}

/** What is wrong with the chosen file (checked in the browser, before sending), as a catalog key with its params, or null. */
function fileProblemMsg(file: File): { key: MessageKey; params?: Params } | null {
  const dot = file.name.lastIndexOf(".");
  const ext = dot >= 0 ? file.name.slice(dot + 1).toLowerCase() : "";
  if (OLD_FORMATS[ext]) return { key: "upload.file_old_format", params: { to: OLD_FORMATS[ext] } };
  if (MACRO_FORMATS.includes(ext)) return { key: "upload.file_macro" };
  if (!ALLOWED_EXTENSIONS.includes(ext)) return { key: "upload.file_unsupported" };
  if (file.size === 0) return { key: "upload.file_empty" };
  if (file.size > MAX_UPLOAD_BYTES) return { key: "upload.file_too_large" };
  return null;
}

/** The same problem as a text in the language chosen now, or null. */
export function fileProblem(file: File): string | null {
  const problem = fileProblemMsg(file);
  return problem ? translate(problem.key, problem.params) : null;
}

const TAIPEI_DAY = new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Taipei", year: "numeric", month: "2-digit", day: "2-digit" });

/**
 * Today's date as YYYY-MM-DD in Taipei time, whatever time zone the machine is set to (same clock as the rest of the dashboard).
 * Built from the date parts, not from the formatted text, because the text layout differs between browsers.
 */
export function todayInTaipei(now: Date = new Date()): string {
  const p = Object.fromEntries(TAIPEI_DAY.formatToParts(now).map((x) => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}`;
}

/** A definite refusal (501 no AI key, 503 busy) accepted nothing; only a lost answer or another server error may have. */
function maybeAccepted(err: unknown): boolean {
  if (!(err instanceof ApiError)) return true;
  if (err.status === 0) return true;
  return err.status >= 500 && err.status !== 501 && err.status !== 503;
}

export default function UploadPage() {
  const t = useT();
  const [lang] = useLang();
  const [file, setFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0); // a new key empties the file input after a successful upload
  const [fields, setFields] = useState<Fields>(EMPTY);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<Msg | null>(null);
  const [lostHint, setLostHint] = useState(false);
  const [fileError, setFileError] = useState<Msg | null>(null);
  const [started, setStarted] = useState(false);
  const toasts = useToasts();
  const [done, setDone] = useState(0);

  const [items, setItems] = useState<UploadItem[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const mounted = useRef(true);
  const seq = useRef(0);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  /** Load the recent uploads. Only the newest request counts, so a slow old answer cannot undo a newer one. */
  const load = useCallback(async () => {
    const mine = ++seq.current;
    try {
      const data = await apiFetch<UploadList>("/api/uploads");
      if (!mounted.current || mine !== seq.current) return;
      setItems(data.items);
      setListError(null);
    } catch (err) {
      if (isAbort(err) || !mounted.current || mine !== seq.current) return;
      console.error("[upload] could not load the recent uploads", err);
      setListError(err instanceof ApiError ? err.message : translate("upload.list_failed"));
      setRetry((n) => n + 1);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Poll every 5 s while something is still processing, and also while the list could not be loaded (try again).
  const processing = items?.some((i) => i.upload_status === "processing") ?? false;
  const needsRetry = listError !== null;
  useEffect(() => {
    if (!processing && !needsRetry) return;
    const timer = setTimeout(() => void load(), POLL_MS);
    return () => clearTimeout(timer);
  }, [processing, needsRetry, items, retry, load]);

  const set = <K extends keyof Fields>(key: K, value: Fields[K]) => setFields((f) => ({ ...f, [key]: value }));

  function chooseFile(chosen: File | null) {
    setFile(chosen);
    setFormError(null);
    setLostHint(false);
    setFileError(chosen ? fileProblemMsg(chosen) : null);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting) return;
    setStarted(false);
    setLostHint(false);
    const missing = missingFields(file, fields);
    if (missing.length > 0 || !file) {
      setFormError({ missing });
      return;
    }
    if (!fields.confirmed) return; // the button is disabled then; this guards Enter in a field
    const problem = fileProblemMsg(file);
    if (problem) {
      setFileError(problem);
      setFormError(problem);
      return;
    }
    if (fields.publishedAt > todayInTaipei()) {
      setFormError({ key: "upload.future_date" });
      return;
    }
    setFormError(null);
    setSubmitting(true);
    const form = new FormData();
    form.append("file", file);
    form.append("title", fields.title.trim());
    form.append("publisher", fields.publisher.trim());
    form.append("published_at", fields.publishedAt);
    form.append("license_scope", fields.licenseScope.trim());
    if (fields.sharepointUrl.trim()) form.append("sharepoint_url", fields.sharepointUrl.trim());
    form.append("confirm_not_confidential", "true");
    try {
      await withTimeout((signal) => apiFetch("/api/uploads", { method: "POST", form, signal }), UPLOAD_TIMEOUT_MS, "upload");
      toasts.success("upload_started"); // the server took it, even if this page was left meanwhile
      if (!mounted.current) return;
      setDone((n) => n + 1);
      setFields(EMPTY);
      setFile(null);
      setFileError(null);
      setFileKey((k) => k + 1);
      setStarted(true);
      void load();
    } catch (err) {
      // logged first: a failure that comes after the user left this page must still be in the console
      console.error("[upload] upload failed", err);
      if (!mounted.current) return;
      setFormError({ text: failureText(err) });
      // no answer (timeout, lost connection) or a server error: the file may have been accepted anyway
      if (maybeAccepted(err)) setLostHint(true);
      void load();
    } finally {
      if (mounted.current) setSubmitting(false);
    }
  }

  // the same text is never shown twice: a file problem already sits under the file input
  const shownFormError = formError !== null && formError !== fileError ? show(t, formError) : null;

  return (
    <section className="max-w-3xl">
      <PageTitle>{t("nav.upload")}</PageTitle>
      <p className="mt-2 text-sm text-fg-sub">{t("upload.intro")}</p>

      <form noValidate onSubmit={submit} className={`${CARD} mt-4 space-y-4`} aria-label={t("upload.form_label")}>
        <div>
          <label htmlFor="up-file" className="text-sm font-medium">
            {t("upload.field_file")} <span aria-hidden="true">*</span>
          </label>
          <input
            key={fileKey}
            id="up-file"
            type="file"
            accept={FILE_TYPES}
            autoComplete="off"
            className={FIELD}
            onChange={(e) => chooseFile(e.target.files?.[0] ?? null)}
          />
          {fileError && (
            <p role="alert" className="mt-1 text-sm text-danger">
              {show(t, fileError)}
            </p>
          )}
        </div>
        <div>
          <label htmlFor="up-title" className="text-sm font-medium">
            {t("upload.field_title")} <span aria-hidden="true">*</span>
          </label>
          <input id="up-title" type="text" className={FIELD} value={fields.title} onChange={(e) => set("title", e.target.value)} />
        </div>
        <div>
          <label htmlFor="up-publisher" className="text-sm font-medium">
            {t("upload.field_publisher")} <span aria-hidden="true">*</span>
          </label>
          <input
            id="up-publisher"
            type="text"
            className={FIELD}
            value={fields.publisher}
            onChange={(e) => set("publisher", e.target.value)}
          />
        </div>
        <div>
          <label htmlFor="up-date" className="text-sm font-medium">
            {t("upload.field_published")} <span aria-hidden="true">*</span>
          </label>
          <input
            id="up-date"
            type="date"
            max={todayInTaipei()}
            className={FIELD}
            value={fields.publishedAt}
            onChange={(e) => set("publishedAt", e.target.value)}
          />
        </div>
        <div>
          <label htmlFor="up-license" className="text-sm font-medium">
            {t("upload.field_license")} <span aria-hidden="true">*</span>
          </label>
          <textarea
            id="up-license"
            rows={2}
            maxLength={500}
            className={FIELD}
            value={fields.licenseScope}
            onChange={(e) => set("licenseScope", e.target.value)}
          />
        </div>
        <div>
          <label htmlFor="up-sharepoint" className="text-sm font-medium">
            {t("upload.field_sharepoint")}
          </label>
          <input
            id="up-sharepoint"
            type="url"
            className={FIELD}
            value={fields.sharepointUrl}
            onChange={(e) => set("sharepointUrl", e.target.value)}
          />
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="accent-fg"
            autoComplete="off"
            key={`confirm-${fields.confirmed}`}
            defaultChecked={fields.confirmed}
            onChange={(e) => set("confirmed", e.target.checked)}
          />
          {t("upload.confirm")}
        </label>
        {shownFormError && (
          <p role="alert" className={ALERT_DANGER}>
            <span className="block">{shownFormError}</span>
            {lostHint && <span className="mt-1 block">{t("upload.lost_answer_hint")}</span>}
          </p>
        )}
        {started && (
          <p role="status" className={`${FADE_IN} rounded-lg bg-chip px-3 py-2.5 text-sm text-fg`}>
            {t("upload.started")}
          </p>
        )}
        <div className="flex items-center gap-2">
          <button
            type="submit"
            disabled={!fields.confirmed || submitting}
            aria-describedby={!fields.confirmed ? "up-confirm-hint" : undefined}
            aria-busy={submitting}
            className={`${BTN_STRONG} px-4 py-2 text-sm`}
          >
            {t("upload.submit")}
          </button>
          <SavedTick signal={done} />
        </div>
        {!fields.confirmed && !submitting && (
          <p id="up-confirm-hint" className="text-sm text-fg-sub">
            {t("upload.confirm_hint")}
          </p>
        )}
        {submitting && (
          <p role="status" className="text-sm text-fg-sub">
            {t("upload.submitting")}
          </p>
        )}
      </form>

      <section className="mt-8" aria-labelledby="up-recent">
        <h2 id="up-recent" className="text-base font-semibold">
          {t("upload.recent")}
        </h2>
        {listError && (
          <p role="alert" className={`${ALERT_DANGER} mt-2`}>
            {listError}
          </p>
        )}
        {/* a status change (processing → done / failed) is announced to screen readers */}
        {items === null ? (
          !listError && <p className="mt-2 text-sm text-fg-sub">{t("common.loading")}</p>
        ) : items.length === 0 ? (
          <p className="mt-2 text-sm text-fg-sub">{t("upload.empty")}</p>
        ) : (
          <ul className="mt-2 divide-y divide-line rounded-lg border border-line bg-surface">
            {items.map((item) => (
              <li key={item.id} data-testid="upload-row" className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2 text-sm">
                <span className="min-w-0 flex-1">
                  {item.upload_status === "done" ? (
                    <Link to={`/reports/${item.id}`} className={LINK}>
                      {item.title || t("upload.untitled", { id: item.id })}
                    </Link>
                  ) : (
                    item.title || t("upload.untitled", { id: item.id })
                  )}
                </span>
                <span className="tabular-nums text-fg-sub">{formatDateTime(item.uploaded_at)}</span>
                {/* only the status text is a live region: a change (processing → done / failed) is announced, the first load is not read out row by row */}
                <span aria-live="polite" className={item.upload_status === "failed" ? "font-medium text-danger" : "text-fg-sub"}>
                  {STATUS_LABEL[item.upload_status] ? t(STATUS_LABEL[item.upload_status]) : item.upload_status}
                </span>
                {item.upload_status === "failed" && item.upload_error && (
                  <span className="basis-full text-danger">{lang === "zh-Hant" ? item.upload_error : t("upload.processing_failed")}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </section>
  );
}
