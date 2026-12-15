import * as m from "motion/react-m";
import { NUMBER_ENTER, useStart } from "../lib/motion";
import { useEffect, useState } from "react";
import { ApiError, apiFetch, isTimeoutError } from "../lib/api";
import { countApiQuery, type CountKind } from "../lib/curateCounts";
import { useT, type MessageKey } from "../lib/i18n";
import { QUIET_REFRESH_TIMEOUT_MS, withTimeout } from "../lib/timeout";
import type { CurationPage } from "../lib/types";
import { FOCUS_RING } from "../lib/ui";

/**
 * The count row under the page title: 「待挑選 N　本週新增 N　已採用 N　待下載 N」. Each number is its own small request to the list
 * endpoint (one report per page, only `total` is read); neither depends on the filters of the list below.
 * A number that cannot be read shows 「—」 (never 0) and is logged; the list is not held back by it.
 * A new `refreshKey` reads them all again; the old numbers stay on screen until the new ones arrive.
 */

type Counts = Record<CountKind, number | null>;

const ITEMS: { kind: CountKind; labelKey: MessageKey; testId: string }[] = [
  { kind: "undecided", labelKey: "curate.count_undecided", testId: "count-undecided" },
  { kind: "thisWeek", labelKey: "curate.count_this_week", testId: "count-this-week" },
  { kind: "adopted", labelKey: "curate.count_adopted", testId: "count-adopted" },
  { kind: "download", labelKey: "curate.count_download", testId: "count-download" },
];

export function CurateCounts({ refreshKey, onPick }: { refreshKey: number; onPick: (kind: CountKind) => void }) {
  const t = useT();
  const numberStart = useStart(NUMBER_ENTER.initial);
  // null = not known (still loading, or it failed): shown as 「—」
  const [counts, setCounts] = useState<Counts>({ undecided: null, thisWeek: null, adopted: null, download: null });

  useEffect(() => {
    let current = true; // a newer refreshKey (or leaving the page) makes this run's answers old
    const leaving = new AbortController(); // ... and stops the requests still on their way
    const now = new Date();
    for (const { kind } of ITEMS) {
      withTimeout(
        (timeoutSignal) => {
          // one signal for apiFetch that fires on the timeout and on cleanup
          // (an AbortError, so apiFetch passes it on without a log of its own: the timeout is logged once by withTimeout)
          const both = new AbortController();
          const stop = () => both.abort(new DOMException("count request stopped", "AbortError"));
          leaving.signal.addEventListener("abort", stop);
          timeoutSignal.addEventListener("abort", stop);
          return apiFetch<CurationPage>(`/api/curation/reports?${countApiQuery(kind, now)}`, { signal: both.signal });
        },
        QUIET_REFRESH_TIMEOUT_MS,
        "curate-counts",
      )
        .then((page) => {
          if (current) setCounts((c) => ({ ...c, [kind]: page.total }));
        })
        .catch((err) => {
          if (!current) return; // cleanup aborted it (or its answer is old)
          // a 401 goes to the login page; a timeout was already logged by withTimeout
          const quiet = err instanceof ApiError && (err.status === 401 || isTimeoutError(err));
          if (!quiet) console.error("[curate-counts]", kind, err);
          setCounts((c) => ({ ...c, [kind]: null }));
        });
    }
    return () => {
      current = false;
      leaving.abort();
    };
  }, [refreshKey]);

  return (
    <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm text-fg-sub">
      {ITEMS.map(({ kind, labelKey, testId }) => (
        <button
          key={kind}
          type="button"
          data-testid={testId}
          onClick={() => onPick(kind)}
          className={`rounded-md py-1 text-left hover:underline hover:underline-offset-3 ${FOCUS_RING}`}
        >
          <span>{t(labelKey)}</span>{" "}
          {/* a new number fades in from 3px below (motion.feature M-16); the text is right at once */}
          <m.span key={String(counts[kind] ?? "—")} {...NUMBER_ENTER} initial={numberStart} className="inline-block font-semibold text-fg tabular-nums">
            {counts[kind] ?? "—"}
          </m.span>
        </button>
      ))}
    </div>
  );
}
