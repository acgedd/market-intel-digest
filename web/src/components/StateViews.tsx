import { useEffect, useState, type ReactNode } from "react";

/** True only after `active` has stayed true for `ms`, so quick loads do not flash a placeholder. */
export function useDelayed(active: boolean, ms = 300): boolean {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!active) {
      setShown(false);
      return;
    }
    const timer = setTimeout(() => setShown(true), ms);
    return () => clearTimeout(timer);
  }, [active, ms]);
  return active && shown;
}

export function LoadingBlock({ rows = 5, label = "載入中…" }: { rows?: number; label?: string }) {
  const shown = useDelayed(true);
  return (
    <div role="status" aria-live="polite" data-testid="loading" className="space-y-2">
      <span className="sr-only">{label}</span>
      {shown &&
        Array.from({ length: rows }, (_, i) => (
          <div key={i} className="h-10 animate-pulse rounded-md bg-slate-200" />
        ))}
    </div>
  );
}

export function FullPageMessage({ children }: { children: ReactNode }) {
  return <div className="flex min-h-screen items-center justify-center p-6">{children}</div>;
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div data-testid="empty" className="rounded-md border border-dashed border-slate-300 bg-white p-6 text-center">
      <p className="font-medium text-slate-700">{title}</p>
      {children && <div className="mt-2 text-sm text-slate-600">{children}</div>}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" data-testid="error" className="rounded-md border border-red-300 bg-red-50 p-4 text-red-800">
      <p>{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 rounded-md bg-red-700 px-3 py-1.5 text-sm text-white hover:bg-red-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-500"
        >
          重試
        </button>
      )}
    </div>
  );
}
