import PageTitle from "../components/PageTitle";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { EmptyState, ErrorState, LoadingBlock } from "../components/StateViews";
import { addNewer, addOlder, aiCallCost, MAX_ROWS } from "../lib/activityBuffer";
import { ActivityStream, type AuthCheck, type StreamStatus } from "../lib/activityStream";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { useAuth } from "../lib/auth";
import { activityReason } from "../lib/activityText";
import { formatCost, formatDateTime, formatInt, formatTime } from "../lib/format";
import { translate, useLang, useT, type MessageKey } from "../lib/i18n";
import { stepName } from "../lib/steps";
import type { ActivityPage as ActivityPageData, ActivityRow, RunSummary, SettingsBudget, SettingsState } from "../lib/types";
import { BudgetBanner } from "../components/BudgetBanner";
import { BTN, BTN_STRONG, CARD, CHIP, CHIP_DANGER, CHIP_WARN, FOCUS_RING, INPUT } from "../lib/ui";

const PAGE = 100;
const RUN_ID = /^[0-9a-fA-F]{1,32}$/;
const SCROLLED = 200;

async function checkAuth(): Promise<AuthCheck> {
  try {
    await apiFetch("/api/auth/me", { skipAuthRedirect: true });
    return "ok";
  } catch (err) {
    return err instanceof ApiError && err.status === 401 ? "unauthorized" : "unknown";
  }
}

/** Is the backend still answering? Public endpoint, so it does not extend the login. */
async function probe(): Promise<boolean> {
  try {
    const res = await fetch("/api/health", { headers: { Accept: "application/json" }, credentials: "same-origin" });
    if (!res.ok) return false;
    const data = (await res.json()) as { ok?: unknown };
    return data.ok === true;
  } catch {
    return false;
  }
}

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : translate("common.unexpected_error");
}

function query(params: Record<string, string | number | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined) q.set(k, String(v));
  return q.toString();
}

const STATUS_VIEW = {
  connecting: { key: "activity.status_connecting", cls: CHIP_WARN },
  open: { key: "activity.status_open", cls: CHIP },
  reconnecting: { key: "activity.status_reconnecting", cls: CHIP_WARN },
  failed: { key: "activity.status_failed", cls: CHIP_DANGER },
} as const satisfies Record<StreamStatus, { key: MessageKey; cls: string }>;

export default function ActivityPage() {
  const t = useT();
  const auth = useAuth();
  const expire = useRef(auth.expire);
  useEffect(() => {
    expire.current = auth.expire;
  }, [auth.expire]);
  const [searchParams, setSearchParams] = useSearchParams();
  const rawRun = searchParams.get("run");
  const runId = rawRun && RUN_ID.test(rawRun) ? rawRun : null;
  const errorsOnly = searchParams.get("errors") === "1";

  const [rows, setRows] = useState<ActivityRow[]>([]);
  const [load, setLoad] = useState<{ status: "loading" | "ok" | "error"; message?: string }>({ status: "loading" });
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [conn, setConn] = useState<{ status: StreamStatus; detail?: string }>({ status: "connecting" });
  const [liveCost, setLiveCost] = useState(0);
  const [newCount, setNewCount] = useState(0);
  const [older, setOlder] = useState<{ status: "idle" | "loading" | "done" | "error"; message?: string }>({
    status: "idle",
  });
  const [reload, setReload] = useState(0);
  const stream = useRef<ActivityStream | null>(null);
  const [budget, setBudget] = useState<SettingsBudget | null>(null);

  // Once per visit: is the monthly AI budget used up? A failure here must not block the page.
  useEffect(() => {
    const ac = new AbortController();
    apiFetch<SettingsState>("/api/settings", { signal: ac.signal })
      .then((s) => setBudget(s.budget))
      .catch((err) => {
        if (isAbort(err)) return;
        console.error("[activity] budget status failed", err);
      });
    return () => ac.abort();
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    let cancelled = false;
    setRows([]);
    setLoad({ status: "loading" });
    setLiveCost(0);
    setNewCount(0);
    setOlder({ status: "idle" });
    setConn({ status: "connecting" });

    (async () => {
      try {
        const runList = await apiFetch<RunSummary[]>("/api/activity/runs", { signal: ac.signal }).catch((err) => {
          if (isAbort(err) || (err instanceof ApiError && err.status === 401)) throw err;
          setRunsError(translate("activity.runs_failed", { message: messageOf(err) }));
          return [] as RunSummary[];
        });
        if (cancelled) return;
        setRuns(runList);
        const first = await apiFetch<ActivityPageData>(
          `/api/activity?${query({ page_size: PAGE, run_id: runId, status: errorsOnly ? "error" : null })}`,
          { signal: ac.signal },
        );
        let afterId: number | null = first.items[0]?.id ?? null;
        if (errorsOnly) {
          // The stream must continue after the newest row of any status, not the newest error.
          const latest = await apiFetch<ActivityPageData>(`/api/activity?${query({ page_size: 1, run_id: runId })}`, {
            signal: ac.signal,
          });
          afterId = latest.items[0]?.id ?? afterId;
        }
        if (cancelled) return;
        setRows(addOlder([], first.items));
        setLoad({ status: "ok" });
        if (first.items.length < PAGE || first.total <= PAGE) setOlder({ status: "done" });

        const s = new ActivityStream({
          runId,
          afterId,
          checkAuth,
          probe,
          onStatus: (status, detail) => setConn({ status, detail }),
          onLogout: () => expire.current(),
          onRow: (row) => {
            setLiveCost((c) => c + aiCallCost(row));
            if (errorsOnly && row.status !== "error") return;
            setRows((r) => addNewer(r, [row]));
            if (window.scrollY > SCROLLED) setNewCount((n) => n + 1);
          },
        });
        stream.current = s;
        s.start();
      } catch (err) {
        if (cancelled || isAbort(err)) return;
        if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
        setLoad({ status: "error", message: messageOf(err) });
      }
    })();

    return () => {
      cancelled = true;
      ac.abort();
      stream.current?.stop();
      stream.current = null;
    };
  }, [runId, errorsOnly, reload]);

  useEffect(() => {
    const onScroll = () => {
      if (window.scrollY <= SCROLLED) setNewCount(0);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const setParam = (name: string, value: string | null) => {
    const next = new URLSearchParams(searchParams);
    if (value === null) next.delete(name);
    else next.set(name, value);
    setSearchParams(next);
  };

  const loadOlder = async () => {
    const oldest = rows.at(-1)?.id;
    if (!oldest) return;
    setOlder({ status: "loading" });
    try {
      const page = await apiFetch<ActivityPageData>(
        `/api/activity?${query({ page_size: PAGE, before_id: oldest, run_id: runId, status: errorsOnly ? "error" : null })}`,
      );
      setRows((r) => addOlder(r, page.items));
      setOlder({ status: page.items.length < PAGE ? "done" : "idle" });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      setOlder({ status: "error", message: messageOf(err) });
    }
  };

  const selectedRun = runId ? runs.find((r) => r.run_id === runId) : undefined;
  const errorCount = rows.filter((r) => r.status === "error").length;
  const viewCost = rows.reduce((sum, r) => sum + aiCallCost(r), 0);
  const view = STATUS_VIEW[conn.status];

  return (
    <section>
      {budget?.exceeded && (
        <div className="mb-3">
          <BudgetBanner budget={budget} />
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <PageTitle>{t("nav.activity")}</PageTitle>
        <span data-testid="stream-status" className={`rounded px-2 py-0.5 text-sm font-medium ${view.cls}`}>
          {t(view.key)}
        </span>
        {conn.detail && <span className="text-sm text-fg-sub">{conn.detail}</span>}
        {(conn.status === "failed" || conn.status === "reconnecting") && (
          <button
            type="button"
            onClick={() => stream.current?.reconnectNow()}
            className={`${BTN} px-2 py-0.5 text-sm`}
          >
            {t("activity.reconnect")}
          </button>
        )}
      </div>

      <div className={`${CARD} mt-4 flex flex-wrap items-end gap-4`}>
        <label className="flex min-w-0 max-w-full flex-col text-xs font-medium text-fg-sub">
          {t("activity.select_run")}
          <select
            value={runId ?? ""}
            onChange={(e) => setParam("run", e.target.value || null)}
            className={`${INPUT} w-full min-w-0 max-w-md px-2 py-1.5 text-sm`}
          >
            <option value="">{t("activity.all")}</option>
            {runId && !selectedRun && <option value={runId}>{runId}</option>}
            {runs.map((r) => (
              <option key={r.run_id} value={r.run_id}>
                {t("activity.run_option", { time: formatDateTime(r.started_at), rows: r.rows, errors: r.errors, cost: formatCost(r.cost_usd) })}
              </option>
            ))}
          </select>
        </label>
        <div className="text-sm tabular-nums" data-testid="cost">
          {runId ? (
            <>
              {t("activity.cost_run")}<strong>{formatCost((selectedRun?.cost_usd ?? 0) + liveCost)}</strong>
            </>
          ) : (
            <>
              {t("activity.cost_view")}<strong>{formatCost(viewCost)}</strong>
              <span className="ml-1 text-xs text-fg-sub">{t("activity.not_all_history")}</span>
            </>
          )}
        </div>
        <button
          type="button"
          onClick={() => setParam("errors", errorsOnly ? null : "1")}
          className={
            errorCount || errorsOnly
              ? `rounded-md bg-danger-base/20 px-3 py-1 text-sm text-danger ${FOCUS_RING}`
              : `${BTN} px-3 py-1 text-sm`
          }
          data-testid="error-toggle"
        >
          {errorsOnly ? t("activity.show_all") : t("activity.errors_only", { n: errorCount })}
        </button>
        {runsError && <p className="text-sm text-warn">{runsError}</p>}
      </div>

      {newCount > 0 && (
        <div className="fixed bottom-6 left-1/2 z-30 -translate-x-1/2 rounded-md bg-canvas">
          <button
            type="button"
            onClick={() => {
              window.scrollTo({ top: 0, behavior: "smooth" });
              setNewCount(0);
            }}
            className={`${BTN_STRONG} px-4 py-2 text-sm`}
          >
            {t("activity.new_rows", { n: newCount })}
          </button>
        </div>
      )}

      <div className="mt-4">
        {load.status === "loading" && <LoadingBlock rows={6} label={t("activity.loading")} />}
        {load.status === "error" && (
          <ErrorState message={load.message ?? t("activity.load_failed")} onRetry={() => setReload((n) => n + 1)} />
        )}
        {load.status === "ok" && rows.length === 0 && (
          <EmptyState title={errorsOnly ? t("activity.empty_errors") : t("activity.empty")}>
            {!errorsOnly && t("activity.empty_hint")}
          </EmptyState>
        )}
        {load.status === "ok" && rows.length > 0 && (
          <>
            <p className="mb-2 text-xs text-fg-sub tabular-nums">
              {t("activity.row_count", { n: rows.length, max: MAX_ROWS })}
            </p>
            <ol className="space-y-1" aria-label={t("activity.list_label")}>
              {rows.map((row) => (
                <ActivityItem key={row.id} row={row} />
              ))}
            </ol>
            <div className="mt-3">
              {older.status === "done" ? (
                <p className="text-sm text-fg-sub">{t("activity.no_older")}</p>
              ) : (
                <button
                  type="button"
                  disabled={older.status === "loading"}
                  onClick={() => void loadOlder()}
                  className={`${BTN} px-3 py-1 text-sm`}
                >
                  {older.status === "loading" ? t("common.loading") : t("activity.load_older")}
                </button>
              )}
              {older.status === "error" && <p className="mt-2 text-sm text-danger">{older.message}</p>}
            </div>
          </>
        )}
      </div>
    </section>
  );
}

function ActivityItem({ row }: { row: ActivityRow }) {
  const t = useT();
  const [lang] = useLang();
  const isError = row.status === "error";
  const reason = activityReason(row, lang);
  const tokens =
    row.input_tokens !== null || row.output_tokens !== null
      ? t("activity.tokens", { input: formatInt(row.input_tokens), output: formatInt(row.output_tokens) }) +
        (row.cache_read_tokens || row.cache_write_tokens
          ? t("activity.tokens_cache", { read: formatInt(row.cache_read_tokens), write: formatInt(row.cache_write_tokens) })
          : "")
      : null;
  const counts =
    row.result_count !== null || row.kept_count !== null
      ? t("activity.counts", { found: formatInt(row.result_count), kept: formatInt(row.kept_count) })
      : null;
  return (
    <li
      data-testid="activity-row"
      data-status={row.status}
      className={`rounded-md border border-line px-3 py-2 text-sm ${isError ? "bg-danger-base/10" : "bg-surface"}`}
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <span className="text-xs tabular-nums text-fg-sub" title={row.created_at ?? undefined}>
          {formatTime(row.created_at)}
        </span>
        {isError && <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${CHIP_DANGER}`}>{t("activity.error_chip")}</span>}
        <span className="font-medium" title={row.step}>
          {stepName(row.step, t)}
        </span>
        {row.keyword_id && <span className="text-fg-sub">{row.keyword_id}</span>}
        {row.source && <span className="break-all text-fg-sub">{row.source}</span>}
        {counts && <span className="tabular-nums text-fg-sub">{counts}</span>}
        {tokens && <span className="text-xs tabular-nums text-fg-sub">{tokens}</span>}
        {row.cost_usd !== null && <span className="tabular-nums text-fg-sub">{formatCost(row.cost_usd)}</span>}
        <span className="ml-auto text-xs tabular-nums text-fg-sub">#{row.id}</span>
      </div>
      {reason && <p className="mt-1 whitespace-pre-wrap text-fg-sub">{reason}</p>}
      {isError && row.error && (
        <p className="mt-1 whitespace-pre-wrap font-medium text-danger" data-testid="activity-error">
          {row.error}
        </p>
      )}
    </li>
  );
}
