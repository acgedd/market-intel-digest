import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { NewsletterPreview } from "../components/NewsletterPreview";
import PageTitle from "../components/PageTitle";
import SavedTick from "../components/SavedTick";
import { ErrorState, LoadingBlock } from "../components/StateViews";
import { ApiError, apiFetch, isAbort, returnToNewsletter, saveBlob } from "../lib/api";
import { codedText, excludedReasonText, newsletterTabTitle, USED_CODE, warningTexts } from "../lib/backendLabels";
import { copyRich } from "../lib/clipboard";
import { translate, useT, type MessageKey } from "../lib/i18n";
import { htmlDocumentTitle } from "../lib/newsletterExport";
import { parseNewsletter, toHtmlDocument, toHtmlFragment } from "../lib/newsletterMarkdown";
import { QUIET_REFRESH_TIMEOUT_MS, SAVE_TIMEOUT_MS, withTimeout } from "../lib/timeout";
import { useToasts } from "../lib/toasts";
import { ALERT_DANGER, ALERT_WARN, BTN, BTN_STRONG, CHIP, CHIP_DANGER, FADE_IN, INPUT, LINK, SEG_ON } from "../lib/ui";
import { useValueLabels } from "../lib/valueLabels";
import type {
  NewsletterGenerateResult,
  NewsletterReaderKey,
  NewsletterSaveResult,
  NewsletterState,
  ReaderState,
} from "../lib/types";

/** Writing one newsletter takes the AI a while (and may be rewritten once); give it 5 minutes. */
export const GENERATE_TIMEOUT_MS = 300_000;

/** The preview is rebuilt this long after the last keystroke. */
const PREVIEW_DEBOUNCE_MS = 200;

type LoadState =
  | { status: "loading" }
  | { status: "ok"; data: NewsletterState }
  | { status: "error"; message: string };

type GenState = { status: "idle" } | { status: "working" } | { status: "ok"; warnings: string[]; codes: NewsletterGenerateResult["warning_codes"] } | { status: "error"; message: string };
type SaveStatus = { status: "idle" } | { status: "saving" } | { status: "saved" } | { status: "error"; message: string };
/** The notice is kept as a catalog key, so it follows the language when it is switched while the notice is on screen. */
type CopyNotice = { kind: "ok" | "error"; key: MessageKey } | null;
type Confirm = null | "all" | NewsletterReaderKey;

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : translate("common.unexpected_error");
}

function useDebounced<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}

function textOf(r: ReaderState, edits: Partial<Record<NewsletterReaderKey, string>>): string {
  return edits[r.key] ?? r.draft?.markdown ?? "";
}

function isDirty(r: ReaderState, edits: Partial<Record<NewsletterReaderKey, string>>): boolean {
  return r.draft !== null && edits[r.key] !== undefined && edits[r.key] !== r.draft.markdown;
}

function tabLabels(r: ReaderState, dirty: boolean): { key: string; labelKey: MessageKey; danger: boolean }[] {
  if (!r.draft) return [{ key: "none", labelKey: "newsletter.tab_not_generated", danger: false }];
  const labels: { key: string; labelKey: MessageKey; danger: boolean }[] = [];
  if (r.draft.check === "needs_review") labels.push({ key: "review", labelKey: "badge.needs_review", danger: true });
  if (r.draft.edited || dirty) labels.push({ key: "edited", labelKey: "newsletter.tab_edited", danger: false });
  if (r.draft.stale) labels.push({ key: "stale", labelKey: "newsletter.tab_stale", danger: false });
  return labels;
}

export default function NewsletterPage() {
  const t = useT();
  const labels = useValueLabels();
  const labelsRef = useRef(labels);
  labelsRef.current = labels;
  const toasts = useToasts();
  // one check per reader panel, for any success of that panel (generate, save, copy, download)
  const [ticks, setTicks] = useState<Partial<Record<NewsletterReaderKey, number>>>({});
  const tick = useCallback((key: NewsletterReaderKey) => setTicks((counts) => ({ ...counts, [key]: (counts[key] ?? 0) + 1 })), []);
  const [load, setLoad] = useState<LoadState>({ status: "loading" });
  const [active, setActive] = useState<NewsletterReaderKey>("sales");
  const [edits, setEdits] = useState<Partial<Record<NewsletterReaderKey, string>>>({});
  const [gen, setGen] = useState<Partial<Record<NewsletterReaderKey, GenState>>>({});
  const [saves, setSaves] = useState<Partial<Record<NewsletterReaderKey, SaveStatus>>>({});
  const [copies, setCopies] = useState<Partial<Record<NewsletterReaderKey, CopyNotice>>>({});
  const [confirm, setConfirm] = useState<Confirm>(null);
  /** Readers in the current generate run that have not finished: read-only, so nothing typed there can be overwritten. */
  const [queued, setQueued] = useState<Partial<Record<NewsletterReaderKey, true>>>({});
  const tabRefs = useRef<Partial<Record<NewsletterReaderKey, HTMLButtonElement | null>>>({});
  const [mobileView, setMobileView] = useState<"edit" | "preview">("edit");
  const generating = useRef(false);
  /** 加回 in progress / its error, by report id (the row of the left-out list). The ref stops a second press before React redraws. */
  const [returning, setReturning] = useState<Record<number, true>>({});
  const [returnErrors, setReturnErrors] = useState<Record<number, string>>({});
  const returningRef = useRef(new Set<number>());
  /** Aborted when the page is left: stops the reload after 加回. */
  const leaving = useRef<AbortController | null>(null);
  useEffect(() => {
    const ac = new AbortController();
    leaving.current = ac;
    return () => ac.abort();
  }, []);

  const fetchState = useCallback((signal?: AbortSignal) => {
    setLoad({ status: "loading" });
    apiFetch<NewsletterState>("/api/newsletter", { signal })
      .then((data) => setLoad({ status: "ok", data }))
      .catch((err) => {
        if (isAbort(err)) return;
        if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
        console.error("[newsletter] load failed", err);
        setLoad({ status: "error", message: messageOf(err) });
      });
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    fetchState(ac.signal);
    return () => ac.abort();
  }, [fetchState]);

  const readers = load.status === "ok" ? load.data.readers : [];
  const anyDirty = readers.some((r) => isDirty(r, edits));

  useEffect(() => {
    if (!anyDirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [anyDirty]);

  const replaceReader = useCallback((next: ReaderState) => {
    setLoad((s) =>
      s.status === "ok" ? { status: "ok", data: { ...s.data, readers: s.data.readers.map((r) => (r.key === next.key ? next : r)) } } : s,
    );
  }, []);

  const runGenerate = useCallback(
    async (keys: NewsletterReaderKey[]) => {
      if (generating.current) return;
      generating.current = true;
      setConfirm(null);
      setQueued(Object.fromEntries(keys.map((k) => [k, true])));
      try {
        for (const key of keys) {
          setGen((g) => ({ ...g, [key]: { status: "working" } }));
          try {
            const res = await withTimeout(
              (signal) => apiFetch<NewsletterGenerateResult>(`/api/newsletter/${key}/generate`, { method: "PUT", json: {}, signal }),
              GENERATE_TIMEOUT_MS,
              "newsletter-generate",
            );
            const warnings = res.warnings ?? [];
            for (const w of warnings) console.warn("[newsletter]", key, w);
            replaceReader(res.reader);
            setEdits(({ [key]: _dropped, ...rest }) => rest);
            setSaves((s) => ({ ...s, [key]: { status: "idle" } }));
            setCopies((c) => ({ ...c, [key]: null }));
            setGen((g) => ({ ...g, [key]: { status: "ok", warnings, codes: res.warning_codes } }));
            tick(key);
            toasts.success("newsletter_generated", { reader: labelsRef.current.reader(res.reader.reader) });
          } catch (err) {
            if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
            const message = messageOf(err);
            console.error("[newsletter] generate failed", key, message);
            setGen((g) => ({ ...g, [key]: { status: "error", message } }));
          } finally {
            setQueued(({ [key]: _done, ...rest }) => rest);
          }
        }
      } finally {
        setQueued({});
        generating.current = false;
      }
    },
    [replaceReader, tick, toasts],
  );

  const running = Object.keys(queued).length > 0;
  const anySaving = Object.values(saves).some((v) => v?.status === "saving");

  /** Ask first (inside the page) when regenerating would throw away the client's changes. */
  const requestGenerate = (target: "all" | NewsletterReaderKey) => {
    if (generating.current) return;
    const affected = target === "all" ? readers : readers.filter((r) => r.key === target);
    const overwrites = affected.some((r) => r.draft?.edited || isDirty(r, edits));
    if (overwrites) {
      setConfirm(target);
      return;
    }
    void runGenerate(target === "all" ? readers.map((r) => r.key) : [target]);
  };

  const save = async (r: ReaderState) => {
    if (!r.draft) return;
    const key = r.key;
    const sent = textOf(r, edits);
    setSaves((s) => ({ ...s, [key]: { status: "saving" } }));
    try {
      const res = await withTimeout(
        (signal) =>
          apiFetch<NewsletterSaveResult>(`/api/newsletter/${key}`, {
            method: "PUT",
            json: { markdown: sent, updated_at: r.draft!.updated_at },
            signal,
          }),
        SAVE_TIMEOUT_MS,
        "newsletter-save",
      );
      replaceReader(res.reader);
      // keep text typed while the save was on its way
      setEdits((e) => {
        if (e[key] !== sent) return e;
        const { [key]: _dropped, ...rest } = e;
        return rest;
      });
      setSaves((s) => ({ ...s, [key]: { status: "saved" } }));
      tick(key);
      toasts.success("newsletter_saved");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      const message = err instanceof ApiError && err.status === 409 ? translate("newsletter.conflict") : messageOf(err);
      console.error("[newsletter] save failed", key, message);
      setSaves((s) => ({ ...s, [key]: { status: "error", message } }));
    }
  };

  const copy = async (r: ReaderState) => {
    const text = textOf(r, edits);
    const html = toHtmlFragment(parseNewsletter(text));
    try {
      const how = await copyRich(html, text);
      setCopies((c) => ({
        ...c,
        [r.key]: { kind: "ok", key: how === "rich" ? "newsletter.copied_rich" : "newsletter.copied_plain" },
      }));
      tick(r.key);
      toasts.success("copied");
    } catch (err) {
      console.error("[newsletter] copy failed", err);
      setCopies((c) => ({ ...c, [r.key]: { kind: "error", key: "newsletter.copy_failed" } }));
    }
  };

  /** 加回: the report counts as unused again. The row moves away only after the server answered and the page data was read again. */
  const addBack = async (reportId: number) => {
    if (returningRef.current.has(reportId)) return;
    returningRef.current.add(reportId);
    setReturning((s) => ({ ...s, [reportId]: true }));
    setReturnErrors(({ [reportId]: _cleared, ...rest }) => rest);
    try {
      await withTimeout((signal) => returnToNewsletter(reportId, signal), SAVE_TIMEOUT_MS, "newsletter-add-back");
      toasts.success("add_back");
      try {
        // The reload has its own limit and stops when the page is left, so the button can never stay disabled for good.
        const data = await withTimeout(
          (signal) => {
            const ac = new AbortController();
            const stop = () => ac.abort(signal.reason);
            signal.addEventListener("abort", stop);
            leaving.current?.signal.addEventListener("abort", stop);
            if (leaving.current?.signal.aborted) ac.abort();
            return apiFetch<NewsletterState>("/api/newsletter", { signal: ac.signal }).finally(() => {
              signal.removeEventListener("abort", stop);
              leaving.current?.signal.removeEventListener("abort", stop);
            });
          },
          QUIET_REFRESH_TIMEOUT_MS,
          "newsletter-add-back-reload",
        );
        setLoad({ status: "ok", data });
      } catch (err) {
        // saved, but the list could not be read again: say so on the row (pressing again changes nothing and reads again)
        if (isAbort(err)) return; // the page was left
        if (err instanceof ApiError && err.status === 401) return;
        console.error("[newsletter] reload after add back failed", reportId, err);
        setReturnErrors((s) => ({ ...s, [reportId]: messageOf(err) }));
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
      console.error("[newsletter] add back failed", reportId, err);
      setReturnErrors((s) => ({ ...s, [reportId]: messageOf(err) }));
    } finally {
      returningRef.current.delete(reportId);
      setReturning(({ [reportId]: _done, ...rest }) => rest);
    }
  };

  const download = (r: ReaderState, issueDate: string, kind: "html" | "md") => {
    const text = textOf(r, edits);
    const name = `newsletter-${r.key}-${issueDate}.${kind}`;
    if (kind === "md") {
      saveBlob(new Blob([text], { type: "text/markdown;charset=utf-8" }), name);
    } else {
      const html = toHtmlDocument(parseNewsletter(text), htmlDocumentTitle(r.title, issueDate));
      saveBlob(new Blob([html], { type: "text/html;charset=utf-8" }), name);
    }
    tick(r.key);
    toasts.success("downloaded");
  };

  if (load.status === "loading") {
    return (
      <section>
        <PageTitle className="mb-4">{t("nav.newsletter")}</PageTitle>
        <LoadingBlock rows={4} />
      </section>
    );
  }
  if (load.status === "error") {
    return (
      <section>
        <PageTitle className="mb-4">{t("nav.newsletter")}</PageTitle>
        <ErrorState message={load.message} onRetry={() => fetchState()} />
      </section>
    );
  }

  const { data } = load;
  const current = data.readers.find((r) => r.key === active) ?? data.readers[0];
  const genEntries = data.readers.filter((r) => gen[r.key] && gen[r.key]!.status !== "idle");

  return (
    <section className="max-w-6xl">
      <PageTitle>{t("nav.newsletter")}</PageTitle>
      <p className="mt-2 text-sm text-fg-sub">{t("newsletter.intro", { n: data.adopted_total })}</p>

      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={() => requestGenerate("all")}
          disabled={running || anySaving}
          className={`${BTN_STRONG} px-3 py-1.5 text-sm`}
        >
          {t("newsletter.generate_all")}
        </button>
        <span className="text-xs text-fg-sub tabular-nums">{t("newsletter.issue", { date: data.issue_date })}</span>
      </div>

      {confirm !== null && !running && (
        <ConfirmBar
          disabled={anySaving}
          onConfirm={() => void runGenerate(confirm === "all" ? data.readers.map((r) => r.key) : [confirm])}
          onCancel={() => setConfirm(null)}
        />
      )}

      {genEntries.length > 0 && (
        <ul className="mt-3 space-y-1 text-sm" data-testid="gen-status">
          {genEntries.map((r) => {
            const g = gen[r.key]!;
            if (g.status === "error") {
              return (
                <li key={r.key} role="alert" className={ALERT_DANGER}>
                  {t("newsletter.gen_failed", { reader: labels.reader(r.reader), message: g.message })}
                </li>
              );
            }
            return (
              <li key={r.key} className="text-fg" role={g.status === "working" ? "status" : undefined}>
                {t("newsletter.reader_colon", { reader: labels.reader(r.reader) })}
                <span>{g.status === "working" ? t("newsletter.gen_working") : t("newsletter.gen_done")}</span>
                {g.status === "ok" &&
                  warningTexts(g.warnings, g.codes).map((w, i) => (
                    <p key={i} data-testid="gen-warning" className="ml-4 text-xs text-warn">
                      {t("newsletter.gen_warning", { text: w })}
                    </p>
                  ))}
              </li>
            );
          })}
        </ul>
      )}

      <div role="tablist" aria-label={t("newsletter.readers")} className="mt-5 flex flex-wrap gap-1 border-b border-line">
        {data.readers.map((r) => {
          const tags = tabLabels(r, isDirty(r, edits));
          const on = r.key === active;
          return (
            <button
              key={r.key}
              type="button"
              role="tab"
              id={`tab-${r.key}`}
              ref={(el) => {
                tabRefs.current[r.key] = el;
              }}
              aria-selected={on}
              aria-controls={on ? `panel-${r.key}` : undefined}
              tabIndex={on ? 0 : -1}
              onClick={() => setActive(r.key)}
              onKeyDown={(e) => {
                const keys = data.readers.map((x) => x.key);
                const i = keys.indexOf(r.key);
                let next: number | null = null;
                if (e.key === "ArrowRight") next = (i + 1) % keys.length;
                else if (e.key === "ArrowLeft") next = (i - 1 + keys.length) % keys.length;
                else if (e.key === "Home") next = 0;
                else if (e.key === "End") next = keys.length - 1;
                if (next === null) return;
                e.preventDefault();
                setActive(keys[next]);
                tabRefs.current[keys[next]]?.focus();
              }}
              className={`-mb-px rounded-t-md border px-3 py-2 text-sm ${
                on ? "border-line border-b-surface bg-surface font-medium text-fg" : "border-transparent text-fg-sub hover:bg-fg/5"
              }`}
            >
              {newsletterTabTitle(r.reader, r.title)}
              {tags.map((l) => (
                <span key={l.key} className={`ml-1.5 rounded px-1.5 py-0.5 text-xs ${l.danger ? CHIP_DANGER : CHIP}`}>
                  {t(l.labelKey)}
                </span>
              ))}
            </button>
          );
        })}
      </div>

      <div role="tabpanel" id={`panel-${current.key}`} aria-labelledby={`tab-${current.key}`} className="rounded-b-md border border-t-0 border-line bg-surface p-4">
        <ReaderPanel
          key={current.key}
          r={current}
          issueDate={data.issue_date}
          text={textOf(current, edits)}
          dirty={isDirty(current, edits)}
          busy={running || saves[current.key]?.status === "saving"}
          locked={queued[current.key] === true}
          working={gen[current.key]?.status === "working"}
          save={saves[current.key] ?? { status: "idle" }}
          copyNotice={copies[current.key] ?? null}
          mobileView={mobileView}
          setMobileView={setMobileView}
          onChange={(v) => {
            setEdits((e) => ({ ...e, [current.key]: v }));
            setSaves((s) => ({ ...s, [current.key]: { status: "idle" } }));
          }}
          onSave={() => void save(current)}
          onCopy={() => void copy(current)}
          onDownload={(kind) => download(current, data.issue_date, kind)}
          tick={ticks[current.key] ?? 0}
          onRegenerate={() => requestGenerate(current.key)}
        />
      </div>

      {data.excluded.length > 0 && (
        <div className="mt-6">
          <h2 className="mb-2 text-base font-semibold">{t("newsletter.excluded_title")}</h2>
          <ul data-testid="excluded-list" className="space-y-1 text-sm text-fg">
            {data.excluded.map((x, i) => (
              <li key={`${x.id}-${i}`} className="rounded-lg border border-line bg-surface px-3 py-2">
                <Link to={`/reports/${x.id}`} target="_blank" rel="noopener noreferrer" className={LINK}>
                  {x.title}
                </Link>
                <span className="ml-2 text-fg-sub">
                  {excludedReasonText(x)}
                  {x.reader ? t("newsletter.excluded_reader", { reader: labels.reader(x.reader) }) : ""}
                </span>
                {x.code === USED_CODE && (
                  <button
                    type="button"
                    onClick={() => void addBack(x.id)}
                    disabled={returning[x.id] === true}
                    className={`${BTN} ml-3 px-2.5 py-0.5 text-xs`}
                  >
                    {t("newsletter.add_back")}
                  </button>
                )}
                {returnErrors[x.id] && (
                  <p role="alert" className={`${ALERT_DANGER} mt-2`}>
                    {returnErrors[x.id]}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function ConfirmBar({ disabled, onConfirm, onCancel }: { disabled: boolean; onConfirm: () => void; onCancel: () => void }) {
  const t = useT();
  return (
    <div role="group" aria-label={t("newsletter.confirm_group")} className={`${ALERT_WARN} mt-3`}>
      <p>{t("newsletter.confirm_text")}</p>
      <div className="mt-2 flex gap-2">
        <button type="button" onClick={onConfirm} disabled={disabled} className={`${BTN_STRONG} px-3 py-1 text-sm`}>
          {t("newsletter.confirm_yes")}
        </button>
        <button type="button" onClick={onCancel} className={`${BTN} px-3 py-1 text-sm`}>
          {t("newsletter.cancel")}
        </button>
      </div>
    </div>
  );
}

interface PanelProps {
  r: ReaderState;
  issueDate: string;
  text: string;
  dirty: boolean;
  busy: boolean;
  /** In a generate run that has not reached the end: no typing, no saving. */
  locked: boolean;
  working: boolean;
  save: SaveStatus;
  copyNotice: CopyNotice;
  mobileView: "edit" | "preview";
  setMobileView: (v: "edit" | "preview") => void;
  onChange: (v: string) => void;
  onSave: () => void;
  onCopy: () => void;
  onDownload: (kind: "html" | "md") => void;
  /** Goes up on each success of this panel: the check next to its buttons. */
  tick: number;
  onRegenerate: () => void;
}

const BUTTON = `${BTN} px-3 py-1.5 text-sm`;

function ReaderPanel(p: PanelProps) {
  const { r } = p;
  const t = useT();
  const debounced = useDebounced(p.text, PREVIEW_DEBOUNCE_MS);
  const blocks = useMemo(() => parseNewsletter(debounced), [debounced]);

  return (
    <div>
      <div>
        <h2 className="text-sm font-semibold">{t("newsletter.planned_title")}</h2>
        {r.planned.length === 0 ? (
          <p className="mt-1 text-sm text-fg-sub">{t("newsletter.planned_empty")}</p>
        ) : (
          <ol data-testid="planned-list" className="mt-1 list-decimal space-y-0.5 pl-5 text-sm">
            {r.planned.map((x) => (
              <li key={x.id}>
                <Link to={`/reports/${x.id}`} target="_blank" rel="noopener noreferrer" className={LINK}>
                  {x.title}
                </Link>
                <span className="ml-2 text-fg-sub tabular-nums">{t("newsletter.score", { score: x.score })}</span>
              </li>
            ))}
          </ol>
        )}
      </div>

      {r.draft?.check === "needs_review" && (
        <div data-testid="check-note" className={`${ALERT_DANGER} mt-3`}>
          <p className="font-medium">{t("badge.needs_review")}</p>
          {r.draft.check_note && <p className="mt-1">{codedText(r.draft.check_note_code, r.draft.check_note_params, r.draft.check_note)}</p>}
        </div>
      )}
      {r.draft?.stale && (
        <div data-testid="stale-note" className={`${ALERT_WARN} mt-3`}>
          {t("newsletter.stale")}
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {r.draft && (
          <>
            <button type="button" className={BUTTON} onClick={p.onSave} disabled={!p.dirty || p.save.status === "saving" || p.locked}>
              {p.save.status === "saving" ? t("newsletter.saving") : t("newsletter.save")}
            </button>
            <button type="button" className={BUTTON} onClick={p.onCopy}>
              {t("newsletter.copy")}
            </button>
            <button type="button" className={BUTTON} onClick={() => p.onDownload("html")}>
              {t("newsletter.download_html")}
            </button>
            <button type="button" className={BUTTON} onClick={() => p.onDownload("md")}>
              {t("newsletter.download_md")}
            </button>
          </>
        )}
        <button type="button" className={BUTTON} onClick={p.onRegenerate} disabled={p.busy}>
          {p.working ? t("newsletter.generating") : t("newsletter.regenerate_one")}
        </button>
        <SavedTick signal={p.tick} />
      </div>

      {p.save.status === "saved" && (
        <p role="status" className={`${FADE_IN} mt-2 text-sm text-fg`}>
          {t("newsletter.saved")}
        </p>
      )}
      {p.save.status === "error" && (
        <p role="alert" className={`${ALERT_DANGER} mt-2`}>
          {p.save.message}
        </p>
      )}
      {p.copyNotice?.kind === "ok" && (
        <p role="status" className={`${FADE_IN} mt-2 text-sm text-fg`}>
          {t(p.copyNotice.key)}
        </p>
      )}
      {p.copyNotice?.kind === "error" && (
        <p role="alert" className={`${ALERT_DANGER} mt-2`}>
          {t(p.copyNotice.key)}
        </p>
      )}

      {r.draft ? (
        <>
          <div className="mt-3 flex gap-1 lg:hidden" role="group" aria-label={t("newsletter.view")}>
            {(["edit", "preview"] as const).map((v) => (
              <button
                key={v}
                type="button"
                aria-pressed={p.mobileView === v}
                onClick={() => p.setMobileView(v)}
                className={`rounded-md border border-line-strong px-3 py-1 text-sm transition-[background-color] duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-focus ${p.mobileView === v ? SEG_ON : "text-fg hover:bg-fg/5"}`}
              >
                {v === "edit" ? t("newsletter.view_edit") : t("newsletter.view_preview")}
              </button>
            ))}
          </div>
          <div className="mt-3 grid gap-4 lg:grid-cols-2">
            <div className={`${p.mobileView === "edit" ? "block" : "hidden"} lg:block`}>
              <label htmlFor={`edit-${r.key}`} className="mb-1 block text-xs font-medium text-fg-sub">
                {t("newsletter.edit_label")}
              </label>
              <textarea
                id={`edit-${r.key}`}
                value={p.text}
                readOnly={p.locked}
                onChange={(e) => p.onChange(e.target.value)}
                spellCheck={false}
                className={`${INPUT} h-[28rem] w-full p-2 font-mono text-sm leading-[1.7]`}
              />
            </div>
            <div className={`${p.mobileView === "preview" ? "block" : "hidden"} lg:block`}>
              <p className="mb-1 text-xs font-medium text-fg-sub">{t("newsletter.preview_label")}</p>
              <div className="h-[28rem] overflow-auto rounded-md border border-line p-3">
                <NewsletterPreview blocks={blocks} />
              </div>
            </div>
          </div>
        </>
      ) : (
        <p className="mt-3 rounded-md border border-dashed border-line-strong p-4 text-sm text-fg-sub">
          {t("newsletter.not_generated")}
        </p>
      )}
    </div>
  );
}
