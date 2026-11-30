import { useState } from "react";
import { ApiError, apiDownload, saveBlob } from "../lib/api";

type ExportState =
  | { status: "idle" }
  | { status: "running" }
  | { status: "done"; count: number | null; warning: string | null }
  | { status: "error"; message: string };

const ACTIVITY_LOG_FAILED = "檔案已下載，但動態紀錄沒有寫進去";

function warningText(warning: string): string {
  return warning === "activity-log-failed" ? ACTIVITY_LOG_FAILED : `檔案已下載，但伺服器回報警告：${warning}`;
}

/**
 * 「匯出已採用的 N 篇（zip）」. `adoptedTotal` is what the export contains (all adopted reports, whatever the
 * page filters are); null = not known yet. The download goes through fetch so every failure shows on screen.
 */
export function ExportButton({ adoptedTotal }: { adoptedTotal: number | null }) {
  const [state, setState] = useState<ExportState>({ status: "idle" });
  const running = state.status === "running";
  const empty = adoptedTotal === 0;
  const disabled = running || adoptedTotal === null || empty;

  const run = async () => {
    setState({ status: "running" });
    try {
      const result = await apiDownload("/api/curation/export");
      saveBlob(result.blob, result.filename);
      setState({ status: "done", count: result.count, warning: result.warning });
    } catch (err) {
      console.error("[export]", err);
      setState({
        status: "error",
        message: err instanceof ApiError ? err.message : "下載檔案失敗，請再試一次或重新整理頁面",
      });
    }
  };

  return (
    <div className="flex flex-col items-end gap-1 text-right" data-testid="export-box">
      <button
        type="button"
        disabled={disabled}
        onClick={run}
        className="rounded-md bg-sky-700 px-3 py-1.5 text-sm text-white hover:bg-sky-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 disabled:bg-slate-300 disabled:text-slate-600"
      >
        {running ? "匯出中…" : adoptedTotal === null ? "匯出已採用的報告（zip）" : `匯出已採用的 ${adoptedTotal} 篇（zip）`}
      </button>
      {empty && !running && <p className="text-xs text-slate-600">還沒有採用任何報告</p>}
      <p className="text-xs text-slate-500">匯出全部已採用的報告，不受篩選影響</p>
      <div aria-live="polite">
        {state.status === "done" && (
          <>
            <p className="text-sm text-emerald-800" data-testid="export-done">
              {state.count === null ? "已下載" : `已下載 ${state.count} 篇`}
            </p>
            {state.warning && (
              <p role="status" className="text-sm text-orange-700" data-testid="export-warning">
                {warningText(state.warning)}
              </p>
            )}
          </>
        )}
        {state.status === "error" && (
          <p role="alert" className="text-sm text-red-700" data-testid="export-error">
            匯出失敗：{state.message}
          </p>
        )}
      </div>
    </div>
  );
}
