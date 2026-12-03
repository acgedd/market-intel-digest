import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { EmptyState, ErrorState, LoadingBlock } from "../components/StateViews";
import { addNewer, addOlder, MAX_ROWS } from "../lib/activityBuffer";
import { ActivityStream, type AuthCheck, type StreamStatus } from "../lib/activityStream";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatCost, formatDateTime, formatInt, formatTime } from "../lib/format";
import { stepName } from "../lib/steps";
import type { ActivityPage as ActivityPageData, ActivityRow, RunSummary, SettingsBudget, SettingsState } from "../lib/types";
import { BudgetBanner } from "../components/BudgetBanner";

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
  return err instanceof ApiError ? err.message : "發生未預期的錯誤，請重新整理";
}

function query(params: Record<string, string | number | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined) q.set(k, String(v));
  return q.toString();
}

const STATUS_VIEW: Record<StreamStatus, { text: string; cls: string }> = {
  connecting: { text: "連線中…", cls: "bg-amber-100 text-amber-900" },
  open: { text: "已連線", cls: "bg-emerald-100 text-emerald-900" },
  reconnecting: { text: "重新連線中…", cls: "bg-amber-100 text-amber-900" },
  failed: { text: "已中斷", cls: "bg-red-100 text-red-900" },
};

export default function ActivityPage() {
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
          setRunsError(`執行清單載入失敗：${messageOf(err)}`);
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
            if (errorsOnly && row.status !== "error") return;
            setRows((r) => addNewer(r, [row]));
            setLiveCost((c) => c + (row.cost_usd ?? 0));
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
  const viewCost = rows.reduce((sum, r) => sum + (r.cost_usd ?? 0), 0);
  const view = STATUS_VIEW[conn.status];

  return (
    <section>
      {budget?.exceeded && (
        <div className="mb-3">
          <BudgetBanner budget={budget} />
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">即時動態</h1>
        <span data-testid="stream-status" className={`rounded px-2 py-0.5 text-sm font-medium ${view.cls}`}>
          {view.text}
        </span>
        {conn.detail && <span className="text-sm text-slate-600">{conn.detail}</span>}
        {(conn.status === "failed" || conn.status === "reconnecting") && (
          <button
            type="button"
            onClick={() => stream.current?.reconnectNow()}
            className="rounded-md border border-slate-300 px-2 py-0.5 text-sm hover:bg-slate-100"
          >
            重新連線
          </button>
        )}
      </div>

      <div className="mt-4 flex flex-wrap items-end gap-4 rounded-lg border border-slate-200 bg-white p-4">
        <label className="flex flex-col text-xs font-medium text-slate-600">
          選擇執行
          <select
            value={runId ?? ""}
            onChange={(e) => setParam("run", e.target.value || null)}
            className="max-w-md rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm"
          >
            <option value="">全部</option>
            {runId && !selectedRun && <option value={runId}>{runId}</option>}
            {runs.map((r) => (
              <option key={r.run_id} value={r.run_id}>
                {`${formatDateTime(r.started_at)}｜${r.rows} 筆｜錯誤 ${r.errors}｜${formatCost(r.cost_usd)}`}
              </option>
            ))}
          </select>
        </label>
        <div className="text-sm" data-testid="cost">
          {runId ? (
            <>
              這次執行的花費：<strong>{formatCost((selectedRun?.cost_usd ?? 0) + liveCost)}</strong>
            </>
          ) : (
            <>
              畫面上的紀錄合計：<strong>{formatCost(viewCost)}</strong>
              <span className="ml-1 text-xs text-slate-500">（不是全部歷史）</span>
            </>
          )}
        </div>
        <button
          type="button"
          onClick={() => setParam("errors", errorsOnly ? null : "1")}
          className={`rounded-md border px-3 py-1 text-sm ${
            errorCount || errorsOnly ? "border-red-300 bg-red-50 text-red-800" : "border-slate-300 text-slate-700"
          }`}
          data-testid="error-toggle"
        >
          {errorsOnly ? "顯示全部紀錄" : `目前畫面上有 ${errorCount} 筆錯誤，只看錯誤`}
        </button>
        {runsError && <p className="text-sm text-amber-800">{runsError}</p>}
      </div>

      {newCount > 0 && (
        <button
          type="button"
          onClick={() => {
            window.scrollTo({ top: 0, behavior: "smooth" });
            setNewCount(0);
          }}
          className="fixed bottom-6 left-1/2 z-30 -translate-x-1/2 rounded-full bg-sky-700 px-4 py-2 text-sm text-white shadow-lg"
        >
          有 {newCount} 筆新紀錄，回到最上面
        </button>
      )}

      <div className="mt-4">
        {load.status === "loading" && <LoadingBlock rows={6} label="動態紀錄載入中…" />}
        {load.status === "error" && (
          <ErrorState message={load.message ?? "載入失敗"} onRetry={() => setReload((n) => n + 1)} />
        )}
        {load.status === "ok" && rows.length === 0 && (
          <EmptyState title={errorsOnly ? "沒有錯誤紀錄" : "還沒有動態紀錄"}>
            {!errorsOnly && "執行流程後，這裡會即時出現每一步。"}
          </EmptyState>
        )}
        {load.status === "ok" && rows.length > 0 && (
          <>
            <p className="mb-2 text-xs text-slate-500">
              畫面上 {rows.length} 筆（即時新增時最多保留 {MAX_ROWS} 筆，最新的在最上面）
            </p>
            <ol className="space-y-1" aria-label="動態紀錄">
              {rows.map((row) => (
                <ActivityItem key={row.id} row={row} />
              ))}
            </ol>
            <div className="mt-3">
              {older.status === "done" ? (
                <p className="text-sm text-slate-500">沒有更早的紀錄了。</p>
              ) : (
                <button
                  type="button"
                  disabled={older.status === "loading"}
                  onClick={() => void loadOlder()}
                  className="rounded-md border border-slate-300 px-3 py-1 text-sm hover:bg-slate-100 disabled:text-slate-400"
                >
                  {older.status === "loading" ? "載入中…" : "載入更早的紀錄"}
                </button>
              )}
              {older.status === "error" && <p className="mt-2 text-sm text-red-700">{older.message}</p>}
            </div>
          </>
        )}
      </div>
    </section>
  );
}

function ActivityItem({ row }: { row: ActivityRow }) {
  const isError = row.status === "error";
  const tokens =
    row.input_tokens !== null || row.output_tokens !== null
      ? `輸入 ${formatInt(row.input_tokens)}／輸出 ${formatInt(row.output_tokens)}` +
        (row.cache_read_tokens || row.cache_write_tokens
          ? `（快取讀 ${formatInt(row.cache_read_tokens)}、寫 ${formatInt(row.cache_write_tokens)}）`
          : "")
      : null;
  const counts =
    row.result_count !== null || row.kept_count !== null
      ? `找到 ${formatInt(row.result_count)}／留下 ${formatInt(row.kept_count)}`
      : null;
  return (
    <li
      data-testid="activity-row"
      data-status={row.status}
      className={`rounded-md border px-3 py-2 text-sm ${
        isError ? "border-red-300 border-l-4 border-l-red-600 bg-red-50" : "border-slate-200 bg-white"
      }`}
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <span className="font-mono text-xs text-slate-500" title={row.created_at ?? undefined}>
          {formatTime(row.created_at)}
        </span>
        {isError && <span className="rounded bg-red-700 px-1.5 py-0.5 text-xs font-semibold text-white">錯誤</span>}
        <span className="font-medium" title={row.step}>
          {stepName(row.step)}
        </span>
        {row.keyword_id && <span className="text-slate-600">{row.keyword_id}</span>}
        {row.source && <span className="break-all text-slate-600">{row.source}</span>}
        {counts && <span className="text-slate-700">{counts}</span>}
        {tokens && <span className="text-xs text-slate-600">{tokens}</span>}
        {row.cost_usd !== null && <span className="text-slate-700">{formatCost(row.cost_usd)}</span>}
        <span className="ml-auto text-xs text-slate-400">#{row.id}</span>
      </div>
      {row.reason && <p className="mt-1 whitespace-pre-wrap text-slate-600">{row.reason}</p>}
      {isError && row.error && (
        <p className="mt-1 whitespace-pre-wrap font-medium text-red-800" data-testid="activity-error">
          {row.error}
        </p>
      )}
    </li>
  );
}
