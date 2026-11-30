import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { Badges } from "../components/Badges";
import { ExportButton } from "../components/ExportButton";
import { Pager } from "../components/Pager";
import { ReportFilterBar } from "../components/ReportFilterBar";
import { EmptyState, ErrorState, LoadingBlock } from "../components/StateViews";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { curationBadges } from "../lib/badges";
import {
  DECISION_LABELS,
  changeCurateFilters,
  parseCurateFilters,
  toCurateApiQuery,
  toCurateSearchParams,
  type CurateFilters,
} from "../lib/curateFilters";
import { formatDate } from "../lib/format";
import { PAGE_SIZE, READERS } from "../lib/reportFilters";
import type { CuratedField, CurationListItem, CurationPage, CurationReader, FilterOptions } from "../lib/types";

type ListState =
  | { status: "loading" }
  | { status: "ok"; data: CurationPage }
  | { status: "error"; message: string };

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : "發生未預期的錯誤，請重新整理";
}

export default function CuratePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const filters = useMemo(() => parseCurateFilters(searchParams), [searchParams]);
  const apiQuery = toCurateApiQuery(filters);
  const [options, setOptions] = useState<FilterOptions | null>(null);
  const [optionsError, setOptionsError] = useState<string | null>(null);
  const [list, setList] = useState<ListState>({ status: "loading" });
  /** The last known number of adopted reports (what the export contains); it survives a reload or an error. */
  const [adoptedTotal, setAdoptedTotal] = useState<number | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const ac = new AbortController();
    apiFetch<FilterOptions>("/api/reports/filters", { signal: ac.signal })
      .then(setOptions)
      .catch((err) => {
        if (isAbort(err) || (err instanceof ApiError && err.status === 401)) return;
        console.error("[curate] filter options", err);
        setOptionsError(`篩選選項載入失敗：${messageOf(err)}`);
      });
    return () => ac.abort();
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    setList({ status: "loading" });
    apiFetch<CurationPage>(`/api/curation/reports?${apiQuery}`, { signal: ac.signal })
      .then((data) => {
        setList({ status: "ok", data });
        setAdoptedTotal(data.adopted_total);
      })
      .catch((err) => {
        if (isAbort(err)) return;
        if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
        console.error("[curate] list", err);
        setList({ status: "error", message: messageOf(err) });
      });
    return () => ac.abort();
  }, [apiQuery, reload]);

  const update = (change: Partial<CurateFilters>) =>
    setSearchParams(toCurateSearchParams(changeCurateFilters(filters, change)));
  const clear = () => setSearchParams(new URLSearchParams());

  return (
    <section>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h1 className="text-xl font-semibold">挑選與歸類</h1>
        <ExportButton adoptedTotal={adoptedTotal} />
      </div>
      <ReportFilterBar
        filters={filters}
        options={options}
        warning={optionsError ?? options?.warning ?? null}
        onChange={update}
        onClear={clear}
        curate
        categoryLabel="子資料夾"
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
            <CurateTable data={list.data} onPage={(page) => update({ page })} />
          ))}
      </div>
    </section>
  );
}

function CurateTable({ data, onPage }: { data: CurationPage; onPage: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
  const location = useLocation();
  const from = location.pathname + location.search;
  return (
    <div>
      <p className="mb-2 text-sm text-slate-600" data-testid="curate-total">
        共 {data.total} 篇，第 {data.page} / {pages} 頁
      </p>
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="w-full min-w-[1000px] text-left text-sm">
          <thead className="bg-slate-50 text-xs text-slate-600">
            <tr>
              <th className="px-3 py-2 font-medium">標題</th>
              <th className="px-3 py-2 font-medium">狀態</th>
              <th className="px-3 py-2 font-medium">讀者</th>
              <th className="px-3 py-2 font-medium">決定</th>
              <th className="px-3 py-2 font-medium">文件庫</th>
              <th className="px-3 py-2 font-medium">子資料夾</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((item) => (
              <CurateRow key={item.id} item={item} from={from} />
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={data.page} pages={pages} onPage={onPage} />
    </div>
  );
}

function CurateRow({ item, from }: { item: CurationListItem; from: string }) {
  const meta = [item.source_domain, formatDate(item.published_at), item.topic_ids.join(", ")].filter(
    (v) => v && v !== "—",
  );
  return (
    <tr className="border-t border-slate-100 align-top" data-testid="curate-row">
      <td className="max-w-md px-3 py-2">
        <Link to={`/reports/${item.id}`} state={{ from }} className="font-medium text-sky-800 hover:underline">
          {item.title || `（沒有標題）#${item.id}`}
        </Link>
        <p className="mt-1 text-xs text-slate-600">{meta.join(" · ") || "—"}</p>
        {item.warnings.map((w, i) => (
          <p key={`${i}-${w}`} className="mt-1 text-xs text-orange-700">
            {w}
          </p>
        ))}
      </td>
      <td className="px-3 py-2">
        <Badges badges={curationBadges(item)} />
      </td>
      <td className="whitespace-nowrap px-3 py-2" data-testid="reader-scores">
        <ReaderScores readers={item.readers} primary={item.primary_reader} />
      </td>
      <CurationCells item={item} />
    </tr>
  );
}

/** `業務 1 · 研發 2 · PM 2 · 主管 3` in a fixed order; the primary reader is bold. */
function ReaderScores({ readers, primary }: { readers: CurationReader[]; primary: string | null }) {
  if (readers.length === 0) return <span className="text-slate-500">—</span>;
  const scoreOf = (name: string) => readers.find((r) => r.reader === name)?.score ?? null;
  // A reader name we do not know is still shown (after the four), never dropped.
  const extra = readers
    .map((r) => r.reader)
    .filter((name): name is string => !!name && !(READERS as readonly string[]).includes(name));
  const names = [...READERS, ...new Set(extra)] as string[];
  return (
    <>
      {names.map((name, i) => {
        const score = scoreOf(name);
        return (
          <span key={name}>
            {i > 0 && <span className="text-slate-400"> · </span>}
            <span className={name === primary ? "font-bold text-slate-900" : "text-slate-700"}>
              {name} {score ?? "—"}
            </span>
          </span>
        );
      })}
    </>
  );
}

/**
 * The three cells 決定, 文件庫, 子資料夾 of a row. Read-only for now (the value that counts, plus 「人工」
 * when it was changed by hand); the editing controls replace the content of these three cells later.
 */
function CurationCells({ item }: { item: CurationListItem }) {
  const { curation } = item;
  return (
    <>
      <td className="whitespace-nowrap px-3 py-2" data-testid="cell-decision">
        {DECISION_LABELS[curation.decision]}
      </td>
      <td className="whitespace-nowrap px-3 py-2" data-testid="cell-library">
        <FieldValue field={curation.library} />
      </td>
      <td className="whitespace-nowrap px-3 py-2" data-testid="cell-category">
        <FieldValue field={curation.category} />
      </td>
    </>
  );
}

function FieldValue({ field }: { field: CuratedField }) {
  return (
    <>
      {field.value ?? "—"}
      {field.user !== null && (
        <span
          className="ml-1 rounded border border-sky-300 bg-sky-50 px-1 text-xs text-sky-800"
          title={`自動值：${field.auto ?? "—"}`}
        >
          人工
        </span>
      )}
    </>
  );
}
