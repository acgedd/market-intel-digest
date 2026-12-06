import { useState } from "react";
import { ApiError, apiDownload, saveBlob } from "../lib/api";
import { translate, useT } from "../lib/i18n";
import { BTN_STRONG } from "../lib/ui";

type ExportState =
  | { status: "idle" }
  | { status: "running" }
  | { status: "done"; count: number | null; warning: string | null }
  | { status: "error"; message: string };

function warningText(warning: string): string {
  return warning === "activity-log-failed" ? translate("curate.export_log_failed") : translate("curate.export_warning", { warning });
}

/**
 * "Export N adopted reports (zip)". `adoptedTotal` is what the export contains (all adopted reports, whatever the
 * page filters are); null = not known yet. The download goes through fetch so every failure shows on screen.
 */
export function ExportButton({ adoptedTotal }: { adoptedTotal: number | null }) {
  const t = useT();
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
        message: err instanceof ApiError ? err.message : translate("curate.export_download_failed"),
      });
    }
  };

  return (
    <div className="flex flex-col items-end gap-1 text-right" data-testid="export-box">
      <button
        type="button"
        disabled={disabled}
        onClick={run}
        className={`${BTN_STRONG} px-3 py-1.5 text-sm`}
      >
        {running
          ? t("curate.export_running")
          : adoptedTotal === null
            ? t("curate.export_button_unknown")
            : t("curate.export_button", { n: adoptedTotal })}
      </button>
      {empty && !running && <p className="text-xs text-fg-sub">{t("curate.export_none")}</p>}
      <p className="text-xs text-fg-sub">{t("curate.export_note")}</p>
      <div aria-live="polite">
        {state.status === "done" && (
          <>
            <p className="text-sm text-fg" data-testid="export-done">
              {state.count === null ? t("curate.export_done") : t("curate.export_done_count", { n: state.count })}
            </p>
            {state.warning && (
              <p role="status" className="text-sm text-warn" data-testid="export-warning">
                {warningText(state.warning)}
              </p>
            )}
          </>
        )}
        {state.status === "error" && (
          <p role="alert" className="text-sm text-danger" data-testid="export-error">
            {t("curate.export_failed", { message: state.message })}
          </p>
        )}
      </div>
    </div>
  );
}
