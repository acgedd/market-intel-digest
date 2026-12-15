import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { formatDateTime } from "../lib/format";
import { translate, useT, type MessageKey } from "../lib/i18n";
import { useNotices } from "../lib/notices";
import type { Curation, CurationHistoryRow, ReportCuration } from "../lib/types";
import { ALERT_DANGER, BTN, CARD } from "../lib/ui";
import { CurationControls } from "./CurationControls";

/** The Review & Classify section of the report detail page: the controls plus the change history. */

const FIELD_LABEL: Record<string, MessageKey> = {
  decision: "curate.decision",
  library: "curate.library",
  category: "curate.subfolder",
  skip_download: "curate.skip_download",
};
const DECISION_LABEL: Record<string, MessageKey> = {
  adopted: "curate.decision_adopt",
  rejected: "curate.decision_reject",
  undecided: "curate.decision_undecided",
};

/** null means "no value": Undecided for the decision, Auto for the other two fields (in the language chosen now). */
export function historyValue(field: string, value: string | null): string {
  if (field === "decision") {
    if (value === null) return translate("curate.decision_undecided");
    const key = DECISION_LABEL[value];
    return key ? translate(key) : value;
  }
  // 不下載 is stored as "true" or nothing
  if (field === "skip_download") return translate(value === "true" ? "detail.yes" : "detail.no");
  return value === null ? translate("curate.auto") : value;
}

type Load =
  | { status: "loading" }
  | { status: "ok"; curation: Curation; history: CurationHistoryRow[]; historyError: boolean }
  | { status: "error"; message: string };

export function CurationPanel({ reportId, reportStatus, hasPdf = false }: { reportId: number; reportStatus: string | null; hasPdf?: boolean }) {
  const t = useT();
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [reload, setReload] = useState(0);
  const { pushError } = useNotices();
  const seq = useRef(0); // one number per request; only the newest answer is used
  const acRef = useRef<AbortController | null>(null);
  // the state on screen, and the one that was on screen when the last save answered
  const shown = useRef<Curation | null>(null);
  const beforeSave = useRef<Curation | null>(null);
  shown.current = load.status === "ok" ? load.curation : null;

  /** Load (first time: shows loading) or refresh (after a save: quiet). A newer request cancels the older one. */
  const fetchCuration = useCallback(
    (quiet: boolean) => {
      acRef.current?.abort();
      const ac = new AbortController();
      acRef.current = ac;
      const mine = ++seq.current;
      apiFetch<ReportCuration>(`/api/reports/${reportId}/curation`, { signal: ac.signal })
        .then((data) => {
          if (mine !== seq.current) return;
          // The refresh after a save is for the history. An answer that is exactly the state from before that save
          // was read before the save landed: it never undoes what the save answered (any real change, also one from
          // another tab, has a new `updated_at` and is taken).
          const stale = quiet && beforeSave.current !== null && JSON.stringify(data.curation) === JSON.stringify(beforeSave.current);
          setLoad((s) =>
            stale && s.status === "ok"
              ? { ...s, history: data.history, historyError: false }
              : { status: "ok", curation: data.curation, history: data.history, historyError: false },
          );
        })
        .catch((err) => {
          if (isAbort(err) || mine !== seq.current) return;
          if (err instanceof ApiError && err.status === 401) return;
          if (quiet) {
            console.error("[curation]", reportId, "history refresh failed", err);
            setLoad((s) => (s.status === "ok" ? { ...s, historyError: true } : s));
            return;
          }
          const message = err instanceof ApiError ? err.message : translate("curate.unexpected");
          console.error("[curation]", reportId, "load failed", message);
          setLoad({ status: "error", message });
        });
    },
    [reportId],
  );

  useEffect(() => {
    setLoad({ status: "loading" });
    beforeSave.current = null;
    fetchCuration(false);
    return () => {
      seq.current++; // nothing that is still on its way may change the screen
      acRef.current?.abort();
    };
  }, [fetchCuration, reload]);

  // after a save: show the new state at once, then fetch it again with the history (quietly, no loading flash)
  const saved = useCallback(
    (curation: Curation) => {
      beforeSave.current = shown.current;
      setLoad((s) => (s.status === "ok" ? { ...s, curation } : s));
      fetchCuration(true);
    },
    [fetchCuration],
  );

  return (
    <section className="mt-6" data-testid="curation-panel" aria-labelledby="curation-heading">
      <h2 id="curation-heading" className="mb-2 text-base font-semibold">
        {t("nav.curate")}
      </h2>
      <div className={CARD}>
        {load.status === "loading" && (
          <p role="status" className="text-sm text-fg-sub">
            {t("curate.panel_loading")}
          </p>
        )}
        {load.status === "error" && (
          <div role="alert" className={ALERT_DANGER}>
            <p>{t("curate.panel_load_failed", { message: load.message })}</p>
            <button
              type="button"
              onClick={() => setReload((n) => n + 1)}
              className={`${BTN} mt-2 px-3 py-1`}
            >
              {t("common.retry")}
            </button>
          </div>
        )}
        {load.status === "ok" && (
          <>
            <CurationControls
              reportId={reportId}
              curation={load.curation}
              reportStatus={reportStatus}
              hasPdf={hasPdf}
              onSaved={saved}
              // also when it fails after the user left this page: the notice lives in the Layout
              onError={pushError}
            />
            <History rows={load.history} refreshFailed={load.historyError} />
          </>
        )}
      </div>
    </section>
  );
}

function History({ rows, refreshFailed }: { rows: CurationHistoryRow[]; refreshFailed: boolean }) {
  const t = useT();
  return (
    <div className="mt-4 border-t border-line pt-3">
      {/* outside <details>: it must be seen while the history is closed */}
      {refreshFailed && (
        <p role="status" className="mb-2 text-sm text-warn">
          {t("curate.history_stale")}
        </p>
      )}
      <details data-testid="curation-history">
        <summary className="cursor-pointer text-sm text-fg">{t("curate.history_title", { n: rows.length })}</summary>
        {rows.length === 0 ? (
          <p className="mt-2 text-sm text-fg-sub">{t("curate.history_empty")}</p>
        ) : (
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[520px] text-left text-sm">
              <thead className="text-xs text-fg-sub">
                <tr>
                  <th className="px-2 py-1 font-medium">{t("curate.history_time")}</th>
                  <th className="px-2 py-1 font-medium">{t("curate.history_field")}</th>
                  <th className="px-2 py-1 font-medium">{t("curate.history_change")}</th>
                  <th className="px-2 py-1 font-medium">{t("curate.history_user")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((h, i) => (
                  <tr key={i} data-testid="history-row" className="border-t border-line">
                    <td className="whitespace-nowrap px-2 py-1 tabular-nums">{formatDateTime(h.changed_at)}</td>
                    <td className="px-2 py-1">{FIELD_LABEL[h.field] ? t(FIELD_LABEL[h.field]) : h.field}</td>
                    <td className="px-2 py-1">
                      {historyValue(h.field, h.old_value)} → {historyValue(h.field, h.new_value)}
                    </td>
                    <td className="px-2 py-1">{h.changed_by}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </details>
    </div>
  );
}
