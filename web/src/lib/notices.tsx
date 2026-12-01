import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";

/**
 * App-level error notices. A save of 挑選與歸類 can fail after the user left the row or the page; the
 * notice then still shows (on every page, in the Layout) until it is dismissed, or until the report is
 * known to be saved after all (a later successful save, or a check after a lost answer).
 */

/** "failed": the server refused the save. "unconfirmed": the answer never came, so we do not know. */
export type NoticeKind = "failed" | "unconfirmed";

export interface Notice {
  key: number;
  reportId: number;
  message: string;
  kind: NoticeKind;
}

/** How many notices are shown at once (the newest ones; a line says how many older ones are left out). */
export const MAX_NOTICES = 5;
/** How many are kept at all: more than anyone can read, only a bound against a runaway loop. */
export const MAX_STORED_NOTICES = 100;

export type PushError = (reportId: number, message: string, kind?: NoticeKind) => void;

interface NoticeApi {
  notices: Notice[];
  /** A failed save of report `reportId`. The same report, message and kind twice show once. */
  pushError: PushError;
  /**
   * Remove the notices of this report (it was saved after all). With `upToKey`, only the ones that already
   * existed then (key <= upToKey): a late success of an older save must not hide a newer failure.
   */
  clearReport: (reportId: number, upToKey?: number) => void;
  /** The key of the newest notice so far (0 = none yet). Take it when a save starts, pass it to clearReport. */
  mark: () => number;
  dismiss: (key: number) => void;
}

const NoticeContext = createContext<NoticeApi | null>(null);

export function NoticeProvider({ children }: { children: ReactNode }) {
  const [notices, setNotices] = useState<Notice[]>([]);
  const nextKey = useRef(1);

  const pushError = useCallback<PushError>((reportId, message, kind = "failed") => {
    // the key is taken here, not inside the updater (which runs later): mark() must already count this notice
    const key = nextKey.current++;
    setNotices((list) => {
      const same = (n: Notice) => n.reportId === reportId && n.message === message && n.kind === kind;
      // shown once, but as the NEWEST notice: it takes the new key (an older save's late success, clearReport
      // up to its own mark, must not remove it) and the last position (the display and storage limits keep
      // the tail, so the newest failure must not be the one that is cut off)
      return [...list.filter((n) => !same(n)), { key, reportId, message, kind }].slice(-MAX_STORED_NOTICES);
    });
  }, []);
  const clearReport = useCallback((reportId: number, upToKey: number = Infinity) => {
    const hit = (n: Notice) => n.reportId === reportId && n.key <= upToKey;
    setNotices((list) => (list.some(hit) ? list.filter((n) => !hit(n)) : list));
  }, []);
  const mark = useCallback(() => nextKey.current - 1, []);
  const dismiss = useCallback((key: number) => setNotices((list) => list.filter((n) => n.key !== key)), []);

  const api = useMemo(
    () => ({ notices, pushError, clearReport, mark, dismiss }),
    [notices, pushError, clearReport, mark, dismiss],
  );
  return <NoticeContext.Provider value={api}>{children}</NoticeContext.Provider>;
}

const NO_NOTICES: NoticeApi = { notices: [], pushError: () => {}, clearReport: () => {}, mark: () => 0, dismiss: () => {} };

/** Outside a provider (a component tested alone) nothing is shown; the component's own error text still is. */
export function useNotices(): NoticeApi {
  return useContext(NoticeContext) ?? NO_NOTICES;
}

function noticeText(n: Notice): string {
  return n.kind === "unconfirmed"
    ? `報告 #${n.reportId} 無法確認是否已儲存：${n.message}`
    : `報告 #${n.reportId} 儲存失敗：${n.message}`;
}

/**
 * The red notices, one per failed save, each with a dismiss button. The newest MAX_NOTICES show, with a line
 * for the older ones. Sticky under the header, so a failure stays in view after scrolling. The region and its
 * live area are always mounted (and never `display: none`), so screen readers announce new notices.
 */
export function NoticeList() {
  const { notices, dismiss } = useNotices();
  const shown = notices.slice(-MAX_NOTICES);
  const older = notices.length - shown.length;
  return (
    <div
      role="region"
      aria-label="儲存失敗通知"
      data-testid="notice-list"
      className={`sticky top-14 z-10 ${notices.length > 0 ? "mb-3" : ""}`}
    >
      <div aria-live="polite" className="space-y-2">
        {older > 0 && (
          <p data-testid="notice-older" className="rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900">
            另有 {older} 則較早的失敗訊息
          </p>
        )}
        {shown.map((n) => (
          <div
            key={n.key}
            data-testid="app-notice"
            className="flex items-start justify-between gap-3 rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900"
          >
            <p>{noticeText(n)}</p>
            <button
              type="button"
              onClick={() => dismiss(n.key)}
              aria-label={`關閉報告 #${n.reportId} 的通知`}
              className="shrink-0 rounded border border-red-400 bg-white px-2 py-0.5 hover:bg-red-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
            >
              關閉
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
