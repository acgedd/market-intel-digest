import { useEffect, useState, type ReactNode } from "react";
import { useT } from "../lib/i18n";
import { ALERT_DANGER, BTN } from "../lib/ui";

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

export function LoadingBlock({ rows = 5, label }: { rows?: number; label?: string }) {
  const t = useT();
  const shown = useDelayed(true);
  return (
    <div role="status" aria-live="polite" data-testid="loading" className="space-y-2">
      <span className="sr-only">{label ?? t("common.loading")}</span>
      {shown &&
        Array.from({ length: rows }, (_, i) => (
          <div key={i} className="h-10 animate-pulse rounded-md bg-chip" />
        ))}
    </div>
  );
}

export function FullPageMessage({ children }: { children: ReactNode }) {
  return <div className="flex min-h-screen items-center justify-center p-6">{children}</div>;
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div data-testid="empty" className="rounded-md border border-dashed border-line-strong bg-surface p-6 text-center">
      <p className="font-medium text-fg">{title}</p>
      {children && <div className="mt-2 text-sm text-fg-sub">{children}</div>}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const t = useT();
  return (
    <div role="alert" data-testid="error" className={ALERT_DANGER}>
      <p>{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className={`${BTN} mt-3 px-3 py-1.5 text-sm`}
        >
          {t("common.retry")}
        </button>
      )}
    </div>
  );
}
