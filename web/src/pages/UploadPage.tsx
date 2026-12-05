import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { formatDateTime } from "../lib/format";
import { withTimeout } from "../lib/timeout";
import { ALERT_DANGER, BTN_STRONG, CARD, INPUT, LINK, PAGE_TITLE } from "../lib/ui";

/** An upload that gets no answer for this long fails as a lost connection (big files, slow links). */
export const UPLOAD_TIMEOUT_MS = 120_000;
const POLL_MS = 5_000;
const FILE_TYPES = ".pdf,.pptx,.docx,.xlsx";
/** Same limit as the server (75 MiB). A bigger file is refused here before anything is sent. */
export const MAX_UPLOAD_BYTES = 75 * 1024 * 1024;
const ALLOWED_EXTENSIONS = ["pdf", "pptx", "docx", "xlsx"];
const OLD_FORMATS: Record<string, string> = { doc: "docx", ppt: "pptx", xls: "xlsx" };
const MACRO_FORMATS = ["docm", "pptm", "xlsm"];
const LOST_ANSWER_HINT = "請先看下方「最近上傳」，確認沒有送出再重試";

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

const STATUS_LABEL: Record<UploadStatus, string> = { processing: "處理中", done: "完成", failed: "失敗" };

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

function missingFields(file: File | null, f: Fields): string[] {
  const out: string[] = [];
  if (!file) out.push("檔案");
  if (!f.title.trim()) out.push("標題");
  if (!f.publisher.trim()) out.push("發布單位");
  if (!f.publishedAt) out.push("發布日期");
  if (!f.licenseScope.trim()) out.push("授權範圍");
  return out;
}

/** What is wrong with the chosen file (checked in the browser, before sending), or null. */
export function fileProblem(file: File): string | null {
  const dot = file.name.lastIndexOf(".");
  const ext = dot >= 0 ? file.name.slice(dot + 1).toLowerCase() : "";
  if (OLD_FORMATS[ext]) return `請另存成 .${OLD_FORMATS[ext]} 再上傳`;
  if (MACRO_FORMATS.includes(ext)) return "不接受含巨集的檔案";
  if (!ALLOWED_EXTENSIONS.includes(ext)) return "只支援 PDF、PowerPoint、Word、Excel";
  if (file.size === 0) return "檔案是空的";
  if (file.size > MAX_UPLOAD_BYTES) return "檔案超過 75 MB 上限";
  return null;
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
  const [file, setFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0); // a new key empties the file input after a successful upload
  const [fields, setFields] = useState<Fields>(EMPTY);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [formHint, setFormHint] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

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
      setListError(err instanceof ApiError ? err.message : "讀不到最近上傳，請稍後再試");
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
    setFormHint(null);
    setFileError(chosen ? fileProblem(chosen) : null);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting || !fields.confirmed) return;
    setNotice(null);
    setFormHint(null);
    const missing = missingFields(file, fields);
    if (missing.length > 0 || !file) {
      setFormError(`請填寫：${missing.map((m) => `「${m}」`).join("、")}`);
      return;
    }
    const problem = fileProblem(file);
    if (problem) {
      setFileError(problem);
      setFormError(problem);
      return;
    }
    if (fields.publishedAt > todayInTaipei()) {
      setFormError("發布日期不能晚於今天");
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
      if (!mounted.current) return;
      setFields(EMPTY);
      setFile(null);
      setFileError(null);
      setFileKey((k) => k + 1);
      setNotice("已上傳，處理中");
      void load();
    } catch (err) {
      // logged first: a failure that comes after the user left this page must still be in the console
      console.error("[upload] upload failed", err);
      if (!mounted.current) return;
      setFormError(err instanceof ApiError ? err.message : "上傳失敗，請稍後再試");
      // no answer (timeout, lost connection) or a server error: the file may have been accepted anyway
      if (maybeAccepted(err)) setFormHint(LOST_ANSWER_HINT);
      void load();
    } finally {
      if (mounted.current) setSubmitting(false);
    }
  }

  // the same text is never shown twice: a file problem already sits under the file input
  const shownFormError = formError !== null && formError !== fileError ? formError : null;

  return (
    <section className="max-w-3xl">
      <h1 className={PAGE_TITLE}>上傳</h1>
      <p className="mt-2 text-sm text-fg-sub">
        上傳公司內部購買的產業報告（PDF、PowerPoint、Word、Excel，75 MB 以內）。系統只取出文字做摘要，不保留原檔。
      </p>

      <form noValidate onSubmit={submit} className={`${CARD} mt-4 space-y-4`} aria-label="上傳報告">
        <div>
          <label htmlFor="up-file" className="text-sm font-medium">
            檔案 <span aria-hidden="true">*</span>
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
              {fileError}
            </p>
          )}
        </div>
        <div>
          <label htmlFor="up-title" className="text-sm font-medium">
            標題 <span aria-hidden="true">*</span>
          </label>
          <input id="up-title" type="text" className={FIELD} value={fields.title} onChange={(e) => set("title", e.target.value)} />
        </div>
        <div>
          <label htmlFor="up-publisher" className="text-sm font-medium">
            發布單位 <span aria-hidden="true">*</span>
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
            發布日期 <span aria-hidden="true">*</span>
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
            授權範圍 <span aria-hidden="true">*</span>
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
            SharePoint 連結（選填）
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
          確認不是 Confidential
        </label>
        {shownFormError && (
          <p role="alert" className={ALERT_DANGER}>
            <span className="block">{shownFormError}</span>
            {formHint && <span className="mt-1 block">{formHint}</span>}
          </p>
        )}
        {notice && (
          <p role="status" className="rounded-lg bg-chip px-3 py-2.5 text-sm text-fg">
            {notice}
          </p>
        )}
        <button
          type="submit"
          disabled={!fields.confirmed || submitting}
          aria-describedby={!fields.confirmed ? "up-confirm-hint" : undefined}
          aria-busy={submitting}
          className={`${BTN_STRONG} px-4 py-2 text-sm`}
        >
          上傳
        </button>
        {!fields.confirmed && !submitting && (
          <p id="up-confirm-hint" className="text-sm text-fg-sub">
            請先勾選「確認不是 Confidential」才能上傳。
          </p>
        )}
        {submitting && (
          <p role="status" className="text-sm text-fg-sub">
            上傳中，請不要關閉這一頁…
          </p>
        )}
      </form>

      <section className="mt-8" aria-labelledby="up-recent">
        <h2 id="up-recent" className="text-base font-semibold">
          最近上傳
        </h2>
        {listError && (
          <p role="alert" className={`${ALERT_DANGER} mt-2`}>
            {listError}
          </p>
        )}
        {/* a status change (處理中 → 完成 / 失敗) is announced to screen readers */}
        {items === null ? (
          !listError && <p className="mt-2 text-sm text-fg-sub">載入中…</p>
        ) : items.length === 0 ? (
          <p className="mt-2 text-sm text-fg-sub">還沒有上傳過報告。</p>
        ) : (
          <ul className="mt-2 divide-y divide-line rounded-lg border border-line bg-surface">
            {items.map((item) => (
              <li key={item.id} data-testid="upload-row" className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2 text-sm">
                <span className="min-w-0 flex-1">
                  {item.upload_status === "done" ? (
                    <Link to={`/reports/${item.id}`} className={LINK}>
                      {item.title || `（沒有標題）#${item.id}`}
                    </Link>
                  ) : (
                    item.title || `（沒有標題）#${item.id}`
                  )}
                </span>
                <span className="tabular-nums text-fg-sub">{formatDateTime(item.uploaded_at)}</span>
                {/* only the status text is a live region: a change (處理中 → 完成 / 失敗) is announced, the first load is not read out row by row */}
                <span aria-live="polite" className={item.upload_status === "failed" ? "font-medium text-danger" : "text-fg-sub"}>
                  {STATUS_LABEL[item.upload_status] ?? item.upload_status}
                </span>
                {item.upload_status === "failed" && item.upload_error && (
                  <span className="basis-full text-danger">{item.upload_error}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </section>
  );
}
