import { useEffect, useRef, useState } from "react";
import { ApiError, apiFetch } from "../lib/api";
import { SAVE_TIMEOUT_MS, TIMEOUT_MESSAGE, withTimeout } from "../lib/timeout";
import { ACCESS_LABEL_KEYS, ACCESS_VALUES, CONTENT_TYPES, CONTENT_TYPE_LABELS, LIBRARIES } from "../lib/curateFilters";
import { translate, useT, type MessageKey } from "../lib/i18n";
import { useNotices, type NoticeKind } from "../lib/notices";
import { useToasts, type ToastKind } from "../lib/toasts";
import { CATEGORIES } from "../lib/reportFilters";
import type { Curation, CurationWriteResult, Decision, Library, ReportCuration } from "../lib/types";
import { ALERT_DANGER, ALERT_WARN, INPUT, SEG_ON } from "../lib/ui";
import { ManualMark } from "./ManualMark";
import SavedTick from "./SavedTick";

/**
 * Review & Classify controls for one report: Adopt / Reject / Undecided buttons, the Library, Subfolder, Type and Access
 * selects, and 不下載 for a Full Report that asks for personal data.
 * Used by the report detail page and the curate list rows. Every click saves at once
 * (PUT decision / classification); the screen changes only after the server answered.
 */

export const AUTO = "auto";

/**
 * True when the server state has the change this save asked for. A check after a lost answer uses it: a state
 * that differs for another reason (a change from another tab) must not show this save's success.
 */
function hasChange(path: string, body: Record<string, unknown>, curation: Curation): boolean {
  if (path === "decision") return curation.decision === body.decision;
  return Object.entries(body).every(([field, picked]) =>
    field === "library"
      ? curation.library.user === picked
      : field === "category"
        ? curation.category.user === picked
        : field === "content_type"
          ? curation.content_type?.user === picked
          : field === "report_access"
            ? curation.report_access?.user === picked
            : field === "skip_download"
              ? (curation.skip_download ?? false) === picked
              : false,
  );
}

/** The success toast of a saved change (motion.feature M-01, M-05): the decision it now has, or a classification. */
function savedKind(path: string, curation: Curation): ToastKind {
  if (path !== "decision") return "classify";
  return curation.decision === "adopted" ? "adopt" : curation.decision === "rejected" ? "reject" : "undecided";
}

const INTERNAL: Library = "Internal Insight";

// The timeout helper lives in lib/timeout.ts (shared with the newsletter page); re-exported for existing importers.
export { SAVE_TIMEOUT_MS, TIMEOUT_MESSAGE };

/** A request that times out fails as ApiError(0), which takes the "unconfirmed" + resync path. */
const withSaveTimeout = <T,>(run: (signal: AbortSignal) => Promise<T>): Promise<T> =>
  withTimeout(run, SAVE_TIMEOUT_MS, "curation");

// Button wording (Adopt), not the filter wording (Adopted) of curateFilters.ts.
const DECISION_BUTTONS: { value: Decision; labelKey: MessageKey }[] = [
  { value: "adopted", labelKey: "curate.decision_adopt" },
  { value: "rejected", labelKey: "curate.decision_reject" },
  { value: "undecided", labelKey: "curate.decision_undecided" },
];

export interface CurationControlsProps {
  reportId: number;
  /** The current state. When this object changes (new report or the parent reloaded) the controls follow it. */
  curation: Curation;
  /** The report's status ("excluded" cannot be adopted). */
  reportStatus: string | null;
  /** Tighter layout for list rows: no visible field labels. */
  compact?: boolean;
  /** The report has a saved PDF: nothing is left to download, so 不下載 is not offered. */
  hasPdf?: boolean;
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
  if (err instanceof ApiError) return err.status === 503 ? translate("curate.busy_not_saved") : err.message;
  return translate("curate.unexpected");
}

/** True when `message` already ends with the "may be out of date" sentence (in either language, in case the language changed meanwhile). */
function hasResyncNote(message: string): boolean {
  return (["zh-Hant", "en"] as const).some((lang) => message.endsWith(translate("curate.resync_failed", undefined, lang)));
}

function sameState(a: Curation, b: Curation): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function CurationControls({
  reportId,
  curation,
  reportStatus,
  compact = false,
  hasPdf = false,
  onSaved,
  onLateSaved,
  onError,
  onSaveStart,
  onSaveEnd,
}: CurationControlsProps) {
  const t = useT();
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
  const toasts = useToasts();
  // a check next to the control that saved (decision buttons or the selects), plus the toast
  const [ticks, setTicks] = useState({ decision: 0, field: 0 });
  const succeeded = (path: string, curation: Curation) => {
    setTicks((n) => (path === "decision" ? { ...n, decision: n.decision + 1 } : { ...n, field: n.field + 1 }));
    toasts.success(savedKind(path, curation));
  };
  const excluded = reportStatus === "excluded";
  const internalOnly = value.internal_only;

  /** The server may have saved even though the answer never came: ask it, and follow it. */
  const resync = (
    requestId: number,
    mine: number,
    noticeMark: number,
    path: string,
    body: Record<string, unknown>,
  ): Promise<void> => {
    return withSaveTimeout((signal) => apiFetch<ReportCuration>(`/api/reports/${requestId}/curation`, { signal }))
      .then((data) => {
        if (!mounted.current || idRef.current !== requestId || seq.current !== mine) {
          // the row was left: it cannot change, but the parent's list may now be out of date
          latest.current.onLateSaved?.(requestId, data.curation);
          if (hasChange(path, body, data.curation)) toasts.success(savedKind(path, data.curation));
          return;
        }
        if (sameState(data.curation, latest.current.value)) return;
        setLocal((p) => ({ from: p.from, value: data.curation }));
        latest.current.clearReport(requestId, noticeMark); // the server did save: the notices up to this check
        if (hasChange(path, body, data.curation)) succeeded(path, data.curation);
        latest.current.onSaved?.(data.curation);
      })
      .catch((err) => {
        console.error("[curation]", requestId, "resync failed", err);
        if (!mounted.current || idRef.current !== requestId || seq.current !== mine) return;
        // we could not check: tell the user the shown value may be old
        setStatus((s) =>
          s.id === requestId && s.error && !hasResyncNote(s.error)
            ? { ...s, error: `${s.error} ${translate("curate.resync_failed")}` }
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
    withSaveTimeout((signal) =>
      apiFetch<CurationWriteResult>(`/api/reports/${requestId}/${path}`, { method: "PUT", json: body, signal }),
    )
      .then((res) => {
        latest.current.clearReport(requestId, noticeMark); // saved: the older notices of this report are out of date
        // the user moved to another report (or left) while this was saving: the answer does not change what
        // is shown (wrong-row protection), but the parent hears that the server did save
        if (!mounted.current || idRef.current !== requestId || seq.current !== mine) {
          latest.current.onLateSaved?.(requestId, res.curation);
          toasts.success(savedKind(path, res.curation)); // saved after the row was left: the toast still says so
          end();
          return;
        }
        setLocal((p) => ({ from: p.from, value: res.curation }));
        setStatus({ id: requestId, saving: false, error: null, warnings: res.warnings });
        for (const w of res.warnings) console.warn("[curation]", requestId, w);
        succeeded(path, res.curation);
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
        if (lost) void resync(requestId, mine, latest.current.mark(), path, body).finally(end);
        else end();
      });
  };

  const chooseDecision = (decision: Decision) => {
    if (decision === value.decision || saving) return;
    save("decision", { decision });
  };

  const chooseField = (field: "library" | "category" | "content_type" | "report_access", picked: string) => {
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
  // Full report A. The access exists only while the effective type is Full Report (a stored choice stays and comes back).
  const typeField = value.content_type ?? NO_VALUE;
  const accessField = value.report_access ?? NO_VALUE;
  const isFullReport = typeField.value === "full_report";

  // Full report C: 不下載, only while the report still waits for the client to download its PDF by hand.
  const skipped = value.skip_download === true;
  const canSkip = isFullReport && accessField.value === "form_required" && !hasPdf;
  const toggleSkip = () => {
    if (saving) return;
    save("classification", { skip_download: !skipped });
  };

  // Segmented group: one thin border, thin separators; the selected segment is the light one (SEG_ON).
  const btn =
    "px-2.5 py-1 text-sm transition-[background-color] duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-focus disabled:cursor-not-allowed disabled:text-fg-sub aria-disabled:cursor-wait aria-disabled:opacity-60";
  const select = `${INPUT} px-2 py-1 text-sm aria-disabled:cursor-wait aria-disabled:opacity-60`;

  return (
    <div data-testid="curation-controls" data-report-id={reportId} className={compact ? "space-y-1.5" : "space-y-3"}>
      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label={t("curate.decision")} className="inline-flex divide-x divide-line-strong overflow-hidden rounded-md border border-line-strong">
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
                title={blocked ? t("curate.excluded_note") : undefined}
                onClick={() => chooseDecision(d.value)}
                className={`${btn} ${pressed ? SEG_ON : "text-fg enabled:hover:bg-fg/5"}`}
              >
                {t(d.labelKey)}
              </button>
            );
          })}
        </div>
        <SavedTick signal={ticks.decision} />
        {/* always mounted, so screen readers announce what appears in it */}
        <div role="status" aria-live="polite" className={current.warnings.length > 0 ? "basis-full" : undefined}>
          {saving && <span className="text-sm text-fg-sub">{t("curate.saving")}</span>}
          {current.warnings.length > 0 && (
            <ul aria-label={t("curate.save_notes")} className="space-y-1">
              {current.warnings.map((w, i) => (
                <li key={i} className={ALERT_WARN}>
                  {w}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      {excluded && <p className="text-xs text-fg-sub">{t("curate.excluded_note")}</p>}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
        <FieldSelect
          label={t("curate.library")}
          compact={compact}
          field={library}
          options={libraryOptions}
          saving={saving}
          className={select}
          onPick={(v) => chooseField("library", v)}
        />
        <FieldSelect
          label={t("curate.subfolder")}
          compact={compact}
          field={value.category}
          options={CATEGORIES}
          saving={saving}
          className={select}
          onPick={(v) => chooseField("category", v)}
        />
        <FieldSelect
          label={t("curate.type")}
          compact={compact}
          field={typeField}
          options={CONTENT_TYPES}
          optionLabel={(o) => CONTENT_TYPE_LABELS[o as keyof typeof CONTENT_TYPE_LABELS]}
          autoLabel={typeField.auto ? CONTENT_TYPE_LABELS[typeField.auto] : t("curate.type_not_judged")}
          saving={saving}
          className={select}
          onPick={(v) => chooseField("content_type", v)}
        />
        {isFullReport && (
          <FieldSelect
            label={t("curate.access")}
            compact={compact}
            field={accessField}
            options={ACCESS_VALUES}
            optionLabel={(o) => t(ACCESS_LABEL_KEYS[o as keyof typeof ACCESS_LABEL_KEYS])}
            autoLabel={accessField.auto ? t(ACCESS_LABEL_KEYS[accessField.auto]) : t("access.unknown")}
            saving={saving}
            className={select}
            onPick={(v) => chooseField("report_access", v)}
          />
        )}
        {canSkip && (
          <button
            type="button"
            data-testid="skip-download-toggle"
            aria-pressed={skipped}
            aria-disabled={saving || undefined}
            onClick={toggleSkip}
            className={`rounded-md border border-line-strong ${btn} ${skipped ? SEG_ON : "text-fg enabled:hover:bg-fg/5"}`}
          >
            {t("curate.skip_download")}
          </button>
        )}
        <SavedTick signal={ticks.field} />
      </div>

      {current.error && (
        <p role="alert" className={ALERT_DANGER}>
          {current.error}
        </p>
      )}
    </div>
  );
}

const NO_VALUE = { value: null, auto: null, user: null };

function FieldSelect({
  label,
  compact,
  field,
  options,
  optionLabel,
  autoLabel,
  saving,
  className,
  onPick,
}: {
  label: string;
  compact: boolean;
  field: { value: string | null; auto: string | null; user: string | null };
  options: readonly string[];
  /** The shown text of an option value (default: the value itself). */
  optionLabel?: (option: string) => string;
  /** The shown text of the automatic value in the first option (default: the value itself). */
  autoLabel?: string;
  saving: boolean;
  className: string;
  onPick: (value: string) => void;
}) {
  const t = useT();
  return (
    <div className="inline-flex items-center gap-1.5">
      {!compact && (
        <span aria-hidden="true" className="text-sm text-fg-sub">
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
        <option value={AUTO}>{t("curate.auto_option", { value: autoLabel ?? field.auto ?? t("curate.none") })}</option>
        {options.map((o) => (
          <option key={o} value={o}>
            {optionLabel ? optionLabel(o) : o}
          </option>
        ))}
      </select>
      {field.user !== null && <ManualMark auto={autoLabel ?? field.auto} />}
    </div>
  );
}
