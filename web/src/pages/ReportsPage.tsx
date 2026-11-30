import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { Badges, RelevanceTag } from "../components/Badges";
import { ReportFilterBar } from "../components/ReportFilterBar";
import { EmptyState, ErrorState, LoadingBlock } from "../components/StateViews";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { reportBadges } from "../lib/badges";
import { formatDate, formatDateTime } from "../lib/format";
import {
  PAGE_SIZE,
  changeFilters,
  parseFilters,
  toApiQuery,
  toSearchParams,
  type ReportFilters,
} from "../lib/reportFilters";
import type { FilterOptions, ReportPage } from "../lib/types";

type ListState =
  | { status: "loading" }
  | { status: "ok"; data: ReportPage }
  | { status: "error"; message: string };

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
      <ReportFilterBar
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
