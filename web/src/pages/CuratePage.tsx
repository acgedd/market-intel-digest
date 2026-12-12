import PageTitle from "../components/PageTitle";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router";
import { CurateCard } from "../components/CurateCard";
import { CurateCounts } from "../components/CurateCounts";
import { ExportButton } from "../components/ExportButton";
import { Pager } from "../components/Pager";
import { ReportFilterBar } from "../components/ReportFilterBar";
import { EmptyState, ErrorState, LoadingBlock } from "../components/StateViews";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { countFilters, type CountKind } from "../lib/curateCounts";
import {
  ACCESS_LABEL_KEYS,
  CONTENT_TYPE_LABELS,
  DECISION_LABEL_KEYS,
  changeCurateFilters,
  parseCurateFilters,
  toCurateApiQuery,
  toCurateSearchParams,
  type CurateFilters,
} from "../lib/curateFilters";
import { translate, useT, type TFunction } from "../lib/i18n";
import { useNotices, type PushError } from "../lib/notices";
import { PAGE_SIZE } from "../lib/reportFilters";
import { QUIET_REFRESH_TIMEOUT_MS } from "../lib/timeout";
import type { Curation, CurationListItem, CurationPage, Decision, FilterOptions } from "../lib/types";
import { ALERT_DANGER, BTN, FOCUS_RING, LINK } from "../lib/ui";

type ListState =
  | { status: "loading" }
  | { status: "ok"; data: CurationPage }
  | { status: "error"; message: string };

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : translate("common.unexpected_error");
}

// A quiet refresh that has not answered after QUIET_REFRESH_TIMEOUT_MS is given up and shown as a failure (so later
// saves can refresh again). The constant lives in lib/timeout.ts (the count row uses it too).
export { QUIET_REFRESH_TIMEOUT_MS };

/**
 * Why a saved row no longer belongs in the current list. Kept as data (not text), so the note follows the language
 * when it is switched while the row is still on screen; `offNoteText` makes the text.
 */
export type OffNote =
  | { kind: "decision"; decision: Decision }
  | { kind: "library"; value: string | null }
  | { kind: "category"; value: string | null }
  | { kind: "content_type"; value: string | null }
  | { kind: "access"; value: string | null }
  | { kind: "hidden" }
  | { kind: "gone" };

function offNoteText(note: OffNote, t: TFunction): string {
  switch (note.kind) {
    case "decision":
      return t(DECISION_LABEL_KEYS[note.decision]);
    case "library":
      return t("curate.note_library", { value: note.value ?? "—" });
    case "category":
      return t("curate.note_subfolder", { value: note.value ?? "—" });
    case "content_type":
      return t("curate.note_type", { value: note.value ? (CONTENT_TYPE_LABELS[note.value] ?? note.value) : t("curate.type_not_judged") });
    case "access":
      return t("curate.note_access", { value: note.value ? t(ACCESS_LABEL_KEYS[note.value] ?? "access.unknown") : "—" });
    case "hidden":
      return t("curate.hidden_note");
    case "gone":
      return t("curate.gone_note");
  }
}

/** The fields that decide whether a report is hidden by default (excluded, near-duplicate, insufficient content). */
type HiddenFlags = Pick<CurationListItem, "status" | "duplicate_of" | "content_insufficient">;

/** True when `a` was saved before `b` (a missing time counts as the oldest; equal or unparsable is not older). */
function isOlder(a: Curation, b: Curation): boolean {
  const t = (c: Curation) => {
    const v = c.updated_at ? Date.parse(c.updated_at) : NaN;
    return Number.isNaN(v) ? -Infinity : v;
  };
  return t(a) < t(b);
}

function hiddenByDefault(item: HiddenFlags): boolean {
  return item.status === "excluded" || item.duplicate_of !== null || item.content_insufficient;
}

/**
 * Why a saved row no longer belongs in the current list (null = it still does). Only what a save can
 * change is checked: the three filters, and the hiding rule (an adopted report is always listed, so
 * un-adopting a hidden one makes it leave while "also show excluded..." is off). The others are not touched by a save.
 */
export function offFilterNote(curation: Curation, f: CurateFilters, item?: HiddenFlags): OffNote | null {
  if (f.decision !== null && f.decision !== curation.decision) return { kind: "decision", decision: curation.decision };
  if (f.library !== null && f.library !== curation.library.value) return { kind: "library", value: curation.library.value };
  if (f.category !== null && f.category !== curation.category.value) return { kind: "category", value: curation.category.value };
  if (f.contentType !== null) {
    const type = curation.content_type?.value ?? null;
    if (f.contentType === "none" ? type !== null : f.contentType !== type) return { kind: "content_type", value: type };
  }
  if (f.access !== null && f.access !== (curation.report_access?.value ?? null)) {
    return { kind: "access", value: curation.report_access?.value ?? null };
  }
  if (item && !f.hidden && curation.decision !== "adopted" && hiddenByDefault(item)) return { kind: "hidden" };
  return null;
}

export default function CuratePage() {
  const t = useT();
  const [searchParams, setSearchParams] = useSearchParams();
  const filters = useMemo(() => parseCurateFilters(searchParams), [searchParams]);
  const apiQuery = toCurateApiQuery(filters);
  const [options, setOptions] = useState<FilterOptions | null>(null);
  const [optionsError, setOptionsError] = useState<string | null>(null);
  const [list, setListState] = useState<ListState>({ status: "loading" });
  /**
   * The number of adopted reports (what the export contains). It comes ONLY from the server's `adopted_total`
   * (a load or a quiet refresh), never from local arithmetic: that drifted when answers crossed. It survives a
   * reload or an error, and after a save it is the last server value until the quiet refresh answers.
   */
  const [adoptedTotal, setAdoptedTotal] = useState<number | null>(null);
  const [reload, setReload] = useState(0);
  /** Counts the successful saves: with `reload` it tells the count row (Need to review, New this week) to read its numbers again. */
  const [savedCount, setSavedCount] = useState(0);
  const navigate = useNavigate();
  /** Rows saved since the list was loaded that no longer match the filters: id -> why. They stay, faded. */
  const [offFilter, setOffFilter] = useState<Record<number, OffNote>>({});
  const filtersRef = useRef(filters);
  filtersRef.current = filters;
  const apiQueryRef = useRef(apiQuery);
  apiQueryRef.current = apiQuery;
  /**
   * The list as the code last set it. Every change goes through `setList`, which writes the ref at once: an
   * answer that arrives before React has rendered the previous change must still see it.
   */
  const listRef = useRef<ListState>(list);
  const setList = useCallback((next: ListState) => {
    listRef.current = next;
    setListState(next);
  }, []);
  /**
   * The quiet (background) refresh: one request in flight, at most one more queued behind it, so many saves in
   * a row cannot start a storm. `seq` changes when a full load takes over, so an old answer is dropped.
   */
  const quiet = useRef<{ seq: number; ac: AbortController | null; inFlight: boolean; queued: boolean }>({
    seq: 0,
    ac: null,
    inFlight: false,
    queued: false,
  });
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
        setOptionsError(translate("curate.options_failed", { message: messageOf(err) }));
      });
    return () => ac.abort();
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    // a full load supersedes a quiet refresh (and whatever was queued: the load reads the list anyway)
    quiet.current.ac?.abort();
    quiet.current.seq++;
    quiet.current.inFlight = false;
    quiet.current.queued = false;
    setRefreshError(null);
    setList({ status: "loading" });
    setOffFilter({});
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

  /**
   * Put a save's answer on its row, in place (no reload, no unmount), and work out whether the row still
   * matches the filters. An answer older than what the row already shows (by `updated_at`) is ignored.
   */
  const applyCuration = useCallback((id: number, incoming: Curation) => {
    const s = listRef.current;
    if (s.status !== "ok") return;
    const row = s.data.items.find((i) => i.id === id);
    if (!row || isOlder(incoming, row.curation)) return;
    setList({
      ...s,
      data: { ...s.data, items: s.data.items.map((i) => (i.id === id ? { ...i, curation: incoming } : i)) },
    });
    setOffFilter((m) => {
      const note = offFilterNote(incoming, filtersRef.current, row);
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
   * saved keeps its controls). The answer gives the adopted total and replaces the rows it lists, except a row
   * whose local state is newer (never go older); a row the answer no longer lists stays, faded. Called after
   * every successful save (so N always comes from the server) and after a late one.
   * One request runs at a time; calls during it queue as ONE more run after it.
   */
  const refreshQuietly = useCallback(() => {
    if (!alive.current) return;
    const status = listRef.current.status;
    // a full load is under way: restart it, so it reads the list after the save
    if (status === "loading") return setReload((n) => n + 1);
    if (status !== "ok") return; // an error is on screen with its own retry button
    const q = quiet.current;
    if (q.inFlight) {
      q.queued = true;
      return;
    }
    q.inFlight = true;
    const ac = new AbortController();
    q.ac = ac;
    const seq = q.seq;
    // A timeout must show up in red, but the catch below drops AbortErrors silently. Browsers that cannot
    // abort with a reason (Safari before 15.4) reject with a plain AbortError, so the timer sets a flag of
    // its own and the catch checks it first.
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      ac.abort(new DOMException("quiet refresh timed out", "TimeoutError"));
    }, QUIET_REFRESH_TIMEOUT_MS);
    const finish = () => {
      if (seq !== quiet.current.seq) return; // a full load took over and reset the flags
      quiet.current.inFlight = false;
      if (quiet.current.queued) {
        quiet.current.queued = false;
        refreshQuietly();
      }
    };
    apiFetch<CurationPage>(`/api/curation/reports?${apiQueryRef.current}`, { signal: ac.signal })
      .then((data) => {
        if (!alive.current || (ac.signal.aborted && !timedOut) || seq !== quiet.current.seq) return;
        const shown = listRef.current.status === "ok" ? listRef.current.data.items : [];
        const incoming = new Map(data.items.map((i) => [i.id, i]));
        const used = new Set<number>();
        const off: Record<number, OffNote> = {};
        const items = shown.map((row) => {
          const fresh = incoming.get(row.id);
          if (fresh) {
            used.add(row.id);
            if (!isOlder(fresh.curation, row.curation)) return fresh;
            // the row has a newer local save than this answer: keep it (and its fade, if it needs one)
            const note = offFilterNote(row.curation, filtersRef.current, row);
            if (note !== null) off[row.id] = note;
            return row;
          }
          off[row.id] = offFilterNote(row.curation, filtersRef.current, row) ?? { kind: "gone" };
          return row;
        });
        for (const item of data.items) if (!used.has(item.id)) items.push(item);
        setRefreshError(null);
        setList({ status: "ok", data: { ...data, items } });
        setOffFilter(off);
        setAdoptedTotal(data.adopted_total);
        finish();
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return;
        if (isAbort(err) && !timedOut) return;
        if (!alive.current || seq !== quiet.current.seq) return;
        console.error("[curate] quiet refresh", err);
        const reason = timedOut ? translate("error.timeout") : messageOf(err);
        setRefreshError(translate("curate.refresh_failed", { reason }));
        quiet.current.queued = false;
        finish();
      })
      .finally(() => clearTimeout(timer));
  }, []);

  /** A row was saved (or found saved after a lost answer): show it, then ask the server for N and the list. */
  const rowSaved = useCallback(
    (id: number, curation: Curation) => {
      applyCuration(id, curation);
      setSavedCount((n) => n + 1);
      refreshQuietly();
    },
    [applyCuration, refreshQuietly],
  );

  /**
   * A save succeeded after its row was left (paged away, filters changed): the row, if it is still on this
   * page, takes the answer; then the list is refreshed. KNOWN LIMIT: the answer goes to the CuratePage that
   * started the save. If the user left /curate and came back, that page instance is gone and the new one
   * does not hear of it; its own load reads the server, so only a load that started before the save landed
   * can show the old state until the next save or reload. No app-level event bus on purpose.
   */
  const rowLateSaved = useCallback(
    (id: number, curation: Curation) => {
      applyCuration(id, curation);
      setSavedCount((n) => n + 1);
      refreshQuietly();
    },
    [applyCuration, refreshQuietly],
  );

  // Leaving a page whose rows have left the filter: going on (Next) first reloads this same page. The saved
  // rows left the server's list, so the reports that came after them moved up onto this page, still unseen;
  // page + 1 would skip as many reports as rows left. After the reload the user is on the same page number
  // with the unseen ones, and the next Next click goes on. Previous needs nothing: the pages before this one
  // did not change, and the move loads fresh data (total, page count) anyway.
  //
  // A save that is still in flight counts like a row that already left: its answer has not arrived, so
  // `offFilter` does not know it yet, but when it commits the row leaves the server's list and the next
  // page shifts back just the same.
  const offCount = Object.keys(offFilter).length;
  const savesInFlight = useRef(0);
  const onSaveStart = useCallback(() => {
    savesInFlight.current++;
  }, []);
  const onSaveEnd = useCallback(() => {
    savesInFlight.current = Math.max(0, savesInFlight.current - 1);
  }, []);
  const goToPage = (page: number) => {
    if (page > filters.page && (offCount > 0 || savesInFlight.current > 0)) setReload((n) => n + 1);
    else update({ page });
  };

  // A count button applies the filters of its number (the other filters go back to the default).
  const pickCount = (kind: CountKind) => navigate(`?${toCurateSearchParams(countFilters(kind, new Date()))}`);

  return (
    <section>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <PageTitle>{t("nav.curate")}</PageTitle>
          <CurateCounts refreshKey={reload + savedCount} onPick={pickCount} />
        </div>
        <ExportButton adoptedTotal={adoptedTotal} />
      </div>
      <ReportFilterBar
        filters={filters}
        options={options}
        warning={optionsError ?? options?.warning ?? null}
        onChange={update}
        onClear={clear}
        curate
        categoryLabel={t("curate.subfolder")}
      />
      <div className="mt-4">
        {refreshError && (
          <p role="alert" data-testid="refresh-error" className={`mb-2 ${ALERT_DANGER}`}>
            {refreshError}
          </p>
        )}
        {list.status === "loading" && <LoadingBlock rows={6} label={t("curate.loading")} />}
        {list.status === "error" && <ErrorState message={list.message} onRetry={() => setReload((n) => n + 1)} />}
        {pastEnd && <LoadingBlock rows={6} label={t("curate.loading")} />}
        {list.status === "ok" &&
          !pastEnd &&
          (list.data.items.length === 0 ? (
            <EmptyState title={t("curate.empty_title")}>
              <button type="button" onClick={clear} className={`mt-1 ${LINK} ${FOCUS_RING}`}>
                {t("curate.clear_filters")}
              </button>
              {!filters.hidden && <p className="mt-2">{t("curate.empty_hint", { label: t("curate.filter_hidden") })}</p>}
            </EmptyState>
          ) : (
            <CurateList
              data={list.data}
              offFilter={offFilter}
              onPage={goToPage}
              onReload={() => setReload((n) => n + 1)}
              onSaved={rowSaved}
              onLateSaved={rowLateSaved}
              onError={pushError}
              onSaveStart={onSaveStart}
              onSaveEnd={onSaveEnd}
            />
          ))}
      </div>
    </section>
  );
}

function CurateList({
  data,
  offFilter,
  onPage,
  onReload,
  onSaved,
  onLateSaved,
  onError,
  onSaveStart,
  onSaveEnd,
}: {
  data: CurationPage;
  offFilter: Record<number, OffNote>;
  onPage: (page: number) => void;
  onReload: () => void;
  onSaved: (id: number, curation: Curation) => void;
  onLateSaved: (id: number, curation: Curation) => void;
  onError: PushError;
  onSaveStart: () => void;
  onSaveEnd: () => void;
}) {
  const t = useT();
  const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
  const off = data.items.filter((i) => i.id in offFilter).length;
  const location = useLocation();
  const from = location.pathname + location.search;
  return (
    <div>
      <p className="mb-2 text-sm text-fg-sub tabular-nums" data-testid="curate-total">
        {t("curate.total", { total: data.total, page: data.page, pages })}
      </p>
      <div className="space-y-3">
        {data.items.map((item, index) => (
          <CurateCard
            key={item.id}
            index={index}
            item={item}
            from={from}
            note={item.id in offFilter ? offNoteText(offFilter[item.id], t) : null}
            onSaved={onSaved}
            onLateSaved={onLateSaved}
            onError={onError}
            onSaveStart={onSaveStart}
            onSaveEnd={onSaveEnd}
          />
        ))}
      </div>
      {off > 0 && data.page < pages && (
        <p data-testid="paging-hint" className="mt-3 text-sm text-fg-sub">
          {t("curate.paging_hint", { off })}
        </p>
      )}
      {off > 0 && data.page >= pages && (
        // the last (or only) page: Next is disabled, so do not point at it
        <p data-testid="paging-hint" className="mt-3 text-sm text-fg-sub">
          {t("curate.off_count", { off })}
          <button type="button" onClick={onReload} className={`${BTN} ml-2 px-3 py-1 text-sm`}>
            {t("curate.refresh_list")}
          </button>
        </p>
      )}
      <Pager page={data.page} pages={pages} onPage={onPage} />
    </div>
  );
}
