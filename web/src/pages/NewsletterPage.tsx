import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { NewsletterPreview } from "../components/NewsletterPreview";
import { ErrorState, LoadingBlock } from "../components/StateViews";
import { ApiError, apiFetch, isAbort, saveBlob } from "../lib/api";
import { copyRich } from "../lib/clipboard";
import { parseNewsletter, toHtmlDocument, toHtmlFragment } from "../lib/newsletterMarkdown";
import { SAVE_TIMEOUT_MS, withTimeout } from "../lib/timeout";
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

const CONFLICT_MESSAGE = "這份已在別處更新，請重新整理後再改";
const OVERWRITE_WARNING = "重新產生會蓋掉你的修改";
const COPY_FAILED = "複製失敗，請在預覽中手動選取複製";

type LoadState =
  | { status: "loading" }
  | { status: "ok"; data: NewsletterState }
  | { status: "error"; message: string };

type GenState = { status: "idle" } | { status: "working" } | { status: "ok"; warnings: string[] } | { status: "error"; message: string };
type SaveStatus = { status: "idle" } | { status: "saving" } | { status: "saved" } | { status: "error"; message: string };
type CopyNotice = { kind: "ok" | "error"; text: string } | null;
type Confirm = null | "all" | NewsletterReaderKey;

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : "發生未預期的錯誤，請重新整理";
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

function tabLabels(r: ReaderState, dirty: boolean): string[] {
  if (!r.draft) return ["未產生"];
  const labels: string[] = [];
  if (r.draft.check === "needs_review") labels.push("需人工確認");
  if (r.draft.edited || dirty) labels.push("已修改");
  if (r.draft.stale) labels.push("建議重新產生");
  return labels;
}

export default function NewsletterPage() {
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
            setGen((g) => ({ ...g, [key]: { status: "ok", warnings } }));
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
    [replaceReader],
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
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      const message = err instanceof ApiError && err.status === 409 ? CONFLICT_MESSAGE : messageOf(err);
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
        [r.key]: { kind: "ok", text: how === "rich" ? "已複製（帶格式）" : "已複製（純文字：這個瀏覽器不支援帶格式）" },
      }));
    } catch (err) {
      console.error("[newsletter] copy failed", err);
      setCopies((c) => ({ ...c, [r.key]: { kind: "error", text: COPY_FAILED } }));
    }
  };

  const download = (r: ReaderState, issueDate: string, kind: "html" | "md") => {
    const text = textOf(r, edits);
    const name = `newsletter-${r.key}-${issueDate}.${kind}`;
    if (kind === "md") {
      saveBlob(new Blob([text], { type: "text/markdown;charset=utf-8" }), name);
      return;
    }
    const html = toHtmlDocument(parseNewsletter(text), `${r.title}電子報（${issueDate}）`);
    saveBlob(new Blob([html], { type: "text/html;charset=utf-8" }), name);
  };

  if (load.status === "loading") {
    return (
      <section>
        <h1 className="mb-4 text-xl font-semibold">電子報</h1>
        <LoadingBlock rows={4} />
      </section>
    );
  }
  if (load.status === "error") {
    return (
      <section>
        <h1 className="mb-4 text-xl font-semibold">電子報</h1>
        <ErrorState message={load.message} onRetry={() => fetchState()} />
      </section>
    );
  }

  const { data } = load;
  const current = data.readers.find((r) => r.key === active) ?? data.readers[0];
  const genEntries = data.readers.filter((r) => gen[r.key] && gen[r.key]!.status !== "idle");

  return (
    <section className="max-w-6xl">
      <h1 className="text-xl font-semibold">電子報</h1>
      <p className="mt-2 text-sm text-slate-600">
        只用已採用的報告（目前 {data.adopted_total} 篇），一份給業務、研發、PM、主管。系統不寄信，複製後請自己寄。
      </p>

      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={() => requestGenerate("all")}
          disabled={running || anySaving}
          className="rounded-md bg-sky-700 px-3 py-1.5 text-sm text-white hover:bg-sky-800 disabled:cursor-wait disabled:opacity-60"
        >
          產生四份電子報
        </button>
        <span className="text-xs text-slate-500">期別：{data.issue_date}</span>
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
                <li key={r.key} role="alert" className="rounded-md border border-red-300 bg-red-50 p-2 text-red-900">
                  {r.reader}：失敗：{g.message}
                </li>
              );
            }
            return (
              <li key={r.key} className="text-slate-700" role={g.status === "working" ? "status" : undefined}>
                {r.reader}：<span>{g.status === "working" ? "產生中…" : "完成"}</span>
                {g.status === "ok" &&
                  g.warnings.map((w, i) => (
                    <p key={i} data-testid="gen-warning" className="ml-4 text-xs text-amber-800">
                      注意：{w}
                    </p>
                  ))}
              </li>
            );
          })}
        </ul>
      )}

      <div role="tablist" aria-label="讀者" className="mt-5 flex flex-wrap gap-1 border-b border-slate-200">
        {data.readers.map((r) => {
          const labels = tabLabels(r, isDirty(r, edits));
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
                on ? "border-slate-200 border-b-white bg-white font-medium" : "border-transparent text-slate-600 hover:bg-slate-100"
              }`}
            >
              {r.title}
              {labels.map((l) => (
                <span key={l} className="ml-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">
                  {l}
                </span>
              ))}
            </button>
          );
        })}
      </div>

      <div role="tabpanel" id={`panel-${current.key}`} aria-labelledby={`tab-${current.key}`} className="rounded-b-md border border-t-0 border-slate-200 bg-white p-4">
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
          onRegenerate={() => requestGenerate(current.key)}
        />
      </div>

      {data.excluded.length > 0 && (
        <div className="mt-6">
          <h2 className="mb-2 text-base font-semibold">未放入的採用報告</h2>
          <ul data-testid="excluded-list" className="space-y-1 text-sm text-slate-700">
            {data.excluded.map((x, i) => (
              <li key={`${x.id}-${i}`} className="rounded-md border border-slate-200 bg-white px-3 py-2">
                <Link to={`/reports/${x.id}`} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">
                  {x.title}
                </Link>
                <span className="ml-2 text-slate-600">
                  {x.reason}
                  {x.reader ? `（讀者：${x.reader}）` : ""}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function ConfirmBar({ disabled, onConfirm, onCancel }: { disabled: boolean; onConfirm: () => void; onCancel: () => void }) {
  return (
    <div role="group" aria-label="確認重新產生" className="mt-3 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
      <p>{OVERWRITE_WARNING}。要繼續嗎？</p>
      <div className="mt-2 flex gap-2">
        <button type="button" onClick={onConfirm} disabled={disabled} className="rounded-md bg-amber-700 px-3 py-1 text-white hover:bg-amber-800 disabled:cursor-not-allowed disabled:opacity-50">
          確定重新產生
        </button>
        <button type="button" onClick={onCancel} className="rounded-md border border-slate-300 bg-white px-3 py-1 hover:bg-slate-50">
          取消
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
  onRegenerate: () => void;
}

const BUTTON = "rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50";

function ReaderPanel(p: PanelProps) {
  const { r } = p;
  const debounced = useDebounced(p.text, PREVIEW_DEBOUNCE_MS);
  const blocks = useMemo(() => parseNewsletter(debounced), [debounced]);

  return (
    <div>
      <div>
        <h2 className="text-sm font-semibold">放入的報告</h2>
        {r.planned.length === 0 ? (
          <p className="mt-1 text-sm text-slate-500">沒有適合這類讀者的採用報告。</p>
        ) : (
          <ol data-testid="planned-list" className="mt-1 list-decimal space-y-0.5 pl-5 text-sm">
            {r.planned.map((x) => (
              <li key={x.id}>
                <Link to={`/reports/${x.id}`} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">
                  {x.title}
                </Link>
                <span className="ml-2 text-slate-500">（{x.score} 分）</span>
              </li>
            ))}
          </ol>
        )}
      </div>

      {r.draft?.check === "needs_review" && (
        <div data-testid="check-note" className="mt-3 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-900">
          <p className="font-medium">需人工確認</p>
          {r.draft.check_note && <p className="mt-1">{r.draft.check_note}</p>}
        </div>
      )}
      {r.draft?.stale && (
        <div data-testid="stale-note" className="mt-3 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          採用的報告有變動，建議重新產生
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {r.draft && (
          <>
            <button type="button" className={BUTTON} onClick={p.onSave} disabled={!p.dirty || p.save.status === "saving" || p.locked}>
              {p.save.status === "saving" ? "儲存中…" : "儲存修改"}
            </button>
            <button type="button" className={BUTTON} onClick={p.onCopy}>
              複製
            </button>
            <button type="button" className={BUTTON} onClick={() => p.onDownload("html")}>
              下載 HTML
            </button>
            <button type="button" className={BUTTON} onClick={() => p.onDownload("md")}>
              下載 Markdown
            </button>
          </>
        )}
        <button type="button" className={BUTTON} onClick={p.onRegenerate} disabled={p.busy}>
          {p.working ? "產生中…" : "重新產生這份"}
        </button>
      </div>

      {p.save.status === "saved" && (
        <p role="status" className="mt-2 text-sm text-green-800">
          已儲存
        </p>
      )}
      {p.save.status === "error" && (
        <p role="alert" className="mt-2 rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900">
          {p.save.message}
        </p>
      )}
      {p.copyNotice?.kind === "ok" && (
        <p role="status" className="mt-2 text-sm text-green-800">
          {p.copyNotice.text}
        </p>
      )}
      {p.copyNotice?.kind === "error" && (
        <p role="alert" className="mt-2 rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900">
          {p.copyNotice.text}
        </p>
      )}

      {r.draft ? (
        <>
          <div className="mt-3 flex gap-1 lg:hidden" role="group" aria-label="檢視">
            {(["edit", "preview"] as const).map((v) => (
              <button
                key={v}
                type="button"
                aria-pressed={p.mobileView === v}
                onClick={() => p.setMobileView(v)}
                className={`rounded-md border px-3 py-1 text-sm ${p.mobileView === v ? "border-sky-700 bg-sky-50" : "border-slate-300 bg-white"}`}
              >
                {v === "edit" ? "編輯" : "預覽"}
              </button>
            ))}
          </div>
          <div className="mt-3 grid gap-4 lg:grid-cols-2">
            <div className={`${p.mobileView === "edit" ? "block" : "hidden"} lg:block`}>
              <label htmlFor={`edit-${r.key}`} className="mb-1 block text-xs font-medium text-slate-600">
                編輯內容
              </label>
              <textarea
                id={`edit-${r.key}`}
                value={p.text}
                readOnly={p.locked}
                onChange={(e) => p.onChange(e.target.value)}
                spellCheck={false}
                className="h-[28rem] w-full rounded-md border border-slate-300 p-2 font-mono text-sm"
              />
            </div>
            <div className={`${p.mobileView === "preview" ? "block" : "hidden"} lg:block`}>
              <p className="mb-1 text-xs font-medium text-slate-600">預覽</p>
              <div className="h-[28rem] overflow-auto rounded-md border border-slate-200 p-3">
                <NewsletterPreview blocks={blocks} />
              </div>
            </div>
          </div>
        </>
      ) : (
        <p className="mt-3 rounded-md border border-dashed border-slate-300 p-4 text-sm text-slate-600">
          這份還沒有產生。按「重新產生這份」或上面的「產生四份電子報」。
        </p>
      )}
    </div>
  );
}
