import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { formatDateTime } from "../lib/format";
import { useNotices } from "../lib/notices";
import type { Curation, CurationHistoryRow, ReportCuration } from "../lib/types";
import { CurationControls } from "./CurationControls";

/** The 挑選與歸類 section of the report detail page: the controls plus the change history. */

const FIELD_LABEL: Record<string, string> = { decision: "決定", library: "文件庫", category: "子資料夾" };
const DECISION_LABEL: Record<string, string> = { adopted: "採用", rejected: "不採用", undecided: "未決定" };

/** null means "no value": 未決定 for the decision, 自動 for the other two fields. */
export function historyValue(field: string, value: string | null): string {
  if (field === "decision") return value === null ? "未決定" : (DECISION_LABEL[value] ?? value);
  return value === null ? "自動" : value;
}

type Load =
  | { status: "loading" }
  | { status: "ok"; curation: Curation; history: CurationHistoryRow[]; historyError: boolean }
  | { status: "error"; message: string };

export function CurationPanel({ reportId, reportStatus }: { reportId: number; reportStatus: string | null }) {
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [reload, setReload] = useState(0);
  const { pushError } = useNotices();
  const seq = useRef(0); // one number per request; only the newest answer is used
  const acRef = useRef<AbortController | null>(null);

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
          setLoad({ status: "ok", curation: data.curation, history: data.history, historyError: false });
        })
        .catch((err) => {
          if (isAbort(err) || mine !== seq.current) return;
          if (err instanceof ApiError && err.status === 401) return;
          if (quiet) {
            console.error("[curation]", reportId, "history refresh failed", err);
            setLoad((s) => (s.status === "ok" ? { ...s, historyError: true } : s));
            return;
          }
          const message = err instanceof ApiError ? err.message : "發生未預期的錯誤";
          console.error("[curation]", reportId, "load failed", message);
          setLoad({ status: "error", message });
        });
    },
    [reportId],
  );

  useEffect(() => {
    setLoad({ status: "loading" });
    fetchCuration(false);
    return () => {
      seq.current++; // nothing that is still on its way may change the screen
      acRef.current?.abort();
    };
  }, [fetchCuration, reload]);

  // after a save: show the new state at once, then fetch it again with the history (quietly, no loading flash)
  const saved = useCallback(
    (curation: Curation) => {
      setLoad((s) => (s.status === "ok" ? { ...s, curation } : s));
      fetchCuration(true);
    },
    [fetchCuration],
  );

  return (
    <section className="mt-6" data-testid="curation-panel" aria-labelledby="curation-heading">
      <h2 id="curation-heading" className="mb-2 text-base font-semibold">
        挑選與歸類
      </h2>
      <div className="rounded-lg border border-slate-200 bg-white p-4">
        {load.status === "loading" && (
          <p role="status" className="text-sm text-slate-500">
            挑選與歸類載入中…
          </p>
        )}
        {load.status === "error" && (
          <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-900">
            <p>挑選與歸類載入失敗：{load.message}</p>
            <button
              type="button"
              onClick={() => setReload((n) => n + 1)}
              className="mt-2 rounded-md border border-red-400 bg-white px-3 py-1 text-red-900 hover:bg-red-100"
            >
              重試
            </button>
          </div>
        )}
        {load.status === "ok" && (
          <>
            <CurationControls
              reportId={reportId}
              curation={load.curation}
              reportStatus={reportStatus}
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
  return (
    <div className="mt-4 border-t border-slate-100 pt-3">
      {/* outside <details>: it must be seen while the history is closed */}
      {refreshFailed && (
        <p role="status" className="mb-2 text-sm text-orange-800">
          已儲存，但修改紀錄沒有更新，請重新整理頁面。
        </p>
      )}
      <details data-testid="curation-history">
        <summary className="cursor-pointer text-sm text-slate-700">修改紀錄（{rows.length}）</summary>
        {rows.length === 0 ? (
          <p className="mt-2 text-sm text-slate-500">還沒有修改紀錄。</p>
        ) : (
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[520px] text-left text-sm">
              <thead className="text-xs text-slate-600">
                <tr>
                  <th className="px-2 py-1 font-medium">時間</th>
                  <th className="px-2 py-1 font-medium">欄位</th>
                  <th className="px-2 py-1 font-medium">修改</th>
                  <th className="px-2 py-1 font-medium">帳號</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((h, i) => (
                  <tr key={i} data-testid="history-row" className="border-t border-slate-100">
                    <td className="whitespace-nowrap px-2 py-1">{formatDateTime(h.changed_at)}</td>
                    <td className="px-2 py-1">{FIELD_LABEL[h.field] ?? h.field}</td>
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
