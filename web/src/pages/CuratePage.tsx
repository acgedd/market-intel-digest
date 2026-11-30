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
import { useNotices, type PushError } from "../lib/notices";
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

export const HIDDEN_NOTE = "已隱藏（取消採用後不會顯示）";
const GONE_NOTE = "已不在目前的清單中";

/** The fields that decide whether a report is hidden by default (排除、近似重複、內容不足). */
type HiddenFlags = Pick<CurationListItem, "status" | "duplicate_of" | "content_insufficient">;

function hiddenByDefault(item: HiddenFlags): boolean {
  return item.status === "excluded" || item.duplicate_of !== null || item.content_insufficient;
}

/**
 * Why a saved row no longer belongs in the current list (null = it still does). Only what a save can
 * change is checked: the three filters, and the hiding rule (an adopted report is always listed, so
 * un-adopting a hidden one makes it leave while 顯示隱藏的報告 is off). The others are not touched by a save.
 */
export function offFilterNote(curation: Curation, f: CurateFilters, item?: HiddenFlags): string | null {
  if (f.decision !== null && f.decision !== curation.decision) return DECISION_LABELS[curation.decision];
  if (f.library !== null && f.library !== curation.library.value) return `文件庫：${curation.library.value ?? "—"}`;
  if (f.category !== null && f.category !== curation.category.value)
    return `子資料夾：${curation.category.value ?? "—"}`;
  if (item && !f.hidden && curation.decision !== "adopted" && hiddenByDefault(item)) return HIDDEN_NOTE;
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
  /** What decides whether each row on this page is hidden by default (see offFilterNote). */
  const meta = useRef(new Map<number, HiddenFlags>());
  const filtersRef = useRef(filters);
  filtersRef.current = filters;
  const apiQueryRef = useRef(apiQuery);
  apiQueryRef.current = apiQuery;
  const listRef = useRef(list);
  listRef.current = list;
  /** How many saves landed so far; a quiet refresh that saw one start while it ran is not trusted. */
  const saves = useRef(0);
  /** The quiet (background) refresh: the newest one wins, an older answer is dropped. */
  const quiet = useRef<{ seq: number; ac: AbortController | null }>({ seq: 0, ac: null });
  const refreshQuietlyRef = useRef<() => void>(() => {});
  const alive = useRef(true);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const { pushError } = useNotices();

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      quiet.current.ac?.abort();
    };
  }, []);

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
    quiet.current.ac?.abort(); // a full load supersedes a quiet refresh
    quiet.current.seq++;
    setRefreshError(null);
    setList({ status: "loading" });
    setOffFilter({});
    apiFetch<CurationPage>(`/api/curation/reports?${apiQuery}`, { signal: ac.signal })
      .then((data) => {
        known.current = new Map(data.items.map((i) => [i.id, i.curation.decision]));
        meta.current = new Map(data.items.map((i) => [i.id, i]));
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
    saves.current++;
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
      const note = offFilterNote(curation, filtersRef.current, meta.current.get(id));
      if (note === null) {
        if (!(id in m)) return m;
        const rest = { ...m };
        delete rest[id];
        return rest;
      }
      return { ...m, [id]: note };
    });
  }, []);

  /**
   * Reload the current list in the background: no loading state, the rows stay mounted (a row that is being
   * saved keeps its controls). The server's answer replaces the rows it lists and the adopted total; a row the
   * answer no longer lists stays, faded. Used when a save succeeded after its row was gone, or after the
   * filters had changed: the list on screen may then show the old row and the old N.
   * The newest refresh wins (sequence number plus abort); if a save landed while one was running, it is
   * not trusted and runs again.
   */
  const refreshQuietly = useCallback(() => {
    if (!alive.current) return;
    const status = listRef.current.status;
    // a full load is under way: restart it, so it reads the list after the save
    if (status === "loading") return setReload((n) => n + 1);
    if (status !== "ok") return; // an error is on screen with its own retry button
    quiet.current.ac?.abort();
    const ac = new AbortController();
    quiet.current.ac = ac;
    const seq = ++quiet.current.seq;
    const startedWith = saves.current;
    apiFetch<CurationPage>(`/api/curation/reports?${apiQueryRef.current}`, { signal: ac.signal })
      .then((data) => {
        if (!alive.current || ac.signal.aborted || seq !== quiet.current.seq) return;
        if (saves.current !== startedWith) return refreshQuietlyRef.current();
        const shown = listRef.current.status === "ok" ? listRef.current.data.items : [];
        const incoming = new Map(data.items.map((i) => [i.id, i]));
        const used = new Set<number>();
        const off: Record<number, string> = {};
        const items = shown.map((row) => {
          const fresh = incoming.get(row.id);
          if (fresh) {
            used.add(row.id);
            return fresh;
          }
          off[row.id] = offFilterNote(row.curation, filtersRef.current, row) ?? GONE_NOTE;
          return row;
        });
        for (const item of data.items) if (!used.has(item.id)) items.push(item);
        known.current = new Map(items.map((i) => [i.id, i.curation.decision]));
        meta.current = new Map(items.map((i) => [i.id, i]));
        setRefreshError(null);
        setList({ status: "ok", data: { ...data, items } });
        setOffFilter(off);
        setAdoptedTotal(data.adopted_total);
      })
      .catch((err) => {
        if (isAbort(err) || (err instanceof ApiError && err.status === 401)) return;
        if (!alive.current || seq !== quiet.current.seq) return;
        console.error("[curate] quiet refresh", err);
        setRefreshError(`清單更新失敗：${messageOf(err)}。畫面上的篇數可能不是最新的，請重新整理`);
      });
  }, []);
  refreshQuietlyRef.current = refreshQuietly;

  /** A save succeeded after its row was left (paged away, filters changed): see refreshQuietly. */
  const rowLateSaved = useCallback(() => {
    saves.current++;
    refreshQuietly();
  }, [refreshQuietly]);

  // Leaving a page whose rows have left the filter: going on (下一頁) first reloads this same page. The saved
  // rows left the server's list, so the reports that came after them moved up onto this page, still unseen;
  // page + 1 would skip as many reports as rows left. After the reload the user is on the same page number
  // with the unseen ones, and the next 下一頁 click goes on. 上一頁 needs nothing: the pages before this one
  // did not change, and the move loads fresh data (total, page count) anyway.
  const offCount = Object.keys(offFilter).length;
  const goToPage = (page: number) => {
    if (page > filters.page && offCount > 0) setReload((n) => n + 1);
    else update({ page });
  };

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
        {refreshError && (
          <p role="alert" data-testid="refresh-error" className="mb-2 rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900">
            {refreshError}
          </p>
        )}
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
              onPage={goToPage}
              onSaved={rowSaved}
              onLateSaved={rowLateSaved}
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
  onLateSaved,
  onError,
}: {
  data: CurationPage;
  offFilter: Record<number, string>;
  onPage: (page: number) => void;
  onSaved: (id: number, curation: Curation) => void;
  onLateSaved: () => void;
  onError: PushError;
}) {
  const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
  const off = data.items.filter((i) => i.id in offFilter).length;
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
                onLateSaved={onLateSaved}
                onError={onError}
              />
            ))}
          </tbody>
        </table>
      </div>
      {off > 0 && (
        <p data-testid="paging-hint" className="mt-3 text-sm text-slate-700">
          有 {off} 篇已不符合篩選，換頁前會先重新整理清單：按「下一頁」會重新載入這一頁（補上還沒看過的報告），再按一次才會換頁。
        </p>
      )}
      <Pager page={data.page} pages={pages} onPage={onPage} />
    </div>
  );
}

function CurateRow({
  item,
  from,
  note,
  onSaved,
  onLateSaved,
  onError,
}: {
  item: CurationListItem;
  from: string;
  /** Set when a save moved this row out of the current filters: it stays, faded, with this label. */
  note: string | null;
  onSaved: (id: number, curation: Curation) => void;
  onLateSaved: () => void;
  onError: PushError;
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
          onLateSaved={onLateSaved}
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
