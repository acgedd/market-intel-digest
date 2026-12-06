import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { BudgetBanner, formatUsd } from "../components/BudgetBanner";
import LanguageSwitch from "../components/LanguageSwitch";
import PageTitle from "../components/PageTitle";
import SavedTick from "../components/SavedTick";
import { ErrorState, LoadingBlock } from "../components/StateViews";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { formatDateTime } from "../lib/format";
import { backendText, translate, useLang, useT, type MessageKey, type TFunction } from "../lib/i18n";
import { ALERT_DANGER, ALERT_WARN, BTN, BTN_STRONG, CARD, FADE_IN, INPUT, LINK } from "../lib/ui";
import { SAVE_TIMEOUT_MS, withTimeout } from "../lib/timeout";
import { useToasts } from "../lib/toasts";
import type {
  SettingsRun,
  SettingsRunNowResult,
  SettingsSaveBody,
  SettingsState,
} from "../lib/types";

const WEEKDAYS: MessageKey[] = [
  "settings.weekday_0",
  "settings.weekday_1",
  "settings.weekday_2",
  "settings.weekday_3",
  "settings.weekday_4",
  "settings.weekday_5",
  "settings.weekday_6",
];
const TRIGGER_LABEL: Record<string, MessageKey> = { schedule: "settings.trigger_schedule", manual: "settings.trigger_manual" };
const STATUS_LABEL: Record<string, MessageKey> = {
  running: "settings.status_running",
  ok: "settings.status_ok",
  error: "settings.status_error",
  interrupted: "settings.status_interrupted",
  skipped: "settings.status_skipped",
};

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
function check(form: Form, t: TFunction): { ok: true; body: Omit<SettingsSaveBody, "updated_at"> } | { ok: false; errors: string[] } {
  const errors: string[] = [];
  const weekday = asInt(form.weekday, 0, 6);
  const hour = asInt(form.hour, 0, 23);
  const minute = asInt(form.minute, 0, 59);
  const monthly = asRange(form.monthly, 0, 1000);
  const searches = asInt(form.maxSearches, 1, 1000);
  const cost = asRange(form.maxCost, 0.1, 50);
  if (weekday === null) errors.push(t("settings.err_weekday"));
  if (hour === null) errors.push(t("settings.err_hour"));
  if (minute === null) errors.push(t("settings.err_minute"));
  if (monthly === null) errors.push(t("settings.err_monthly"));
  if (searches === null) errors.push(t("settings.err_searches"));
  if (cost === null) errors.push(t("settings.err_cost"));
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
  return err instanceof ApiError ? err.message : translate("common.unexpected_error");
}

type LoadState = { status: "loading" } | { status: "ok"; data: SettingsState } | { status: "error"; message: string };
type SaveStatus = { status: "idle" } | { status: "saving" } | { status: "saved" } | { status: "error"; message: string };
type RunNow =
  | { status: "idle" }
  | { status: "confirm" }
  | { status: "working" }
  | { status: "ok"; refreshError: string | null }
  | { status: "error"; message: string };

const NUM_INPUT = `${INPUT} w-24 px-2 py-1.5 text-sm`;
const BUTTON = `${BTN} px-3 py-1.5 text-sm`;

export default function SettingsPage() {
  const t = useT();
  const [lang] = useLang();
  const [load, setLoad] = useState<LoadState>({ status: "loading" });
  /** null = nothing edited: the form shows what the server has. */
  const [draft, setDraft] = useState<Form | null>(null);
  const [save, setSave] = useState<SaveStatus>({ status: "idle" });
  const [runNow, setRunNow] = useState<RunNow>({ status: "idle" });
  const toasts = useToasts();
  // the checks next to 儲存 and 立即執行一次
  const [ticks, setTicks] = useState({ save: 0, run: 0 });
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
    for (const topic of data?.topics ?? []) groups.set(topic.priority, [...(groups.get(topic.priority) ?? []), topic]);
    return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [data]);

  if (load.status === "loading") {
    return (
      <section>
        <h1 className="mb-4 text-xl font-semibold">{t("nav.settings")}</h1>
        <LanguageSwitch />
        <LoadingBlock rows={4} />
      </section>
    );
  }
  if (load.status === "error" || data === null || form === null) {
    return (
      <section>
        <h1 className="mb-4 text-xl font-semibold">{t("nav.settings")}</h1>
        <LanguageSwitch />
        <ErrorState message={load.status === "error" ? load.message : t("settings.load_failed")} onRetry={() => fetchState()} />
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

  const checked = check(form, t);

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
      setTicks((n) => ({ ...n, save: n.save + 1 }));
      toasts.success("settings_saved");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      const message = err instanceof ApiError && err.status === 409 ? t("settings.conflict") : messageOf(err);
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
          setRunNow({ status: "error", message: t("settings.run_maybe_started", { message: messageOf(err) }) });
        } else {
          setRunNow({ status: "error", message: messageOf(err) });
        }
        return;
      }
      setTicks((n) => ({ ...n, run: n.run + 1 }));
      toasts.success("run_started");
      const refreshError = await refreshRunState();
      setRunNow({ status: "ok", refreshError: refreshError && t("settings.refresh_failed", { message: refreshError }) });
    } finally {
      runStarting.current = false;
    }
  };

  const blockedReason = !data.scheduler_active
    ? t("settings.blocked_no_scheduler")
    : !data.has_search_key
      ? t("settings.blocked_no_search_key")
      : !data.has_ai_key
        ? t("settings.blocked_no_ai_key")
        : data.budget.exceeded
          ? t("settings.blocked_budget")
          : null;

  const nextRun = !data.schedule.enabled
    ? t("settings.next_off")
    : !data.scheduler_active
      ? t("settings.next_no_scheduler")
      : t("settings.next_at", { time: formatDateTime(data.next_run_at) });

  // Chinese: the backend's own text as before. English: a page-only sentence (the code's text is the save error's).
  const topicsError = data.topics_error
    ? lang === "zh-Hant"
      ? t("settings.topics_error", {
          message: backendText(data.topics_error_code ?? null, data.topics_error_params ?? null, data.topics_error) ?? data.topics_error,
        })
      : t("settings.topics_load_error")
    : null;

  return (
    <section className="max-w-4xl">
      <PageTitle>{t("nav.settings")}</PageTitle>

      <LanguageSwitch />

      <div className="mt-3 space-y-2">
        <BudgetBanner budget={data.budget} />
        {topicsError && (
          <p role="alert" className={ALERT_DANGER}>
            {topicsError}
          </p>
        )}
        {!data.scheduler_active && (
          <p data-testid="scheduler-off" className="text-sm text-fg-sub">
            {t("settings.scheduler_off_note")}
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
        <fieldset disabled={saving} className={CARD}>
          <legend className="px-1 text-base font-semibold">{t("settings.section_schedule")}</legend>
          <label className="flex items-center gap-2 text-sm">
            <input
              key={`enabled-${form.enabled}`}
              ref={(el) => {
                boxes.current.enabled = el;
              }}
              type="checkbox"
              className="accent-fg"
              autoComplete="off"
              defaultChecked={form.enabled}
              onChange={(e) => {
                pendingFocus.current = "enabled";
                edit({ enabled: e.target.checked });
              }}
            />
            {t("settings.enable_weekly")}
          </label>
          <div className="mt-3 flex flex-wrap items-end gap-4">
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              {t("settings.weekday")}
              <select
                autoComplete="off"
                value={form.weekday}
                onChange={(e) => edit({ weekday: e.target.value })}
                className={`mt-1 ${INPUT} px-2 py-1.5 text-sm`}
              >
                {WEEKDAYS.map((key, i) => (
                  <option key={key} value={String(i)}>
                    {t(key)}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              {t("settings.hour")}
              <input
                type="number"
                inputMode="numeric"
                autoComplete="off"
                value={form.hour}
                onChange={(e) => edit({ hour: e.target.value })}
                className={`mt-1 ${NUM_INPUT}`}
              />
            </label>
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              {t("settings.minute")}
              <input
                type="number"
                inputMode="numeric"
                autoComplete="off"
                value={form.minute}
                onChange={(e) => edit({ minute: e.target.value })}
                className={`mt-1 ${NUM_INPUT}`}
              />
            </label>
            <span className="pb-2 text-xs text-fg-sub">{t("settings.tz_note")}</span>
          </div>
          <p data-testid="next-run" className="mt-3 text-sm tabular-nums text-fg">
            {nextRun}
          </p>
        </fieldset>

        <fieldset disabled={saving} className={CARD}>
          <legend className="px-1 text-base font-semibold">{t("settings.section_limits")}</legend>
          <div className="flex flex-wrap gap-6">
            <div>
              <label className="flex flex-col text-xs font-medium text-fg-sub">
                {t("settings.monthly_limit")}
                <input
                  type="number"
                  step="any"
                  autoComplete="off"
                  value={form.monthly}
                  onChange={(e) => edit({ monthly: e.target.value })}
                  className={`mt-1 ${NUM_INPUT}`}
                />
              </label>
              <p className="mt-1 text-xs tabular-nums text-fg-sub">{t("settings.month_spent", { amount: formatUsd(data.budget.month_spent_usd) })}</p>
            </div>
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              {t("settings.max_searches")}
              <input
                type="number"
                inputMode="numeric"
                autoComplete="off"
                value={form.maxSearches}
                onChange={(e) => edit({ maxSearches: e.target.value })}
                className={`mt-1 ${NUM_INPUT}`}
              />
            </label>
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              {t("settings.max_cost")}
              <input
                type="number"
                step="any"
                autoComplete="off"
                value={form.maxCost}
                onChange={(e) => edit({ maxCost: e.target.value })}
                className={`mt-1 ${NUM_INPUT}`}
              />
            </label>
          </div>
        </fieldset>

        <fieldset disabled={saving} className={CARD}>
          <legend className="px-1 text-base font-semibold">{t("settings.section_topics")}</legend>
          <p data-testid="topic-count" className="text-sm tabular-nums text-fg">
            {t("settings.topics_enabled", { on: Object.values(form.topics).filter(Boolean).length, total: data.topics.length })}
          </p>
          {data.topics.length === 0 && <p className="mt-2 text-sm text-fg-sub">{t("settings.no_topics")}</p>}
          {grouped.map(([priority, topics]) => {
            const ids = topics.map((topic) => topic.id);
            const on = ids.filter((id) => form.topics[id]).length;
            return (
              <div key={priority} data-testid={`group-${priority}`} className="mt-4">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-sm font-semibold">
                    {t("settings.group_title", { priority, on, total: ids.length })}
                  </h2>
                  <button type="button" className={BUTTON} aria-label={t("settings.select_all_aria", { priority })} onClick={() => setTopics(ids, true)}>
                    {t("settings.select_all")}
                  </button>
                  <button type="button" className={BUTTON} aria-label={t("settings.select_none_aria", { priority })} onClick={() => setTopics(ids, false)}>
                    {t("settings.select_none")}
                  </button>
                </div>
                <ul className="mt-2 grid gap-1 sm:grid-cols-2">
                  {topics.map((topic) => (
                    <li key={topic.id}>
                      <label className="flex items-center gap-2 text-sm">
                        <input
                          key={`${topic.id}-${form.topics[topic.id]}`}
                          ref={(el) => {
                            boxes.current[`topic:${topic.id}`] = el;
                          }}
                          type="checkbox"
                          className="accent-fg"
                          autoComplete="off"
                          defaultChecked={form.topics[topic.id] === true}
                          onChange={(e) => {
                            pendingFocus.current = `topic:${topic.id}`;
                            setTopics([topic.id], e.target.checked);
                          }}
                        />
                        <span>
                          {topic.id} {topic.name_zh}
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
          <div role="alert" data-testid="validation" className={ALERT_DANGER}>
            <p className="font-medium">{t("settings.validation_title")}</p>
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
            className={`${BTN_STRONG} px-4 py-1.5 text-sm`}
          >
            {saving ? t("settings.saving") : t("settings.save")}
          </button>
          {dirty && !saving && <span className="text-xs text-warn">{t("settings.unsaved")}</span>}
          <SavedTick signal={ticks.save} />
          {save.status === "saved" && (
            <span role="status" className={`${FADE_IN} text-sm text-fg`}>
              {t("settings.saved")}
            </span>
          )}
        </div>
        {save.status === "error" && (
          <p role="alert" className={ALERT_DANGER}>
            {save.message}
          </p>
        )}
      </form>

      <div className={`${CARD} mt-8`}>
        <h2 className="text-base font-semibold">{t("settings.run_now")}</h2>
        <p className="mt-1 text-sm text-fg-sub">{t("settings.run_now_hint")}</p>
        {dirty && (
          <p data-testid="run-now-dirty" className="mt-1 text-xs text-warn">
            {t("settings.run_now_dirty")}
          </p>
        )}
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button
            type="button"
            className={`${BTN_STRONG} px-3 py-1.5 text-sm`}
            disabled={data.running || saving || blockedReason !== null || runNow.status === "working" || runNow.status === "confirm"}
            onClick={() => setRunNow({ status: "confirm" })}
          >
            {runNow.status === "working" ? t("settings.run_starting") : t("settings.run_now")}
          </button>
          <SavedTick signal={ticks.run} />
          {data.running && <span className="text-sm text-fg-sub">{t("settings.run_active")}</span>}
          {blockedReason && (
            <span data-testid="run-now-blocked" className="text-sm text-warn">
              {blockedReason}
            </span>
          )}
        </div>
        {runNow.status === "confirm" && (
          <div role="group" aria-label={t("settings.run_confirm_label")} className={`${ALERT_WARN} mt-3`}>
            <p>{t("settings.run_confirm_text", { limit: formatUsd(data.limits.max_cost_usd_per_run) })}</p>
            <div className="mt-2 flex gap-2">
              <button
                type="button"
                onClick={() => void startRun()}
                disabled={saving}
                className={`${BTN_STRONG} px-3 py-1 text-sm`}
              >
                {t("settings.run_confirm_yes")}
              </button>
              <button
                type="button"
                onClick={() => setRunNow({ status: "idle" })}
                className={`${BTN} px-3 py-1 text-sm`}
              >
                {t("settings.cancel")}
              </button>
            </div>
          </div>
        )}
        {runNow.status === "ok" && (
          <div className="mt-3 space-y-1">
            <p role="status" data-testid="run-now-status" className={`${FADE_IN} text-sm text-fg`}>
              {t("settings.run_started_before")}
              <Link to="/activity" className={LINK}>
                {t("settings.run_started_link")}
              </Link>
              {t("settings.run_started_after")}
            </p>
            {runNow.refreshError && <p className="text-sm text-warn">{runNow.refreshError}</p>}
          </div>
        )}
        {runNow.status === "error" && (
          <p role="alert" className={`${ALERT_DANGER} mt-3`}>
            {runNow.message}
          </p>
        )}
      </div>

      <div className="mt-8">
        <h2 className="mb-2 text-base font-semibold">{t("settings.recent_runs")}</h2>
        {data.runs.length === 0 ? (
          <p className="text-sm text-fg-sub">{t("settings.no_runs")}</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-line bg-surface">
            <table data-testid="runs-table" className="w-full text-left text-sm">
              <thead className="text-xs text-fg-sub">
                <tr>
                  <th className="px-3 py-2 font-medium">{t("settings.col_started")}</th>
                  <th className="px-3 py-2 font-medium">{t("settings.col_finished")}</th>
                  <th className="px-3 py-2 font-medium">{t("settings.col_trigger")}</th>
                  <th className="px-3 py-2 font-medium">{t("settings.col_status")}</th>
                  <th className="px-3 py-2 font-medium">{t("settings.col_message")}</th>
                  <th className="px-3 py-2 font-medium">{t("settings.col_run_id")}</th>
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
  const t = useT();
  const failed = run.status === "error";
  const message = backendText(run.message_code ?? null, run.message_params ?? null, run.message);
  return (
    <tr className={`border-t border-line ${failed ? "bg-danger-base/10" : ""}`}>
      <td className="whitespace-nowrap px-3 py-2 tabular-nums">{formatDateTime(run.started_at)}</td>
      <td className="whitespace-nowrap px-3 py-2 tabular-nums">{formatDateTime(run.finished_at)}</td>
      <td className="px-3 py-2">{TRIGGER_LABEL[run.trigger] ? t(TRIGGER_LABEL[run.trigger]) : run.trigger}</td>
      <td className={`px-3 py-2 ${failed ? "font-medium text-danger" : ""}`}>{STATUS_LABEL[run.status] ? t(STATUS_LABEL[run.status]) : run.status}</td>
      <td className={`px-3 py-2 ${failed ? "text-danger" : "text-fg-sub"}`}>{message ?? "—"}</td>
      <td className="break-all px-3 py-2 font-mono text-xs text-fg-sub">{run.run_id ?? "—"}</td>
    </tr>
  );
}
