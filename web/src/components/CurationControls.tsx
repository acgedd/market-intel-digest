import { useEffect, useRef, useState } from "react";
import { ApiError, apiFetch } from "../lib/api";
import type { Curation, CurationWriteResult, Decision } from "../lib/types";

/**
 * 挑選與歸類 controls for one report: 採用 / 不採用 / 未決定 buttons plus the 文件庫 and 子資料夾 selects.
 * Used by the report detail page and the curate list rows. Every click saves at once
 * (PUT decision / classification); the screen changes only after the server answered.
 */

export const EXCLUDED_NOTE = "已被系統排除，不能採用";
export const BUSY_NOT_SAVED = "系統忙碌（可能正在跑品質檢查），這次沒有儲存，請稍後再試";
export const AUTO = "auto";

const LIBRARY_OPTIONS = ["Public source", "Internal Insight"] as const;
const CATEGORY_OPTIONS = ["Market Trend", "Competitors", "Technology", "Exhibition"] as const;

const DECISIONS: { value: Decision; label: string }[] = [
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

export function CurationControls({ reportId, curation, reportStatus, compact = false, onSaved }: CurationControlsProps) {
  const [local, setLocal] = useState({ from: curation, value: curation });
  const [status, setStatus] = useState<Status>(IDLE(reportId));
  const idRef = useRef(reportId);
  const mounted = useRef(true);
  idRef.current = reportId;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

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

  const save = (path: string, body: Record<string, unknown>) => {
    const requestId = reportId;
    setStatus({ id: requestId, saving: true, error: null, warnings: [] });
    apiFetch<CurationWriteResult>(`/api/reports/${requestId}/${path}`, { method: "PUT", json: body })
      .then((res) => {
        // the user moved to another report (or left) while this was saving: drop the answer
        if (!mounted.current || idRef.current !== requestId) return;
        setLocal({ from: curation, value: res.curation });
        setStatus({ id: requestId, saving: false, error: null, warnings: res.warnings });
        for (const w of res.warnings) console.warn("[curation]", requestId, w);
        onSaved?.(res.curation);
      })
      .catch((err) => {
        if (!mounted.current || idRef.current !== requestId) return;
        if (err instanceof ApiError && err.status === 401) {
          setStatus(IDLE(requestId)); // the auth provider goes to /login
          return;
        }
        const message = failureMessage(err);
        console.error("[curation]", requestId, path, message);
        setStatus({ id: requestId, saving: false, error: message, warnings: [] });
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

  const btn = "px-2.5 py-1 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 disabled:cursor-not-allowed disabled:opacity-50";
  const select =
    "rounded-md border border-slate-300 bg-white px-2 py-1 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 disabled:cursor-wait disabled:opacity-60";

  return (
    <div data-testid="curation-controls" data-report-id={reportId} className={compact ? "space-y-1.5" : "space-y-3"}>
      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label="決定" className="inline-flex overflow-hidden rounded-md border border-slate-300">
          {DECISIONS.map((d) => {
            const pressed = value.decision === d.value;
            const blocked = d.value === "adopted" && excluded;
            return (
              <button
                key={d.value}
                type="button"
                aria-pressed={pressed}
                disabled={saving || blocked}
                title={blocked ? EXCLUDED_NOTE : undefined}
                onClick={() => chooseDecision(d.value)}
                className={`${btn} ${pressed ? "bg-sky-700 text-white" : "bg-white text-slate-700 hover:bg-slate-100"}`}
              >
                {d.label}
              </button>
            );
          })}
        </div>
        {saving && (
          <span role="status" className="text-sm text-slate-600">
            儲存中…
          </span>
        )}
      </div>
      {excluded && <p className="text-xs text-slate-500">{EXCLUDED_NOTE}</p>}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
        <FieldSelect
          label="文件庫"
          compact={compact}
          field={value.library}
          options={internalOnly ? LIBRARY_OPTIONS.filter((o) => o !== "Public source") : LIBRARY_OPTIONS}
          disabled={saving}
          className={select}
          onPick={(v) => chooseField("library", v)}
        />
        <FieldSelect
          label="子資料夾"
          compact={compact}
          field={value.category}
          options={CATEGORY_OPTIONS}
          disabled={saving}
          className={select}
          onPick={(v) => chooseField("category", v)}
        />
      </div>

      {current.error && (
        <p role="alert" className="rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900">
          {current.error}
        </p>
      )}
      {current.warnings.length > 0 && (
        <ul role="status" aria-label="儲存提醒" className="space-y-1">
          {current.warnings.map((w, i) => (
            <li key={i} className="rounded-md border border-orange-300 bg-orange-50 p-2 text-sm text-orange-900">
              {w}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FieldSelect({
  label,
  compact,
  field,
  options,
  disabled,
  className,
  onPick,
}: {
  label: string;
  compact: boolean;
  field: { value: string | null; auto: string | null; user: string | null };
  options: readonly string[];
  disabled: boolean;
  className: string;
  onPick: (value: string) => void;
}) {
  const manual = field.user !== null;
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
        disabled={disabled}
        className={className}
        onChange={(e) => onPick(e.target.value)}
      >
        <option value={AUTO}>自動（{field.auto ?? "無"}）</option>
        {(field.user !== null && !options.includes(field.user) ? [...options, field.user] : options).map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
      {manual && (
        <span
          title={`自動值：${field.auto ?? "無"}`}
          className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-xs text-amber-900"
        >
          人工
        </span>
      )}
    </div>
  );
}
