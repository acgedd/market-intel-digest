import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { Badges, RelevanceTag } from "../components/Badges";
import { EmptyState, ErrorState, LoadingBlock } from "../components/StateViews";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { reportBadges } from "../lib/badges";
import { formatDate, formatDateTime } from "../lib/format";
import {
  CATEGORIES,
  PAGE_SIZE,
  READERS,
  RELEVANCE_LEVELS,
  changeFilters,
  isValidDomain,
  parseFilters,
  toApiQuery,
  toSearchParams,
  toggleRelevance,
  type CategoryName,
  type ReaderName,
  type ReportFilters,
} from "../lib/reportFilters";
import type { FilterOptions, ReportPage } from "../lib/types";

type ListState =
  | { status: "loading" }
  | { status: "ok"; data: ReportPage }
  | { status: "error"; message: string };

const SELECT =
  "rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500";

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : "發生未預期的錯誤，請重新整理";
}

export default function ReportsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const filters = useMemo(() => parseFilters(searchParams), [searchParams]);
  const apiQuery = toApiQuery(filters);
  const [options, setOptions] = useState<FilterOptions | null>(null);
  const [optionsError, setOptionsError] = useState<string | null>(null);
  const [list, setList] = useState<ListState>({ status: "loading" });
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const ac = new AbortController();
    apiFetch<FilterOptions>("/api/reports/filters", { signal: ac.signal })
      .then(setOptions)
      .catch((err) => {
        if (isAbort(err) || (err instanceof ApiError && err.status === 401)) return;
        setOptionsError(`篩選選項載入失敗：${messageOf(err)}`);
      });
    return () => ac.abort();
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    setList({ status: "loading" });
    apiFetch<ReportPage>(`/api/reports?${apiQuery}`, { signal: ac.signal })
      .then((data) => setList({ status: "ok", data }))
      .catch((err) => {
        if (isAbort(err)) return;
        if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
        setList({ status: "error", message: messageOf(err) });
      });
    return () => ac.abort();
  }, [apiQuery, reload]);

  const update = (change: Partial<ReportFilters>) => setSearchParams(toSearchParams(changeFilters(filters, change)));
  const clear = () => setSearchParams(new URLSearchParams());

  return (
    <section>
      <h1 className="text-xl font-semibold">最近的報告</h1>
      <FilterBar
        filters={filters}
        options={options}
        warning={optionsError ?? options?.warning ?? null}
        onChange={update}
        onClear={clear}
      />
      <div className="mt-4">
        {list.status === "loading" && <LoadingBlock rows={6} label="報告載入中…" />}
        {list.status === "error" && <ErrorState message={list.message} onRetry={() => setReload((n) => n + 1)} />}
        {list.status === "ok" &&
          (list.data.items.length === 0 ? (
            <EmptyState title="沒有符合條件的報告">
              <button type="button" onClick={clear} className="mt-1 text-sky-700 underline">
                清除篩選
              </button>
              {!filters.hidden && <p className="mt-2">也可以打開「也顯示排除、近似重複、內容不足」。</p>}
            </EmptyState>
          ) : (
            <ReportTable data={list.data} onPage={(page) => update({ page })} />
          ))}
      </div>
    </section>
  );
}

function FilterBar({
  filters,
  options,
  warning,
  onChange,
  onClear,
}: {
  filters: ReportFilters;
  options: FilterOptions | null;
  warning: string | null;
  onChange: (change: Partial<ReportFilters>) => void;
  onClear: () => void;
}) {
  const [sourceText, setSourceText] = useState(filters.source ?? "");
  const [sourceError, setSourceError] = useState(false);
  useEffect(() => {
    setSourceText(filters.source ?? "");
    setSourceError(false);
  }, [filters.source]);

  const applySource = (event?: FormEvent) => {
    event?.preventDefault();
    const value = sourceText.trim().toLowerCase();
    if (value && !isValidDomain(value)) {
      setSourceError(true);
      return;
    }
    setSourceError(false);
    if ((filters.source ?? "") !== value) onChange({ source: value || null });
  };

  const topics = options?.topics ?? [];
  const categories = (options?.categories.length ? options.categories : [...CATEGORIES]) as string[];

  return (
    <div className="mt-4 rounded-lg border border-slate-200 bg-white p-4" aria-label="篩選" role="group">
      {warning && (
        <p role="status" className="mb-3 rounded-md border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900">
          {warning}
        </p>
      )}
      <div className="flex flex-wrap items-end gap-4">
        <fieldset className="flex items-center gap-3">
          <legend className="mb-1 text-xs font-medium text-slate-600">相關度</legend>
          {RELEVANCE_LEVELS.map((level) => {
            const checked = filters.relevance !== "any" && filters.relevance.includes(level);
            return (
              <label key={level} className="flex items-center gap-1 text-sm">
                {/* key includes the value: the box is re-created when the URL changes, so the screen
                    always matches the URL (Chromium otherwise kept or restored the old tick). */}
                <input
                  key={`${level}-${checked}`}
                  type="checkbox"
                  autoComplete="off"
                  aria-label={`相關度：${level}`}
                  checked={checked}
                  onChange={() => onChange({ relevance: toggleRelevance(filters.relevance, level) })}
                />
                {level}
              </label>
            );
          })}
          {filters.relevance === "any" && <span className="text-xs text-slate-500">不限（含未篩選）</span>}
        </fieldset>

        <label className="flex flex-col text-xs font-medium text-slate-600">
          主題
          <select
            className={SELECT}
            value={filters.topic ?? ""}
            onChange={(e) => onChange({ topic: e.target.value || null })}
          >
            <option value="">全部主題</option>
            {filters.topic && !topics.some((t) => t.id === filters.topic) && (
              <option value={filters.topic}>{filters.topic}</option>
            )}
            {topics.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name_zh ? `${t.id} ${t.name_zh}` : t.id}
              </option>
            ))}
          </select>
        </label>

        <form onSubmit={applySource} className="flex flex-col text-xs font-medium text-slate-600">
          <label htmlFor="source-filter">來源網域</label>
          <div className="flex gap-1">
            <input
              id="source-filter"
              list="source-options"
              value={sourceText}
              placeholder="例如 example.com"
              onChange={(e) => setSourceText(e.target.value)}
              onBlur={() => applySource()}
              aria-invalid={sourceError}
              className={`${SELECT} w-48`}
            />
            <button type="submit" className="rounded-md border border-slate-300 px-2 text-sm hover:bg-slate-100">
              套用
            </button>
          </div>
          <datalist id="source-options">
            {(options?.sources ?? []).map((s) => (
              <option key={s.domain} value={s.domain}>{`${s.count} 篇`}</option>
            ))}
          </datalist>
          {sourceError && <span className="mt-1 text-red-700">來源網域格式不對</span>}
        </form>

        <label className="flex flex-col text-xs font-medium text-slate-600">
          主要讀者
          <select
            className={SELECT}
            value={filters.reader ?? ""}
            onChange={(e) => onChange({ reader: (e.target.value || null) as ReaderName | null })}
          >
            <option value="">全部</option>
            {READERS.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col text-xs font-medium text-slate-600">
          類別
          <select
            className={SELECT}
            value={filters.category ?? ""}
            onChange={(e) => onChange({ category: (e.target.value || null) as CategoryName | null })}
          >
            <option value="">全部</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col text-xs font-medium text-slate-600">
          日期依據
          <select
            className={SELECT}
            value={filters.dateField}
            onChange={(e) => onChange({ dateField: e.target.value === "found" ? "found" : "published" })}
          >
            <option value="published">發布日期</option>
            <option value="found">找到日期</option>
          </select>
        </label>
        <label className="flex flex-col text-xs font-medium text-slate-600">
          從
          <input
            type="date"
            className={SELECT}
            value={filters.from ?? ""}
            onChange={(e) => onChange({ from: e.target.value || null })}
          />
        </label>
        <label className="flex flex-col text-xs font-medium text-slate-600">
          到
          <input
            type="date"
            className={SELECT}
            value={filters.to ?? ""}
            onChange={(e) => onChange({ to: e.target.value || null })}
          />
        </label>

        <label className="flex flex-col text-xs font-medium text-slate-600">
          摘要
          <select
            className={SELECT}
            value={filters.summarized ?? ""}
            onChange={(e) => onChange({ summarized: (e.target.value || null) as "yes" | "no" | null })}
          >
            <option value="">全部</option>
            <option value="yes">已摘要</option>
            <option value="no">未摘要</option>
          </select>
        </label>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-4">
        <label className="flex items-center gap-2 text-sm">
          <input
            key={`hidden-${filters.hidden}`}
            type="checkbox"
            autoComplete="off"
            checked={filters.hidden}
            onChange={(e) => onChange({ hidden: e.target.checked })}
          />
          也顯示排除、近似重複、內容不足
        </label>
        <button type="button" onClick={onClear} className="text-sm text-sky-700 underline">
          清除篩選
        </button>
      </div>
    </div>
  );
}

function ReportTable({ data, onPage }: { data: ReportPage; onPage: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
  const location = useLocation();
  const from = location.pathname + location.search;
  return (
    <div>
      <p className="mb-2 text-sm text-slate-600" data-testid="report-total">
        共 {data.total} 篇，第 {data.page} / {pages} 頁
      </p>
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="w-full min-w-[960px] text-left text-sm">
          <thead className="bg-slate-50 text-xs text-slate-600">
            <tr>
              <th className="px-3 py-2 font-medium">標題</th>
              <th className="px-3 py-2 font-medium">來源</th>
              <th className="px-3 py-2 font-medium">發布日期</th>
              <th className="px-3 py-2 font-medium">找到日期</th>
              <th className="px-3 py-2 font-medium">相關度</th>
              <th className="px-3 py-2 font-medium">主要讀者</th>
              <th className="px-3 py-2 font-medium">類別</th>
              <th className="px-3 py-2 font-medium">主題</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((r) => (
              <tr key={r.id} className="border-t border-slate-100 align-top" data-testid="report-row">
                <td className="max-w-md px-3 py-2">
                  <Link to={`/reports/${r.id}`} state={{ from }} className="font-medium text-sky-800 hover:underline">
                    {r.title || `（沒有標題）#${r.id}`}
                  </Link>
                  <div className="mt-1">
                    <Badges badges={reportBadges(r)} />
                  </div>
                  {r.summary_preview && <p className="mt-1 text-xs text-slate-600">{r.summary_preview}</p>}
                </td>
                <td className="px-3 py-2 text-slate-700">{r.source_domain ?? "—"}</td>
                <td className="whitespace-nowrap px-3 py-2">{formatDate(r.published_at)}</td>
                <td className="whitespace-nowrap px-3 py-2" title={r.found_at ?? undefined}>
                  {formatDateTime(r.found_at)}
                </td>
                <td className="px-3 py-2">
                  <RelevanceTag level={r.relevance_level} />
                </td>
                <td className="px-3 py-2">{r.primary_reader ?? "—"}</td>
                <td className="px-3 py-2">{r.category ?? "—"}</td>
                <td className="px-3 py-2 text-xs text-slate-600">{r.topic_ids.join(", ") || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <nav aria-label="分頁" className="mt-3 flex items-center gap-2">
        <button
          type="button"
          disabled={data.page <= 1}
          onClick={() => onPage(data.page - 1)}
          className="rounded-md border border-slate-300 px-3 py-1 text-sm disabled:text-slate-400"
        >
          上一頁
        </button>
        <button
          type="button"
          disabled={data.page >= pages}
          onClick={() => onPage(data.page + 1)}
          className="rounded-md border border-slate-300 px-3 py-1 text-sm disabled:text-slate-400"
        >
          下一頁
        </button>
      </nav>
    </div>
  );
}
