import { useEffect, useState, type ReactNode } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { Badges, RelevanceTag } from "../components/Badges";
import { CurationPanel } from "../components/CurationPanel";
import { Highlight } from "../components/Highlight";
import { EmptyState, ErrorState, LoadingBlock } from "../components/StateViews";
import { ApiError, apiFetch, isAbort } from "../lib/api";
import { reportBadges, uploadBadges } from "../lib/badges";
import { formatDate, formatDateTime } from "../lib/format";
import { safeExternalUrl } from "../lib/safeUrl";
import { ALERT_DANGER, ALERT_WARN, BTN_STRONG, CARD, LINK, SEG_ON } from "../lib/ui";
import type { EnglishVersion, EnglishWriteResult, NumberEvidence, ReportDetail } from "../lib/types";

type DetailState =
  | { status: "loading" }
  | { status: "ok"; data: ReportDetail }
  | { status: "missing" }
  | { status: "error"; message: string };

/** Where "back" goes: the 挑選與歸類 list the user came from (with its filters), else /curate. */
export function backTarget(state: unknown): string {
  const from = (state as { from?: unknown } | null)?.from;
  if (typeof from !== "string" || from.startsWith("//")) return "/curate";
  if (from === "/curate" || from.startsWith("/curate?")) return from;
  return "/curate";
}

export default function ReportDetailPage() {
  const { id = "" } = useParams();
  const location = useLocation();
  const back = backTarget(location.state);
  const validId = /^\d{1,9}$/.test(id);
  const [state, setState] = useState<DetailState>(validId ? { status: "loading" } : { status: "missing" });
  const [reload, setReload] = useState(0);

  useEffect(() => {
    if (!validId) {
      setState({ status: "missing" });
      return;
    }
    const ac = new AbortController();
    setState({ status: "loading" });
    apiFetch<ReportDetail>(`/api/reports/${id}`, { signal: ac.signal })
      .then((data) => setState({ status: "ok", data }))
      .catch((err) => {
        if (isAbort(err)) return;
        if (err instanceof ApiError && err.status === 401) return;
        if (err instanceof ApiError && err.status === 404) setState({ status: "missing" });
        else setState({ status: "error", message: err instanceof ApiError ? err.message : "發生未預期的錯誤" });
      });
    return () => ac.abort();
  }, [id, validId, reload]);

  return (
    <section className="max-w-5xl">
      <Link to={back} className={`${LINK} text-sm`}>
        ← 回到挑選與歸類
      </Link>
      <div className="mt-3">
        {state.status === "loading" && <LoadingBlock rows={4} label="報告載入中…" />}
        {state.status === "missing" && (
          <EmptyState title={`找不到這篇報告（#${id}）`}>
            <Link to="/curate" className={LINK}>
              回到挑選與歸類
            </Link>
          </EmptyState>
        )}
        {state.status === "error" && <ErrorState message={state.message} onRetry={() => setReload((n) => n + 1)} />}
        {state.status === "ok" && (
          <Detail
            key={state.data.id}
            r={state.data}
            onEnglish={(reportId, english) =>
              // only for the report still on screen (the user may have moved on while it was written)
              setState((s) =>
                s.status === "ok" && s.data.id === reportId ? { status: "ok", data: { ...s.data, english } } : s,
              )
            }
          />
        )}
      </div>
    </section>
  );
}

function ExternalLink({ url, children }: { url: string | null; children: ReactNode }) {
  const safe = safeExternalUrl(url);
  if (!safe) return <span className="break-all">{children}</span>;
  return (
    <a href={safe} target="_blank" rel="noopener noreferrer" className={`${LINK} break-all`}>
      {children}
    </a>
  );
}

function Warn({ tone, title, children }: { tone: "red" | "orange" | "gray"; title: string; children?: ReactNode }) {
  const cls = {
    red: "bg-danger-base/20 text-danger",
    orange: "bg-warn-base/18 text-warn",
    gray: "bg-chip text-fg",
  }[tone];
  return (
    <li className={`rounded-lg px-3 py-2.5 ${cls}`}>
      <p className="font-semibold">{title}</p>
      {children && <div className="mt-1 text-sm">{children}</div>}
    </li>
  );
}

function Warnings({ r }: { r: ReportDetail }) {
  const items: ReactNode[] = [];
  if (r.snippet_only) {
    items.push(
      <Warn key="snippet" tone="orange" title="僅依搜尋摘要">
        沒有讀到全文，摘要只根據搜尋結果的片段。
      </Warn>,
    );
  }
  if (r.needs_review) {
    items.push(
      <Warn key="review" tone="red" title="需人工確認">
        {r.summary_check_note ?? "摘要中的數字沒有全部在原文找到。"}
      </Warn>,
    );
  }
  if (r.duplicate_of !== null) {
    items.push(
      <Warn key="dup" tone="gray" title="近似重複">
        {r.duplicate_reason && <p>{r.duplicate_reason}</p>}
        <Link to={`/reports/${r.duplicate_of}`} className={LINK}>
          原報告 #{r.duplicate_of}
        </Link>
      </Warn>,
    );
  }
  if (r.content_insufficient) items.push(<Warn key="short" tone="gray" title="內容不足" />);
  if (r.status === "excluded") {
    items.push(
      <Warn key="excluded" tone="gray" title="已排除">
        {r.status_reason}
      </Warn>,
    );
  }
  for (const [i, w] of r.warnings.entries()) items.push(<Warn key={`w${i}`} tone="red" title={w} />);
  if (!items.length) return null;
  return (
    <ul data-testid="warnings" aria-label="警示" className="mb-4 space-y-2">
      {items}
    </ul>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[8rem_1fr] gap-2 border-t border-line py-1.5 text-sm first:border-t-0">
      <dt className="text-fg-sub">{label}</dt>
      <dd className="min-w-0">{children ?? "—"}</dd>
    </div>
  );
}

function textOf(item: unknown): string {
  if (typeof item === "string") return item;
  if (item && typeof item === "object") {
    const o = item as Record<string, unknown>;
    if (o.value !== undefined) return [o.type, o.value].filter((x) => x !== undefined && x !== null).join("：");
  }
  return JSON.stringify(item);
}

function Section({ title, children, testId }: { title: string; children: ReactNode; testId?: string }) {
  return (
    <section className="mt-6" data-testid={testId}>
      <h2 className="mb-2 text-base font-semibold">{title}</h2>
      {children}
    </section>
  );
}

const READER_EN: Record<string, string> = { 業務: "Sales", 研發: "R&D", PM: "Product management", 主管: "Executives" };

type OnEnglish = (reportId: number, english: EnglishVersion) => void;

function Detail({ r, onEnglish }: { r: ReportDetail; onEnglish: OnEnglish }) {
  const showFinal = r.final_url && r.final_url !== r.url;
  const isUpload = r.source_type === "upload";
  // an uploaded report has no public address: only an https SharePoint link may be shown, never upload://
  const safeSharepoint = safeExternalUrl(r.sharepoint_url);
  const sharepointUrl = safeSharepoint?.startsWith("https:") ? safeSharepoint : null;
  // kept here, not in EnglishView: switching to 中文 and back must not forget a request in progress
  const [write, setWrite] = useState<WriteState>({ status: "idle" });
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const english = params.get("lang") === "en";
  const setLanguage = (en: boolean) => {
    const next = new URLSearchParams(params);
    if (en) next.set("lang", "en");
    else next.delete("lang");
    // keep location.state: the "back to the list" link reads the list address from it
    setParams(next, { replace: true, state: location.state });
  };
  return (
    <article>
      <Warnings r={r} />
      <h1 className="font-title text-xl font-medium">{r.title || `（沒有標題）#${r.id}`}</h1>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <RelevanceTag level={r.relevance_level} />
        <Badges badges={[...reportBadges(r), ...uploadBadges(r, { internalLabel: true })]} />
      </div>
      <dl className="mt-4 rounded-xl border border-line bg-surface px-4 py-2">
        {isUpload ? (
          <>
            <Row label="來源類型">內部購買</Row>
            <Row label="授權範圍">{r.license_scope || null}</Row>
            <Row label="原文連結">
              {sharepointUrl ? (
                <ExternalLink url={sharepointUrl}>{sharepointUrl}</ExternalLink>
              ) : (
                "內部購買（無公開連結）"
              )}
            </Row>
          </>
        ) : (
          <Row label="原文連結">
            <ExternalLink url={r.url}>{r.url}</ExternalLink>
          </Row>
        )}
        {showFinal && !isUpload && (
          <Row label="轉址後網址">
            <ExternalLink url={r.final_url}>{r.final_url}</ExternalLink>
          </Row>
        )}
        <Row label="來源">{r.source_domain}</Row>
        <Row label="發布者">{r.publisher}</Row>
        <Row label="發布日期">{formatDate(r.published_at)}</Row>
        <Row label="找到時間">{formatDateTime(r.found_at)}</Row>
        <Row label="摘要時間">{formatDateTime(r.summarized_at)}</Row>
        <Row label="相關度理由">{r.relevance_reason}</Row>
        <Row label="類別">{[r.category, r.subcategory].filter(Boolean).join(" / ") || "—"}</Row>
        {r.category_note && <Row label="類別備註">{r.category_note}</Row>}
        <Row label="主要讀者">{r.primary_reader}</Row>
        <Row label="主題">{r.topic_ids.join(", ") || "—"}</Row>
        <Row label="報告類型">{r.report_type}</Row>
      </dl>

      <CurationPanel reportId={r.id} reportStatus={r.status} />

      <LanguageSwitch english={english} onChange={setLanguage} />
      {english ? (
        <EnglishView r={r} onEnglish={onEnglish} write={write} setWrite={setWrite} />
      ) : (
        <>
          <Section title="摘要">
            {r.summary ? (
              <p className={`${CARD} whitespace-pre-wrap leading-[1.7]`}>
                {r.summary}
              </p>
            ) : (
              <p className="text-fg-sub">{r.summary_pending ? "待摘要（還沒有摘要）" : "沒有摘要"}</p>
            )}
          </Section>

          {r.key_points.length > 0 && (
            <Section title="重點">
              <ol className="list-decimal space-y-1.5 pl-6 leading-[1.7]">
                {r.key_points.map((p, i) => (
                  <li key={i}>{textOf(p)}</li>
                ))}
              </ol>
            </Section>
          )}

          {r.key_numbers.length > 0 && (
            <Section title="關鍵數據">
              <ul className="list-disc space-y-1.5 pl-6 leading-[1.7]">
                {r.key_numbers.map((n, i) => (
                  <li key={i}>{textOf(n)}</li>
                ))}
              </ul>
            </Section>
          )}

          {r.readers.length > 0 && (
            <Section title="讀者">
              {r.reader_reason_flag && (
                <p className={`${ALERT_WARN} mb-2`}>
                  讀者理由提示：{r.reader_reason_flag}
                </p>
              )}
              <table className="w-full rounded-xl border border-line bg-surface text-left text-sm">
                <thead className="text-xs text-fg-sub">
                  <tr>
                    <th className="px-3 py-2 font-medium">讀者</th>
                    <th className="px-3 py-2 font-medium">分數</th>
                    <th className="px-3 py-2 font-medium">理由</th>
                  </tr>
                </thead>
                <tbody>
                  {r.readers.map((x, i) => {
                    const primary = x.reader !== undefined && x.reader === r.primary_reader;
                    return (
                      <tr key={i} className={`border-t border-line ${primary ? "font-semibold" : ""}`}>
                        <td className="px-3 py-2">
                          {x.reader ?? "—"}
                          {primary && <span className="ml-1 text-xs text-fg-sub">（主要讀者）</span>}
                        </td>
                        <td className="px-3 py-2 tabular-nums">{x.score ?? "—"}</td>
                        <td className="px-3 py-2">{x.reason ?? "—"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </Section>
          )}
        </>
      )}

      <Section title={`數字對照（${r.number_evidence.length}）`} testId="number-evidence">
        {r.number_evidence.length === 0 ? (
          <p className="text-fg-sub">摘要、重點、讀者理由裡沒有需要對照的數字。</p>
        ) : (
          <EvidenceTable rows={r.number_evidence} omittedDefault={omittedText(isUpload, sharepointUrl !== null)} />
        )}
      </Section>
    </article>
  );
}

/** What the API sends for every number whose source sentence was left out (see EVIDENCE_OMITTED in routes_reports.py). */
const GENERIC_OMITTED = "對照省略：請看原文連結";

/** An uploaded report has no public original: point to SharePoint when it has a link, otherwise say there is none. */
function omittedText(isUpload: boolean, hasSharepoint: boolean): string {
  if (!isUpload) return GENERIC_OMITTED;
  return hasSharepoint ? "對照省略：請看 SharePoint 上的原檔" : "對照省略：內部購買報告，沒有公開原文";
}

function EvidenceTable({ rows, omittedDefault }: { rows: NumberEvidence[]; omittedDefault: string }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-line bg-surface">
      <table className="w-full min-w-[760px] text-left text-sm">
        <thead className="text-xs text-fg-sub">
          <tr>
            <th className="px-3 py-2 font-medium">數字</th>
            <th className="px-3 py-2 font-medium">出現在</th>
            <th className="px-3 py-2 font-medium">AI 有引用</th>
            <th className="px-3 py-2 font-medium">原文句子</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((e, i) => (
            <tr key={i} data-testid="evidence-row" className="border-t border-line align-top">
              <td className="whitespace-nowrap px-3 py-2 font-semibold tabular-nums">{e.number}</td>
              <td className="px-3 py-2 text-xs text-fg-sub">{e.places.map((p) => p.field).join("、") || "—"}</td>
              <td className="px-3 py-2">{e.cited_by_ai ? "是" : "否"}</td>
              <td className="px-3 py-2">
                {e.found && e.source_sentence ? (
                  <Highlight text={e.source_sentence} needle={e.number} />
                ) : e.found && e.omitted ? (
                  <span className="text-fg-sub">{!e.omitted_reason || e.omitted_reason === GENERIC_OMITTED ? omittedDefault : e.omitted_reason}</span>
                ) : (
                  <span className="font-semibold text-danger">原文找不到這個數字</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LanguageSwitch({ english, onChange }: { english: boolean; onChange: (english: boolean) => void }) {
  const base =
    "px-3 py-1 text-sm transition-[background-color] duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-focus";
  const on = SEG_ON;
  const off = "text-fg hover:bg-fg/5";
  return (
    <div className="mt-6 inline-flex divide-x divide-line-strong overflow-hidden rounded-md border border-line-strong" role="group" aria-label="摘要語言">
      <button type="button" aria-pressed={!english} className={`${base} ${english ? off : on}`} onClick={() => onChange(false)}>
        中文
      </button>
      <button type="button" aria-pressed={english} className={`${base} ${english ? on : off}`} onClick={() => onChange(true)}>
        English
      </button>
    </div>
  );
}

type WriteState = { status: "idle" } | { status: "working" } | { status: "error"; message: string };

function EnglishView({
  r,
  onEnglish,
  write,
  setWrite,
}: {
  r: ReportDetail;
  onEnglish: OnEnglish;
  write: WriteState;
  setWrite: (w: WriteState) => void;
}) {
  const en = r.english;

  const generate = () => {
    setWrite({ status: "working" });
    apiFetch<EnglishWriteResult>(`/api/reports/${r.id}/english`, { method: "PUT", json: {} })
      .then((res) => {
        if (!res.english) throw new ApiError(0, "伺服器沒有回傳英文版，請重新整理");
        for (const w of res.warnings) console.warn("[english]", r.id, w);
        setWrite({ status: "idle" });
        onEnglish(r.id, res.english);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
        const message = err instanceof ApiError ? err.message : "發生未預期的錯誤";
        console.error("[english]", r.id, message);
        setWrite({ status: "error", message: `英文版產生失敗：${message}` });
      });
  };

  if (!en) {
    return (
      <Section title="English summary" testId="english">
        {!r.english_available ? (
          <p className="text-fg-sub">這篇還沒有中文摘要，無法產生英文版。</p>
        ) : (
          <div className="rounded-xl border border-line bg-surface p-4">
            <p className="text-sm text-fg-sub">
              這篇還沒有英文版。按下按鈕後由 AI 從原文寫英文摘要、重點與讀者理由（約 US$0.03，需要 30 到 60
              秒），之後會保存，再看不會再花錢。
            </p>
            <button
              type="button"
              onClick={generate}
              disabled={write.status === "working"}
              className={`${BTN_STRONG} mt-3 px-3 py-1.5 text-sm`}
            >
              {write.status === "working" ? "產生中…" : "產生英文版"}
            </button>
            {write.status === "error" && (
              <p role="alert" className={`${ALERT_DANGER} mt-3`}>
                {write.message}
              </p>
            )}
          </div>
        )}
      </Section>
    );
  }

  const scores = new Map(r.readers.map((x) => [x.reader, x.score]));
  return (
    <div data-testid="english">
      {en.check === "needs_review" && (
        <p role="status" className={`${ALERT_DANGER} mt-4`}>
          <span className="font-semibold">需人工確認：</span>
          {en.check_note ?? "英文版的數字沒有全部在原文找到。"}
        </p>
      )}
      <Section title="Summary">
        <p lang="en" className={`${CARD} whitespace-pre-wrap leading-[1.7]`}>
          {en.summary}
        </p>
      </Section>
      {en.key_points.length > 0 && (
        <Section title="Key points">
          <ol lang="en" className="list-decimal space-y-1.5 pl-6 leading-[1.7]">
            {en.key_points.map((p, i) => (
              <li key={i}>{p}</li>
            ))}
          </ol>
        </Section>
      )}
      {en.readers.length > 0 && (
        <Section title="Readers">
          <table className="w-full rounded-xl border border-line bg-surface text-left text-sm">
            <thead className="text-xs text-fg-sub">
              <tr>
                <th className="px-3 py-2 font-medium">Reader</th>
                <th className="px-3 py-2 font-medium">Score</th>
                <th className="px-3 py-2 font-medium">Reason</th>
              </tr>
            </thead>
            <tbody lang="en">
              {en.readers.map((x, i) => {
                const primary = x.reader !== null && x.reader === r.primary_reader;
                const score = x.reader === null ? undefined : scores.get(x.reader);
                return (
                  <tr key={i} className={`border-t border-line ${primary ? "font-semibold" : ""}`}>
                    <td className="px-3 py-2">
                      {(x.reader !== null && READER_EN[x.reader]) || x.reader || "—"}
                      {primary && <span className="ml-1 text-xs text-fg-sub">(primary)</span>}
                    </td>
                    <td className="px-3 py-2 tabular-nums">{score ?? "—"}</td>
                    <td className="px-3 py-2">{x.reason ?? "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Section>
      )}
      <p className="mt-2 text-xs text-fg-sub">
        英文版產生時間：{formatDateTime(en.generated_at)}。下方的數字對照表依中文摘要。
      </p>
    </div>
  );
}
