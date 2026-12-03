import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { BudgetBanner, formatUsd } from "../components/BudgetBanner";
import { ErrorState, LoadingBlock } from "../components/StateViews";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { formatDateTime } from "../lib/format";
import { SAVE_TIMEOUT_MS, withTimeout } from "../lib/timeout";
import type {
  SettingsRun,
  SettingsRunNowResult,
  SettingsSaveBody,
  SettingsState,
} from "../lib/types";

const CONFLICT_MESSAGE = "設定已在別處被修改，請重新整理";
const WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"];
const TRIGGER_LABEL: Record<string, string> = { schedule: "排程", manual: "手動" };
const STATUS_LABEL: Record<string, string> = { running: "執行中", ok: "成功", error: "失敗", interrupted: "已中斷", skipped: "已跳過" };

/** What the person edits. Numbers stay text until saved, so a half-typed value can be shown and checked. */
interface Form {
  enabled: boolean;
  weekday: string;
  hour: string;
  minute: string;
  monthly: string;
  maxSearches: string;
  maxCost: string;
  topics: Record<string, boolean>;
}

function formOf(data: SettingsState): Form {
  return {
    enabled: data.schedule.enabled,
    weekday: String(data.schedule.weekday),
    hour: String(data.schedule.hour),
    minute: String(data.schedule.minute),
    monthly: String(data.limits.monthly_ai_budget_usd),
    maxSearches: String(data.limits.max_searches_per_run),
    maxCost: String(data.limits.max_cost_usd_per_run),
    topics: Object.fromEntries(data.topics.map((t) => [t.id, t.enabled])),
  };
}

function sameForm(a: Form, b: Form): boolean {
  const keys = new Set([...Object.keys(a.topics), ...Object.keys(b.topics)]);
  for (const k of keys) if (a.topics[k] !== b.topics[k]) return false;
  return (
    a.enabled === b.enabled &&
    a.weekday === b.weekday &&
    a.hour === b.hour &&
    a.minute === b.minute &&
    a.monthly === b.monthly &&
    a.maxSearches === b.maxSearches &&
    a.maxCost === b.maxCost
  );
}

function asNumber(text: string): number | null {
  if (text.trim() === "") return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
}

function asInt(text: string, min: number, max: number): number | null {
  const n = asNumber(text);
  return n !== null && Number.isInteger(n) && n >= min && n <= max ? n : null;
}

function asRange(text: string, min: number, max: number): number | null {
  const n = asNumber(text);
  return n !== null && n >= min && n <= max ? n : null;
}

/** Same ranges as the server. Returns the body parts or the list of messages. */
function check(form: Form): { ok: true; body: Omit<SettingsSaveBody, "updated_at"> } | { ok: false; errors: string[] } {
  const errors: string[] = [];
  const weekday = asInt(form.weekday, 0, 6);
  const hour = asInt(form.hour, 0, 23);
  const minute = asInt(form.minute, 0, 59);
  const monthly = asRange(form.monthly, 0, 1000);
  const searches = asInt(form.maxSearches, 1, 1000);
  const cost = asRange(form.maxCost, 0.1, 50);
  if (weekday === null) errors.push("星期：請選一個星期");
  if (hour === null) errors.push("時：請輸入 0 到 23 的整數");
  if (minute === null) errors.push("分：請輸入 0 到 59 的整數");
  if (monthly === null) errors.push("每月 AI 花費上限：請輸入 0 到 1000 的數字");
  if (searches === null) errors.push("每次 Tavily 搜尋上限：請輸入 1 到 1000 的整數");
  if (cost === null) errors.push("每次 AI 花費上限：請輸入 0.1 到 50 的數字");
  if (errors.length > 0 || weekday === null || hour === null || minute === null || monthly === null || searches === null || cost === null) {
    return { ok: false, errors };
  }
  return {
    ok: true,
    body: {
      schedule: { enabled: form.enabled, weekday, hour, minute },
      limits: { monthly_ai_budget_usd: monthly, max_searches_per_run: searches, max_cost_usd_per_run: cost },
      topics: form.topics,
    },
  };
}

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : "發生未預期的錯誤，請重新整理";
}

type LoadState = { status: "loading" } | { status: "ok"; data: SettingsState } | { status: "error"; message: string };
type SaveStatus = { status: "idle" } | { status: "saving" } | { status: "saved" } | { status: "error"; message: string };
type RunNow =
  | { status: "idle" }
  | { status: "confirm" }
  | { status: "working" }
  | { status: "ok"; refreshError: string | null }
  | { status: "error"; message: string };

const INPUT = "w-24 rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm";
const BUTTON =
  "rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50";

export default function SettingsPage() {
  const [load, setLoad] = useState<LoadState>({ status: "loading" });
  /** null = nothing edited: the form shows what the server has. */
  const [draft, setDraft] = useState<Form | null>(null);
  const [save, setSave] = useState<SaveStatus>({ status: "idle" });
  const [runNow, setRunNow] = useState<RunNow>({ status: "idle" });
  /** Checkboxes are rebuilt when their value changes (the `key` rule); this puts keyboard focus back on the new one. */
  const boxes = useRef<Record<string, HTMLInputElement | null>>({});
  const pendingFocus = useRef<string | null>(null);
  const runStarting = useRef(false);

  useEffect(() => {
    const id = pendingFocus.current;
    if (id === null) return;
    pendingFocus.current = null;
    boxes.current[id]?.focus();
  });

  const fetchState = useCallback((signal?: AbortSignal) => {
    setLoad({ status: "loading" });
    apiFetch<SettingsState>("/api/settings", { signal })
      .then((data) => {
        setDraft(null);
        setLoad({ status: "ok", data });
      })
      .catch((err) => {
        if (isAbort(err)) return;
        if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
        console.error("[settings] load failed", err);
        setLoad({ status: "error", message: messageOf(err) });
      });
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    fetchState(ac.signal);
    return () => ac.abort();
  }, [fetchState]);

  const data = load.status === "ok" ? load.data : null;
  const baseline = useMemo(() => (data ? formOf(data) : null), [data]);
  const form = draft ?? baseline;
  const dirty = draft !== null && baseline !== null && !sameForm(draft, baseline);

  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);

  const grouped = useMemo(() => {
    const groups = new Map<string, SettingsState["topics"]>();
    for (const t of data?.topics ?? []) groups.set(t.priority, [...(groups.get(t.priority) ?? []), t]);
    return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [data]);

  if (load.status === "loading") {
    return (
      <section>
        <h1 className="mb-4 text-xl font-semibold">設定</h1>
        <LoadingBlock rows={4} />
      </section>
    );
  }
  if (load.status === "error" || data === null || form === null) {
    return (
      <section>
        <h1 className="mb-4 text-xl font-semibold">設定</h1>
        <ErrorState message={load.status === "error" ? load.message : "載入失敗"} onRetry={() => fetchState()} />
      </section>
    );
  }

  const saving = save.status === "saving";

  const edit = (patch: Partial<Form>) => {
    setDraft({ ...form, ...patch });
    // an edit while a save is on its way must not hide that the save is still running
    setSave((s) => (s.status === "saving" ? s : { status: "idle" }));
  };
  const setTopics = (ids: string[], value: boolean) =>
    edit({ topics: { ...form.topics, ...Object.fromEntries(ids.map((id) => [id, value])) } });

  const checked = check(form);

  const submit = async () => {
    if (!checked.ok || !dirty || saving) return;
    const sent = form;
    const body: SettingsSaveBody = { ...checked.body, updated_at: data.updated_at };
    setSave({ status: "saving" });
    setRunNow((r) => (r.status === "confirm" ? { status: "idle" } : r)); // the confirmation may show an old limit
    try {
      const res = await withTimeout(
        (signal) => apiFetch<SettingsState>("/api/settings", { method: "PUT", json: body, signal }),
        SAVE_TIMEOUT_MS,
        "settings-save",
      );
      setLoad({ status: "ok", data: res });
      // clear the draft only if it is still what was sent; anything typed meanwhile stays
      setDraft((d) => (d !== null && sameForm(d, sent) ? null : d));
      setSave({ status: "saved" });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      const message = err instanceof ApiError && err.status === 409 ? CONFLICT_MESSAGE : messageOf(err);
      console.error("[settings] save failed", message);
      setSave({ status: "error", message });
    }
  };

  /** Read the state again, but take only what a run changes: unsaved edits and the saved-at stamp stay. Returns an error text or null. */
  const refreshRunState = async (): Promise<string | null> => {
    try {
      const fresh = await apiFetch<SettingsState>("/api/settings");
      setLoad((s) =>
        s.status === "ok"
          ? {
              status: "ok",
              data: {
                ...s.data,
                runs: fresh.runs,
                running: fresh.running,
                budget: fresh.budget,
                next_run_at: fresh.next_run_at,
                scheduler_active: fresh.scheduler_active,
                has_search_key: fresh.has_search_key,
                has_ai_key: fresh.has_ai_key,
              },
            }
          : s,
      );
      return null;
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return null;
      console.error("[settings] refresh after run-now failed", err);
      return messageOf(err);
    }
  };

  const startRun = async () => {
    if (runStarting.current || saving) return;
    runStarting.current = true;
    setRunNow({ status: "working" });
    try {
      try {
        await withTimeout(
          (signal) => apiFetch<SettingsRunNowResult>("/api/settings/run-now", { method: "PUT", json: {}, signal }),
          SAVE_TIMEOUT_MS,
          "settings-run-now",
        );
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return;
        console.error("[settings] run-now failed", messageOf(err));
        if (err instanceof ApiError && err.status === 0) {
          // no answer at all: the server may have started the run anyway, so look again
          await refreshRunState();
          setRunNow({ status: "error", message: `${messageOf(err)}。這次執行可能已經開始，請看即時動態或下面的最近執行。` });
        } else {
          setRunNow({ status: "error", message: messageOf(err) });
        }
        return;
      }
      const refreshError = await refreshRunState();
      setRunNow({ status: "ok", refreshError: refreshError && `已開始，但重新讀取狀態失敗：${refreshError}` });
    } finally {
      runStarting.current = false;
    }
  };

  const blockedReason = !data.scheduler_active
    ? "這台伺服器沒有開啟排程功能，不能立即執行"
    : !data.has_search_key
      ? "伺服器沒有設定 Tavily key，不能立即執行"
      : !data.has_ai_key
        ? "伺服器沒有設定 AI key，不能立即執行"
        : data.budget.exceeded
          ? "本月 AI 花費已達上限，不能立即執行"
          : null;

  const nextRun = !data.schedule.enabled
    ? "排程關閉中（打開並儲存後才會自動執行）"
    : !data.scheduler_active
      ? "排程沒有開啟（伺服器）：這台伺服器不會自動執行"
      : `下次執行：${formatDateTime(data.next_run_at)}（台灣時間）`;

  return (
    <section className="max-w-4xl">
      <h1 className="text-xl font-semibold">設定</h1>

      <div className="mt-3 space-y-2">
        <BudgetBanner budget={data.budget} />
        {data.topics_error && (
          <p role="alert" className="rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-900">
            主題清單讀取失敗：{data.topics_error}
          </p>
        )}
        {!data.scheduler_active && (
          <p data-testid="scheduler-off" className="text-sm text-slate-500">
            這台伺服器沒有開啟排程功能（本機開發正常）
          </p>
        )}
      </div>

      <form
        className="mt-4 space-y-6"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <fieldset disabled={saving} className="rounded-lg border border-slate-200 bg-white p-4">
          <legend className="px-1 text-base font-semibold">排程</legend>
          <label className="flex items-center gap-2 text-sm">
            <input
              key={`enabled-${form.enabled}`}
              ref={(el) => {
                boxes.current.enabled = el;
              }}
              type="checkbox"
              autoComplete="off"
              defaultChecked={form.enabled}
              onChange={(e) => {
                pendingFocus.current = "enabled";
                edit({ enabled: e.target.checked });
              }}
            />
            啟用每週排程
          </label>
          <div className="mt-3 flex flex-wrap items-end gap-4">
            <label className="flex flex-col text-xs font-medium text-slate-600">
              星期
              <select
                autoComplete="off"
                value={form.weekday}
                onChange={(e) => edit({ weekday: e.target.value })}
                className="mt-1 rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm"
              >
                {WEEKDAYS.map((name, i) => (
                  <option key={name} value={String(i)}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col text-xs font-medium text-slate-600">
              時
              <input
                type="number"
                inputMode="numeric"
                autoComplete="off"
                value={form.hour}
                onChange={(e) => edit({ hour: e.target.value })}
                className={`mt-1 ${INPUT}`}
              />
            </label>
            <label className="flex flex-col text-xs font-medium text-slate-600">
              分
              <input
                type="number"
                inputMode="numeric"
                autoComplete="off"
                value={form.minute}
                onChange={(e) => edit({ minute: e.target.value })}
                className={`mt-1 ${INPUT}`}
              />
            </label>
            <span className="pb-2 text-xs text-slate-500">以上時間都是台灣時間（24 小時制）</span>
          </div>
          <p data-testid="next-run" className="mt-3 text-sm text-slate-700">
            {nextRun}
          </p>
        </fieldset>

        <fieldset disabled={saving} className="rounded-lg border border-slate-200 bg-white p-4">
          <legend className="px-1 text-base font-semibold">上限</legend>
          <div className="flex flex-wrap gap-6">
            <div>
              <label className="flex flex-col text-xs font-medium text-slate-600">
                每月 AI 花費上限（US$）
                <input
                  type="number"
                  step="any"
                  autoComplete="off"
                  value={form.monthly}
                  onChange={(e) => edit({ monthly: e.target.value })}
                  className={`mt-1 ${INPUT}`}
                />
              </label>
              <p className="mt-1 text-xs text-slate-600">本月已花 {formatUsd(data.budget.month_spent_usd)}</p>
            </div>
            <label className="flex flex-col text-xs font-medium text-slate-600">
              每次 Tavily 搜尋上限（次）
              <input
                type="number"
                inputMode="numeric"
                autoComplete="off"
                value={form.maxSearches}
                onChange={(e) => edit({ maxSearches: e.target.value })}
                className={`mt-1 ${INPUT}`}
              />
            </label>
            <label className="flex flex-col text-xs font-medium text-slate-600">
              每次 AI 花費上限（US$）
              <input
                type="number"
                step="any"
                autoComplete="off"
                value={form.maxCost}
                onChange={(e) => edit({ maxCost: e.target.value })}
                className={`mt-1 ${INPUT}`}
              />
            </label>
          </div>
        </fieldset>

        <fieldset disabled={saving} className="rounded-lg border border-slate-200 bg-white p-4">
          <legend className="px-1 text-base font-semibold">主題</legend>
          <p data-testid="topic-count" className="text-sm text-slate-700">
            已啟用 {Object.values(form.topics).filter(Boolean).length}／{data.topics.length}
          </p>
          {data.topics.length === 0 && <p className="mt-2 text-sm text-slate-500">目前沒有可選的主題。</p>}
          {grouped.map(([priority, topics]) => {
            const ids = topics.map((t) => t.id);
            const on = ids.filter((id) => form.topics[id]).length;
            return (
              <div key={priority} data-testid={`group-${priority}`} className="mt-4">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-sm font-semibold">
                    {priority}（{on}／{ids.length}）
                  </h2>
                  <button type="button" className={BUTTON} aria-label={`${priority} 全選`} onClick={() => setTopics(ids, true)}>
                    全選
                  </button>
                  <button type="button" className={BUTTON} aria-label={`${priority} 全不選`} onClick={() => setTopics(ids, false)}>
                    全不選
                  </button>
                </div>
                <ul className="mt-2 grid gap-1 sm:grid-cols-2">
                  {topics.map((t) => (
                    <li key={t.id}>
                      <label className="flex items-center gap-2 text-sm">
                        <input
                          key={`${t.id}-${form.topics[t.id]}`}
                          ref={(el) => {
                            boxes.current[`topic:${t.id}`] = el;
                          }}
                          type="checkbox"
                          autoComplete="off"
                          defaultChecked={form.topics[t.id] === true}
                          onChange={(e) => {
                            pendingFocus.current = `topic:${t.id}`;
                            setTopics([t.id], e.target.checked);
                          }}
                        />
                        <span>
                          {t.id} {t.name_zh}
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </fieldset>

        {!checked.ok && (
          <div role="alert" data-testid="validation" className="rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-900">
            <p className="font-medium">有欄位不能儲存：</p>
            <ul className="mt-1 list-disc pl-5">
              {checked.errors.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="submit"
            disabled={!dirty || !checked.ok || saving}
            className="rounded-md bg-sky-700 px-4 py-1.5 text-sm text-white hover:bg-sky-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {saving ? "儲存中…" : "儲存設定"}
          </button>
          {dirty && !saving && <span className="text-xs text-amber-800">有還沒儲存的修改</span>}
          {save.status === "saved" && (
            <span role="status" className="text-sm text-green-800">
              已儲存
            </span>
          )}
        </div>
        {save.status === "error" && (
          <p role="alert" className="rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900">
            {save.message}
          </p>
        )}
      </form>

      <div className="mt-8 rounded-lg border border-slate-200 bg-white p-4">
        <h2 className="text-base font-semibold">立即執行一次</h2>
        <p className="mt-1 text-sm text-slate-600">用已儲存的設定馬上跑一次蒐集，不用等排程時間。</p>
        {dirty && (
          <p data-testid="run-now-dirty" className="mt-1 text-xs text-amber-800">
            有還沒儲存的修改：立即執行用的是已儲存的設定。
          </p>
        )}
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button
            type="button"
            className={BUTTON}
            disabled={data.running || saving || blockedReason !== null || runNow.status === "working" || runNow.status === "confirm"}
            onClick={() => setRunNow({ status: "confirm" })}
          >
            {runNow.status === "working" ? "啟動中…" : "立即執行一次"}
          </button>
          {data.running && <span className="text-sm text-slate-600">目前有一次蒐集在執行</span>}
          {blockedReason && (
            <span data-testid="run-now-blocked" className="text-sm text-amber-800">
              {blockedReason}
            </span>
          )}
        </div>
        {runNow.status === "confirm" && (
          <div role="group" aria-label="確認立即執行" className="mt-3 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
            <p>會使用 Tavily 額度並花 AI 費用（每次上限 {formatUsd(data.limits.max_cost_usd_per_run)}）。要繼續嗎？</p>
            <div className="mt-2 flex gap-2">
              <button
                type="button"
                onClick={() => void startRun()}
                disabled={saving}
                className="rounded-md bg-amber-700 px-3 py-1 text-white hover:bg-amber-800 disabled:cursor-not-allowed disabled:opacity-50"
              >
                確定立即執行
              </button>
              <button
                type="button"
                onClick={() => setRunNow({ status: "idle" })}
                className="rounded-md border border-slate-300 bg-white px-3 py-1 hover:bg-slate-50"
              >
                取消
              </button>
            </div>
          </div>
        )}
        {runNow.status === "ok" && (
          <div className="mt-3 space-y-1">
            <p role="status" data-testid="run-now-status" className="text-sm text-green-800">
              已開始，進度看即時動態（
              <Link to="/activity" className="text-blue-700 underline">
                前往即時動態
              </Link>
              ）
            </p>
            {runNow.refreshError && <p className="text-sm text-amber-800">{runNow.refreshError}</p>}
          </div>
        )}
        {runNow.status === "error" && (
          <p role="alert" className="mt-3 rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900">
            {runNow.message}
          </p>
        )}
      </div>

      <div className="mt-8">
        <h2 className="mb-2 text-base font-semibold">最近執行</h2>
        {data.runs.length === 0 ? (
          <p className="text-sm text-slate-500">還沒有執行過</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table data-testid="runs-table" className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs text-slate-600">
                <tr>
                  <th className="px-3 py-2 font-medium">開始（台灣時間）</th>
                  <th className="px-3 py-2 font-medium">結束</th>
                  <th className="px-3 py-2 font-medium">方式</th>
                  <th className="px-3 py-2 font-medium">狀態</th>
                  <th className="px-3 py-2 font-medium">訊息</th>
                  <th className="px-3 py-2 font-medium">執行編號</th>
                </tr>
              </thead>
              <tbody>
                {data.runs.map((r) => (
                  <RunRow key={r.id} run={r} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

function RunRow({ run }: { run: SettingsRun }) {
  const failed = run.status === "error";
  return (
    <tr className={`border-t border-slate-100 ${failed ? "bg-red-50" : ""}`}>
      <td className="whitespace-nowrap px-3 py-2">{formatDateTime(run.started_at)}</td>
      <td className="whitespace-nowrap px-3 py-2">{formatDateTime(run.finished_at)}</td>
      <td className="px-3 py-2">{TRIGGER_LABEL[run.trigger] ?? run.trigger}</td>
      <td className={`px-3 py-2 ${failed ? "font-medium text-red-800" : ""}`}>{STATUS_LABEL[run.status] ?? run.status}</td>
      <td className="px-3 py-2 text-slate-700">{run.message ?? "—"}</td>
      <td className="break-all px-3 py-2 font-mono text-xs text-slate-600">{run.run_id ?? "—"}</td>
    </tr>
  );
}
