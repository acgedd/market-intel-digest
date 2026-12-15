import { AnimatePresence } from "motion/react";
import * as m from "motion/react-m";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useT, type MessageKey, type Params } from "./i18n";
import { DUR, ease, MAX_TOASTS, NUMBER_ENTER, TOAST_MOTION, TOAST_MS, useStart } from "./motion";
import { TOAST, TOAST_VIEWPORT } from "./ui";

/**
 * Success toasts (docs/features/motion.feature M-01 to M-04): every successful action shows a small card at the
 * bottom right (top centre on a phone). The same kind again while its card is still up makes one card with a
 * count (「已採用 3 篇」) and starts its 3 seconds again. Failures never make a toast: they keep their own notices.
 * Texts are catalog keys, translated when drawn, so a card follows a language change.
 */

/** Each kind: its text for one success, and for n merged successes (`{n}`). */
const TEXT = {
  adopt: ["toast.adopt", "toast.adopt_n"],
  reject: ["toast.reject", "toast.reject_n"],
  undecided: ["toast.undecided", "toast.undecided_n"],
  classify: ["toast.classify", "toast.classify_n"],
  export: ["toast.export", "toast.export_n"],
  newsletter_generated: ["toast.newsletter_generated", "toast.newsletter_generated_n"],
  newsletter_saved: ["toast.newsletter_saved", "toast.newsletter_saved_n"],
  copied: ["toast.copied", "toast.copied_n"],
  add_back: ["toast.add_back", "toast.add_back_n"],
  downloaded: ["toast.downloaded", "toast.downloaded_n"],
  settings_saved: ["toast.settings_saved", "toast.settings_saved_n"],
  run_started: ["toast.run_started", "toast.run_started_n"],
  upload_started: ["toast.upload_started", "toast.upload_started_n"],
  english_ready: ["toast.english_ready", "toast.english_ready_n"],
  report_pdf_uploaded: ["toast.report_pdf_uploaded", "toast.report_pdf_uploaded_n"],
  signed_in: ["toast.signed_in", "toast.signed_in_n"],
  signed_out: ["toast.signed_out", "toast.signed_out_n"],
  language: ["toast.language", "toast.language_n"],
} as const satisfies Record<string, readonly [MessageKey, MessageKey]>;

export type ToastKind = keyof typeof TEXT;
export const TOAST_KINDS = Object.keys(TEXT) as ToastKind[];
export const toastKeys = (kind: ToastKind): readonly [MessageKey, MessageKey] => TEXT[kind];

export type Toast = { id: number; kind: ToastKind; n: number; params?: Params };

type ToastApi = { success: (kind: ToastKind, params?: Params) => void };

const NOOP: ToastApi = { success: () => {} };
const ToastContext = createContext<ToastApi>(NOOP);

/** Outside a ToastProvider (a component tested on its own) success() does nothing. */
export function useToasts(): ToastApi {
  return useContext(ToastContext);
}

/** Adds one success to the list: merged into a card of the same kind, else a new card (the oldest goes past 3). */
export function addSuccess(list: Toast[], kind: ToastKind, params: Params | undefined, nextId: () => number): Toast[] {
  const same = list.findIndex((toast) => toast.kind === kind);
  if (same >= 0) return list.map((toast, i) => (i === same ? { ...toast, n: toast.n + 1, params } : toast));
  return [...list, { id: nextId(), kind, n: 1, params }].slice(-MAX_TOASTS);
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const counter = useRef(0);
  const success = useCallback((kind: ToastKind, params?: Params) => {
    setToasts((list) => addSuccess(list, kind, params, () => ++counter.current));
  }, []);
  const dismiss = useCallback((id: number) => setToasts((list) => list.filter((toast) => toast.id !== id)), []);
  const api = useMemo(() => ({ success }), [success]);
  return (
    <ToastContext.Provider value={api}>
      {children}
      <ToastViewport toasts={toasts} dismiss={dismiss} />
    </ToastContext.Provider>
  );
}

function ToastViewport({ toasts, dismiss }: { toasts: Toast[]; dismiss: (id: number) => void }) {
  const t = useT();
  // Not role="status": pages already have their own status lines. One live region reads each new text once.
  return (
    <div role="region" aria-label={t("toast.region")} aria-live="polite" className={TOAST_VIEWPORT}>
      <AnimatePresence initial={false}>
        {toasts.map((toast) => (
          <ToastCard key={toast.id} toast={toast} dismiss={dismiss} />
        ))}
      </AnimatePresence>
    </div>
  );
}

function ToastCard({ toast, dismiss }: { toast: Toast; dismiss: (id: number) => void }) {
  const t = useT();
  const [paused, setPaused] = useState(false);
  // 3 seconds after the last success of this card; the pointer on it holds it, and leaving starts the 3 s again.
  useEffect(() => {
    if (paused) return;
    const timer = window.setTimeout(() => dismiss(toast.id), TOAST_MS);
    return () => window.clearTimeout(timer);
  }, [toast.id, toast.n, paused, dismiss]);
  const cardStart = useStart(TOAST_MOTION.initial);
  const numberStart = useStart(NUMBER_ENTER.initial);
  const [one, many] = TEXT[toast.kind];
  const text = toast.n > 1 ? t(many, { ...toast.params, n: toast.n }) : t(one, toast.params);
  return (
    // Not a button on purpose: a button named 「已採用」 would match every 「採用」 button query on the page. The toast
    // only repeats what the page itself already shows (the pressed button, 「已儲存」, the check), so nothing is lost
    // when it leaves; the pointer can hold it or close it.
    <m.div
      {...TOAST_MOTION}
      initial={cardStart}
      data-testid="toast"
      data-kind={toast.kind}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onClick={() => dismiss(toast.id)}
      className={TOAST}
    >
      <CheckMark />
      <m.span key={toast.n} {...NUMBER_ENTER} initial={numberStart}>
        {text}
      </m.span>
    </m.div>
  );
}

/** A small check that draws itself (stroke 0 to full). The fg colour: green is only for 相關度 高. */
export function CheckMark({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" className={`shrink-0 ${className}`}>
      <m.path
        d="M3.5 8.5l3 3 6-7"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
        initial={{ pathLength: 0 }}
        animate={{ pathLength: 1 }}
        transition={ease(DUR.slow)}
      />
    </svg>
  );
}
