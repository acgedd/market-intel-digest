import { useEffect, useState } from "react";
import { ApiError, apiFetch } from "../lib/api";
import { countApiQuery, type CountKind } from "../lib/curateCounts";
import { QUIET_REFRESH_TIMEOUT_MS, withTimeout } from "../lib/timeout";
import type { CurationPage } from "../lib/types";
import { FOCUS_RING } from "../lib/ui";

/**
 * The count row under the page title: 「待挑選 N　本週新增 N」. Each number is its own small request to the list
 * endpoint (one report per page, only `total` is read); neither depends on the filters of the list below.
 * A number that cannot be read shows 「—」 (never 0) and is logged; the list is not held back by it.
 * A new `refreshKey` reads both again; the old numbers stay on screen until the new ones arrive.
 */

type Counts = Record<CountKind, number | null>;

const ITEMS: { kind: CountKind; label: string; testId: string }[] = [
  { kind: "undecided", label: "待挑選", testId: "count-undecided" },
  { kind: "thisWeek", label: "本週新增", testId: "count-this-week" },
];

export function CurateCounts({ refreshKey, onPick }: { refreshKey: number; onPick: (kind: CountKind) => void }) {
  // null = not known (still loading, or it failed): shown as 「—」
  const [counts, setCounts] = useState<Counts>({ undecided: null, thisWeek: null });

  useEffect(() => {
    let current = true; // a newer refreshKey (or leaving the page) makes this run's answers old
    const now = new Date();
    for (const { kind } of ITEMS) {
      withTimeout(
        (signal) => apiFetch<CurationPage>(`/api/curation/reports?${countApiQuery(kind, now)}`, { signal }),
        QUIET_REFRESH_TIMEOUT_MS,
        "curate-counts",
      )
        .then((page) => {
          if (current) setCounts((c) => ({ ...c, [kind]: page.total }));
        })
        .catch((err) => {
          if (!current) return;
          if (!(err instanceof ApiError && err.status === 401)) console.error("[curate-counts]", kind, err);
          setCounts((c) => ({ ...c, [kind]: null }));
        });
    }
    return () => {
      current = false;
    };
  }, [refreshKey]);

  return (
    <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm text-fg-sub">
      {ITEMS.map(({ kind, label, testId }) => (
        <button
          key={kind}
          type="button"
          data-testid={testId}
          onClick={() => onPick(kind)}
          className={`rounded-md py-1 text-left hover:underline hover:underline-offset-3 ${FOCUS_RING}`}
        >
          <span>{label}</span>{" "}
          <span className="font-semibold text-fg tabular-nums">{counts[kind] ?? "—"}</span>
        </button>
      ))}
    </div>
  );
}
