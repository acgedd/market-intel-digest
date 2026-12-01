import { useEffect, useRef, useState } from "react";
import { ApiError, apiFetch } from "../lib/api";
import { LIBRARIES } from "../lib/curateFilters";
import { useNotices, type NoticeKind } from "../lib/notices";
import { CATEGORIES } from "../lib/reportFilters";
import type { Curation, CurationWriteResult, Decision, Library, ReportCuration } from "../lib/types";
import { ManualMark } from "./ManualMark";

/**
 * 挑選與歸類 controls for one report: 採用 / 不採用 / 未決定 buttons plus the 文件庫 and 子資料夾 selects.
 * Used by the report detail page and the curate list rows. Every click saves at once
 * (PUT decision / classification); the screen changes only after the server answered.
 */

export const EXCLUDED_NOTE = "已被系統排除，不能採用";
export const BUSY_NOT_SAVED = "系統忙碌（可能正在跑品質檢查），這次沒有儲存，請稍後再試";
export const RESYNC_FAILED = "目前顯示的值可能不是最新的，請重新整理";
export const AUTO = "auto";
const INTERNAL: Library = "Internal Insight";

/** A save (and the check after a lost answer) that has not answered after this long counts as a lost answer. */
export const SAVE_TIMEOUT_MS = 30_000;
export const TIMEOUT_MESSAGE = "伺服器太久沒有回應";

/**
 * Run a request with a timer. On timeout it aborts and fails as `ApiError(0)` (no answer at all), which
 * takes the "unconfirmed" + resync path. A flag of its own marks the timeout, because browsers that cannot
 * abort with a reason (Safari before 15.4) reject with a plain AbortError.
 */
async function withTimeout<T>(run: (signal: AbortSignal) => Promise<T>): Promise<T> {
  const ac = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    ac.abort(new DOMException("request timed out", "TimeoutError"));
  }, SAVE_TIMEOUT_MS);
  try {
    return await run(ac.signal);
  } catch (err) {
    if (timedOut) {
      console.error("[curation] request timed out", err);
      throw new ApiError(0, TIMEOUT_MESSAGE);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

// Button wording (採用), not the filter wording (已採用) of curateFilters.ts.
const DECISION_BUTTONS: { value: Decision; label: string }[] = [
  { value: "adopted", label: "採用" },
  { value: "rejected", label: "不採用" },
  { value: "undecided", label: "未決定" },
];

export interface CurationControlsProps {
  reportId: number;
  /** The current state. When this object changes (new report or the parent reloaded) the controls follow it. */
  curation: Curation;
  /** The report's status ("excluded" cannot be adopted). */
  reportStatus: string | null;
  /** Tighter layout for list rows: no visible field labels. */
  compact?: boolean;
  /** Called after the server saved a change, with the new state from the response. */
  onSaved?: (curation: Curation) => void;
  /**
   * Called when a save (or the check after a lost answer) succeeded but the row was already left: unmounted,
   * or switched to another report. The row cannot show it, so the parent can refresh its list. The
   * wrong-row protection stays: such an answer never changes what these controls show.
   */
  onLateSaved?: (reportId: number, curation: Curation) => void;
  /**
   * Called when a save failed (not for a 401: the app goes to the login page). It is also called when the
   * failure arrives after the row was left or removed, so a parent can still show it.
   */
  onError?: (reportId: number, message: string, kind?: NoticeKind) => void;
  /**
   * A save started / is completely over (answered, failed, or, after a lost answer, checked). Called once each
   * per save, also when the row was left meanwhile, so a parent can tell that a save is still in flight.
   */
  onSaveStart?: (reportId: number) => void;
  onSaveEnd?: (reportId: number) => void;
}

interface Status {
  /** Which report these messages belong to; a different reportId means they are stale and ignored. */
  id: number;
  saving: boolean;
  error: string | null;
  warnings: string[];
}

const IDLE = (id: number): Status => ({ id, saving: false, error: null, warnings: [] });

function failureMessage(err: unknown): string {
  if (err instanceof ApiError) return err.status === 503 ? BUSY_NOT_SAVED : err.message;
  return "發生未預期的錯誤";
}

function sameState(a: Curation, b: Curation): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function CurationControls({
  reportId,
  curation,
  reportStatus,
  compact = false,
  onSaved,
  onLateSaved,
  onError,
  onSaveStart,
  onSaveEnd,
}: CurationControlsProps) {
  const [local, setLocal] = useState({ from: curation, value: curation });
  const [status, setStatus] = useState<Status>(IDLE(reportId));
  const idRef = useRef(reportId);
  const seq = useRef(0); // one number per save; a stale answer has an old number
  const mounted = useRef(true);
  // saved after all (or saved later): an earlier "failed / cannot confirm" notice of this report is out of date
  const { clearReport, mark } = useNotices();
  const latest = useRef({
    onSaved,
    onLateSaved,
    onError,
    onSaveStart,
    onSaveEnd,
    clearReport,
    mark,
    value: local.value,
  });
  idRef.current = reportId;
  latest.current = { onSaved, onLateSaved, onError, onSaveStart, onSaveEnd, clearReport, mark, value: local.value };

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      seq.current++;
    };
  }, []);
  // another report: forget any save of the old one, so `saving` cannot stay true
  useEffect(() => {
    seq.current++;
    setStatus(IDLE(reportId));
  }, [reportId]);

  // follow the parent when it hands us a new state (new report, reload)
  let value = local.value;
  if (local.from !== curation) {
    setLocal({ from: curation, value: curation });
    value = curation;
  }
  const current: Status = status.id === reportId ? status : IDLE(reportId);
  const saving = current.saving;
  const excluded = reportStatus === "excluded";
  const internalOnly = value.internal_only;

  /** The server may have saved even though the answer never came: ask it, and follow it. */
  const resync = (requestId: number, mine: number, noticeMark: number): Promise<void> => {
    return withTimeout((signal) => apiFetch<ReportCuration>(`/api/reports/${requestId}/curation`, { signal }))
      .then((data) => {
        if (!mounted.current || idRef.current !== requestId || seq.current !== mine) {
          // the row was left: it cannot change, but the parent's list may now be out of date
          latest.current.onLateSaved?.(requestId, data.curation);
          return;
        }
        if (sameState(data.curation, latest.current.value)) return;
        setLocal((p) => ({ from: p.from, value: data.curation }));
        latest.current.clearReport(requestId, noticeMark); // the server did save: the notices up to this check
        latest.current.onSaved?.(data.curation);
      })
      .catch((err) => {
        console.error("[curation]", requestId, "resync failed", err);
        if (!mounted.current || idRef.current !== requestId || seq.current !== mine) return;
        // we could not check: tell the user the shown value may be old
        setStatus((s) =>
          s.id === requestId && s.error && !s.error.endsWith(RESYNC_FAILED)
            ? { ...s, error: `${s.error} ${RESYNC_FAILED}` }
            : s,
        );
      });
  };

  const save = (path: string, body: Record<string, unknown>) => {
    const requestId = reportId;
    const mine = ++seq.current;
    // notices that exist now are older than this save; a newer failure must survive this save's late success
    const noticeMark = latest.current.mark();
    setStatus({ id: requestId, saving: true, error: null, warnings: [] });
    // the parent hears exactly once that this save is over, whatever way it ends
    let over = false;
    const end = () => {
      if (over) return;
      over = true;
      latest.current.onSaveEnd?.(requestId);
    };
    latest.current.onSaveStart?.(requestId);
    withTimeout((signal) =>
      apiFetch<CurationWriteResult>(`/api/reports/${requestId}/${path}`, { method: "PUT", json: body, signal }),
    )
      .then((res) => {
        latest.current.clearReport(requestId, noticeMark); // saved: the older notices of this report are out of date
        // the user moved to another report (or left) while this was saving: the answer does not change what
        // is shown (wrong-row protection), but the parent hears that the server did save
        if (!mounted.current || idRef.current !== requestId || seq.current !== mine) {
          latest.current.onLateSaved?.(requestId, res.curation);
          end();
          return;
        }
        setLocal((p) => ({ from: p.from, value: res.curation }));
        setStatus({ id: requestId, saving: false, error: null, warnings: res.warnings });
        for (const w of res.warnings) console.warn("[curation]", requestId, w);
        latest.current.onSaved?.(res.curation);
        end();
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) {
          if (mounted.current && seq.current === mine) setStatus(IDLE(requestId)); // the auth provider goes to /login
          end();
          return;
        }
        const message = failureMessage(err);
        console.error("[curation]", requestId, path, message);
        // no answer at all (status 0): we do not know whether it was saved
        const lost = err instanceof ApiError && err.status === 0;
        if (lost) latest.current.onError?.(requestId, message, "unconfirmed");
        else latest.current.onError?.(requestId, message);
        if (mounted.current && idRef.current === requestId && seq.current === mine) {
          setStatus({ id: requestId, saving: false, error: message, warnings: [] });
        }
        // A lost answer: the save is over only when the check has told whether the server saved. This also
        // runs for a row that was left: the check then reports to onLateSaved, so the parent's list is not stale.
        if (lost) void resync(requestId, mine, latest.current.mark()).finally(end);
        else end();
      });
  };

  const chooseDecision = (decision: Decision) => {
    if (decision === value.decision || saving) return;
    save("decision", { decision });
  };

  const chooseField = (field: "library" | "category", picked: string) => {
    if (saving) return;
    save("classification", { [field]: picked === AUTO ? null : picked });
  };

  // An internal-only report is always Internal Insight: never offer or show Public source for it.
  const library = internalOnly
    ? {
        value: INTERNAL,
        auto: INTERNAL,
        user: value.library.user === null ? null : INTERNAL,
      }
    : value.library;
  const libraryOptions: readonly string[] = internalOnly ? [INTERNAL] : LIBRARIES;

  const btn =
    "px-2.5 py-1 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 disabled:cursor-not-allowed disabled:opacity-50 aria-disabled:cursor-wait aria-disabled:opacity-60";
  const select =
    "rounded-md border border-slate-300 bg-white px-2 py-1 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 aria-disabled:cursor-wait aria-disabled:opacity-60";

  return (
    <div data-testid="curation-controls" data-report-id={reportId} className={compact ? "space-y-1.5" : "space-y-3"}>
      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label="決定" className="inline-flex overflow-hidden rounded-md border border-slate-300">
          {DECISION_BUTTONS.map((d) => {
            const pressed = value.decision === d.value;
            const blocked = d.value === "adopted" && excluded;
            return (
              <button
                key={d.value}
                type="button"
                aria-pressed={pressed}
                // while saving: aria-disabled, not disabled, so the keyboard focus stays on the button
                aria-disabled={saving || undefined}
                disabled={blocked}
                title={blocked ? EXCLUDED_NOTE : undefined}
                onClick={() => chooseDecision(d.value)}
                className={`${btn} ${pressed ? "bg-sky-700 text-white" : "bg-white text-slate-700 hover:bg-slate-100"}`}
              >
                {d.label}
              </button>
            );
          })}
        </div>
        {/* always mounted, so screen readers announce what appears in it */}
        <div role="status" aria-live="polite" className={current.warnings.length > 0 ? "basis-full" : undefined}>
          {saving && <span className="text-sm text-slate-600">儲存中…</span>}
          {current.warnings.length > 0 && (
            <ul aria-label="儲存提醒" className="space-y-1">
              {current.warnings.map((w, i) => (
                <li key={i} className="rounded-md border border-orange-300 bg-orange-50 p-2 text-sm text-orange-900">
                  {w}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      {excluded && <p className="text-xs text-slate-500">{EXCLUDED_NOTE}</p>}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
        <FieldSelect
          label="文件庫"
          compact={compact}
          field={library}
          options={libraryOptions}
          saving={saving}
          className={select}
          onPick={(v) => chooseField("library", v)}
        />
        <FieldSelect
          label="子資料夾"
          compact={compact}
          field={value.category}
          options={CATEGORIES}
          saving={saving}
          className={select}
          onPick={(v) => chooseField("category", v)}
        />
      </div>

      {current.error && (
        <p role="alert" className="rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900">
          {current.error}
        </p>
      )}
    </div>
  );
}

function FieldSelect({
  label,
  compact,
  field,
  options,
  saving,
  className,
  onPick,
}: {
  label: string;
  compact: boolean;
  field: { value: string | null; auto: string | null; user: string | null };
  options: readonly string[];
  saving: boolean;
  className: string;
  onPick: (value: string) => void;
}) {
  return (
    <div className="inline-flex items-center gap-1.5">
      {!compact && (
        <span aria-hidden="true" className="text-sm text-slate-500">
          {label}
        </span>
      )}
      <select
        aria-label={label}
        autoComplete="off"
        // controlled: after a failed save React puts the old value back
        value={field.user ?? AUTO}
        // aria-disabled, not disabled: the focus stays; changes are ignored while saving
        aria-disabled={saving || undefined}
        className={className}
        onChange={(e) => onPick(e.target.value)}
      >
        <option value={AUTO}>自動（{field.auto ?? "無"}）</option>
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
      {field.user !== null && <ManualMark auto={field.auto} />}
    </div>
  );
}
