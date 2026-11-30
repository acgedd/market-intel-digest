import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";

/**
 * App-level error notices. A save of 挑選與歸類 can fail after the user left the row or the page; the
 * notice then still shows (on every page, in the Layout) until it is dismissed.
 */

export interface Notice {
  key: number;
  reportId: number;
  message: string;
}

export const MAX_NOTICES = 5;

interface NoticeApi {
  notices: Notice[];
  /** A failed save of report `reportId`. The same report and message twice show once. */
  pushError: (reportId: number, message: string) => void;
  dismiss: (key: number) => void;
}

const NoticeContext = createContext<NoticeApi | null>(null);

export function NoticeProvider({ children }: { children: ReactNode }) {
  const [notices, setNotices] = useState<Notice[]>([]);
  const nextKey = useRef(1);

  const pushError = useCallback((reportId: number, message: string) => {
    setNotices((list) => {
      if (list.some((n) => n.reportId === reportId && n.message === message)) return list;
      return [...list, { key: nextKey.current++, reportId, message }].slice(-MAX_NOTICES);
    });
  }, []);
  const dismiss = useCallback((key: number) => setNotices((list) => list.filter((n) => n.key !== key)), []);

  const api = useMemo(() => ({ notices, pushError, dismiss }), [notices, pushError, dismiss]);
  return <NoticeContext.Provider value={api}>{children}</NoticeContext.Provider>;
}

const NO_NOTICES: NoticeApi = { notices: [], pushError: () => {}, dismiss: () => {} };

/** Outside a provider (a component tested alone) nothing is shown; the component's own error text still is. */
export function useNotices(): NoticeApi {
  return useContext(NoticeContext) ?? NO_NOTICES;
}

/** The red notices, one per failed save, each with a dismiss button. Always mounted so screen readers announce new ones. */
export function NoticeList() {
  const { notices, dismiss } = useNotices();
  return (
    <div aria-live="polite" aria-label="儲存失敗通知" data-testid="notice-list" className="mb-3 space-y-2 empty:hidden">
      {notices.map((n) => (
        <div
          key={n.key}
          data-testid="app-notice"
          className="flex items-start justify-between gap-3 rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900"
        >
          <p>
            報告 #{n.reportId} 儲存失敗：{n.message}
          </p>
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
  );
}
