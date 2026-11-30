import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { Badges } from "../components/Badges";
import { CurationControls } from "../components/CurationControls";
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
import { useNotices } from "../lib/notices";
import { PAGE_SIZE, READERS } from "../lib/reportFilters";
import type {
  Curation,
  CurationListItem,
  CurationPage,
  CurationReader,
  Decision,
  FilterOptions,
} from "../lib/types";

type ListState =
  | { status: "loading" }
  | { status: "ok"; data: CurationPage }
  | { status: "error"; message: string };

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : "發生未預期的錯誤，請重新整理";
}

/**
 * Why a saved row no longer belongs in the current list (null = it still does). Only the three filters a
 * save can change are checked; the others (topic, relevance...) are not touched by a save.
 */
export function offFilterNote(curation: Curation, f: CurateFilters): string | null {
  if (f.decision !== null && f.decision !== curation.decision) return DECISION_LABELS[curation.decision];
  if (f.library !== null && f.library !== curation.library.value) return `文件庫：${curation.library.value ?? "—"}`;
  if (f.category !== null && f.category !== curation.category.value)
    return `子資料夾：${curation.category.value ?? "—"}`;
  return null;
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
  /** Rows saved since the list was loaded that no longer match the filters: id -> label. They stay, faded. */
  const [offFilter, setOffFilter] = useState<Record<number, string>>({});
  /** The decision of every row on this page as the server last told us: the N of the export button follows it. */
  const known = useRef(new Map<number, Decision>());
  const filtersRef = useRef(filters);
  filtersRef.current = filters;
  const { pushError } = useNotices();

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
    setOffFilter({});
    apiFetch<CurationPage>(`/api/curation/reports?${apiQuery}`, { signal: ac.signal })
      .then((data) => {
        known.current = new Map(data.items.map((i) => [i.id, i.curation.decision]));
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

  // A page past the end (for example a bookmark after reports were removed) goes to the last page.
  const lastPage =
    list.status === "ok" && list.data.items.length === 0 && list.data.total > 0
      ? Math.ceil(list.data.total / PAGE_SIZE)
      : null;
  const pastEnd = lastPage !== null && lastPage < filters.page;
  useEffect(() => {
    if (pastEnd && lastPage !== null)
      setSearchParams(toCurateSearchParams({ ...filtersRef.current, page: lastPage }), { replace: true });
  }, [pastEnd, lastPage, setSearchParams]);

  /** A row was saved (or found saved after a lost answer). Replace its state in place: no reload, no unmount. */
  const rowSaved = useCallback((id: number, curation: Curation) => {
    const before = known.current.get(id);
    known.current.set(id, curation.decision);
    if (before !== undefined && before !== curation.decision) {
      const delta = (curation.decision === "adopted" ? 1 : 0) - (before === "adopted" ? 1 : 0);
      setAdoptedTotal((n) => (n === null ? n : Math.max(0, n + delta)));
    }
    setList((s) =>
      s.status === "ok"
        ? { ...s, data: { ...s.data, items: s.data.items.map((i) => (i.id === id ? { ...i, curation } : i)) } }
        : s,
    );
    setOffFilter((m) => {
      const note = offFilterNote(curation, filtersRef.current);
      if (note === null) {
        if (!(id in m)) return m;
        const rest = { ...m };
        delete rest[id];
        return rest;
      }
      return { ...m, [id]: note };
    });
  }, []);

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
        {pastEnd && <LoadingBlock rows={6} label="報告載入中…" />}
        {list.status === "ok" &&
          !pastEnd &&
          (list.data.items.length === 0 ? (
            <EmptyState title="沒有符合條件的報告">
              <button type="button" onClick={clear} className="mt-1 text-sky-700 underline">
                清除篩選
              </button>
              {!filters.hidden && <p className="mt-2">也可以打開「也顯示排除、近似重複、內容不足」。</p>}
            </EmptyState>
          ) : (
            <CurateTable
              data={list.data}
              offFilter={offFilter}
              onPage={(page) => update({ page })}
              onSaved={rowSaved}
              onError={pushError}
            />
          ))}
      </div>
    </section>
  );
}

function CurateTable({
  data,
  offFilter,
  onPage,
  onSaved,
  onError,
}: {
  data: CurationPage;
  offFilter: Record<number, string>;
  onPage: (page: number) => void;
  onSaved: (id: number, curation: Curation) => void;
  onError: (reportId: number, message: string) => void;
}) {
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
              <th className="px-3 py-2 font-medium">決定與分類</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((item) => (
              <CurateRow
                key={item.id}
                item={item}
                from={from}
                note={offFilter[item.id] ?? null}
                onSaved={onSaved}
                onError={onError}
              />
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={data.page} pages={pages} onPage={onPage} />
    </div>
  );
}

function CurateRow({
  item,
  from,
  note,
  onSaved,
  onError,
}: {
  item: CurationListItem;
  from: string;
  /** Set when a save moved this row out of the current filters: it stays, faded, with this label. */
  note: string | null;
  onSaved: (id: number, curation: Curation) => void;
  onError: (reportId: number, message: string) => void;
}) {
  const meta = [item.source_domain, formatDate(item.published_at), item.topic_ids.join(", ")].filter(
    (v) => v && v !== "—",
  );
  return (
    <tr
      className={`border-t border-slate-100 align-top ${note !== null ? "opacity-60" : ""}`}
      data-testid="curate-row"
      data-off-filter={note !== null ? "true" : undefined}
    >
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
      <td className="px-3 py-2">
        <CurationControls
          reportId={item.id}
          curation={item.curation}
          reportStatus={item.status}
          compact
          onSaved={(c) => onSaved(item.id, c)}
          onError={onError}
        />
        {note !== null && (
          <p className="mt-1.5">
            <span
              data-testid="off-filter-note"
              className="rounded border border-slate-300 bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700"
            >
              {note}
            </span>
            <span className="sr-only">，不符合目前的篩選，換頁或重新整理後會消失</span>
          </p>
        )}
      </td>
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
