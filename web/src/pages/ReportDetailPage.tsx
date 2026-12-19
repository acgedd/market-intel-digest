import { useEffect, useState, type ReactNode } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { Badges, RelevanceTag } from "../components/Badges";
import { CurationPanel } from "../components/CurationPanel";
import { Highlight } from "../components/Highlight";
import { ReportPdfUpload } from "../components/ReportPdfUpload";
import { EmptyState, ErrorState, LoadingBlock } from "../components/StateViews";
import { ApiError, apiFetch, isAbort, reportPdfUrl } from "../lib/api";
import { reportBadges, uploadBadges } from "../lib/badges";
import { ACCESS_LABEL_KEYS, CONTENT_TYPE_LABELS, SUMMARY_SOURCE_LABEL_KEYS } from "../lib/curateFilters";
import {
  codedText,
  englishReaderName,
  fieldLabelText,
  keyNumberTypeText,
  omittedFallbackCode,
  omittedReasonText,
  qualityNoteText,
  warningTexts,
} from "../lib/backendLabels";
import { formatDate, formatDateTime, formatInt } from "../lib/format";
import { translate, useLang, useT, type TFunction } from "../lib/i18n";
import { localizeReason } from "../lib/reasonText";
import { safeExternalUrl } from "../lib/safeUrl";
import { QUIET_REFRESH_TIMEOUT_MS, withTimeout } from "../lib/timeout";
import { useToasts } from "../lib/toasts";
import { ALERT_DANGER, ALERT_WARN, BTN, BTN_STRONG, CARD, CHIP, FADE_IN, LINK, SEG_ON } from "../lib/ui";
import { useValueLabels } from "../lib/valueLabels";
import type { Curation, EnglishVersion, EnglishWriteResult, NumberEvidence, ReportDetail } from "../lib/types";

type DetailState =
  | { status: "loading" }
  | { status: "ok"; data: ReportDetail }
  | { status: "missing" }
  | { status: "error"; message: string };

/** While the PDF the client uploaded is being read, the report is read again this often (full report C). */
const UPLOAD_POLL_MS = 5_000;

/** Where "back" goes: the Review & Classify list the user came from (with its filters), else /curate. */
export function backTarget(state: unknown): string {
  const from = (state as { from?: unknown } | null)?.from;
  if (typeof from !== "string" || from.startsWith("//")) return "/curate";
  if (from === "/curate" || from.startsWith("/curate?")) return from;
  return "/curate";
}

export default function ReportDetailPage() {
  const t = useT();
  const { id = "" } = useParams();
  const location = useLocation();
  const back = backTarget(location.state);
  const validId = /^\d{1,9}$/.test(id);
  const [state, setState] = useState<DetailState>(validId ? { status: "loading" } : { status: "missing" });
  const [reload, setReload] = useState(0);
  const toasts = useToasts();
  // full report C: following the PDF the client uploaded (see the second effect)
  const [pollRound, setPollRound] = useState(0);
  const [pollError, setPollError] = useState<string | null>(null);
  const [uploadDone, setUploadDone] = useState(0);

  useEffect(() => {
    setPollError(null);
    setUploadDone(0);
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
        else setState({ status: "error", message: err instanceof ApiError ? err.message : translate("curate.unexpected") });
      });
    return () => ac.abort();
  }, [id, validId, reload]);

  // While the uploaded PDF is being read: read the report again every 5 seconds, quietly (the page stays as it is),
  // until the status changes. A reading that fails is shown and tried again. Leaving the page stops it.
  const processing = state.status === "ok" && state.data.report_upload_status === "processing";
  useEffect(() => {
    if (!processing) return;
    let current = true;
    const leaving = new AbortController();
    const timer = setTimeout(() => {
      withTimeout(
        (timeoutSignal) => {
          // one signal for apiFetch that fires on the timeout and on cleanup
          const both = new AbortController();
          const stop = () => both.abort(new DOMException("report reading stopped", "AbortError"));
          leaving.signal.addEventListener("abort", stop);
          timeoutSignal.addEventListener("abort", stop);
          return apiFetch<ReportDetail>(`/api/reports/${id}`, { signal: both.signal });
        },
        QUIET_REFRESH_TIMEOUT_MS,
        "report-pdf",
      )
        .then((data) => {
          if (!current) return;
          setPollError(null);
          setState((s) => (s.status === "ok" && s.data.id === data.id ? { status: "ok", data } : s));
          if (data.report_upload_status === "processing") setPollRound((n) => n + 1);
          else if (data.report_upload_status === "done") {
            // the reading finished while the page was open: the check in the upload block and the toast
            setUploadDone((n) => n + 1);
            toasts.success("report_pdf_uploaded");
          }
        })
        .catch((err) => {
          if (!current) return; // the page was left
          if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
          console.error("[report-pdf]", id, "could not read the processing status", err);
          setPollError(err instanceof ApiError ? err.message : translate("curate.unexpected"));
          setPollRound((n) => n + 1);
        });
    }, UPLOAD_POLL_MS);
    return () => {
      current = false;
      clearTimeout(timer);
      leaving.abort();
    };
  }, [processing, pollRound, id, toasts]);

  // An upload that got no answer in time may still have reached the server: read the report once, quietly, so a
  // "processing" it got is shown (and followed) next to the failure the upload block shows.
  const checkAfterTimeout = (reportId: number) => {
    withTimeout((signal) => apiFetch<ReportDetail>(`/api/reports/${reportId}`, { signal }), QUIET_REFRESH_TIMEOUT_MS, "report-pdf")
      .then((data) => setState((s) => (s.status === "ok" && s.data.id === data.id ? { status: "ok", data } : s)))
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
        console.error("[report-pdf]", reportId, "could not read the report after the upload timed out", err);
        setPollError(err instanceof ApiError ? err.message : translate("curate.unexpected"));
      });
  };

  return (
    <section className="max-w-5xl">
      <Link to={back} className={`${LINK} text-sm`}>
        {t("detail.back")}
      </Link>
      <div className="mt-3">
        {state.status === "loading" && <LoadingBlock rows={4} label={t("detail.loading")} />}
        {state.status === "missing" && (
          <EmptyState title={t("detail.missing", { id })}>
            <Link to="/curate" className={LINK}>
              {t("detail.back_plain")}
            </Link>
          </EmptyState>
        )}
        {state.status === "error" && <ErrorState message={state.message} onRetry={() => setReload((n) => n + 1)} />}
        {state.status === "ok" && (
          <Detail
            key={state.data.id}
            r={state.data}
            uploadDone={uploadDone}
            pollError={pollError}
            onUploadAccepted={(reportId) => {
              setPollError(null);
              // the server took the PDF and reads it now; the summary on screen stays until the reading is done
              setState((s) =>
                s.status === "ok" && s.data.id === reportId
                  ? { status: "ok", data: { ...s.data, report_upload_status: "processing", report_upload_error: null } }
                  : s,
              );
            }}
            onUploadTimedOut={checkAfterTimeout}
            onClassified={(reportId, curation) =>
              // the type and the access in use decide the upload block and the personal-data notice: the saved values
              setState((s) =>
                s.status === "ok" && s.data.id === reportId
                  ? {
                      status: "ok",
                      data: {
                        ...s.data,
                        // an older backend may not send these two: then the page keeps what it has
                        content_type: curation.content_type
                          ? (curation.content_type.value as ReportDetail["content_type"])
                          : s.data.content_type,
                        report_access: curation.report_access
                          ? (curation.report_access.value as ReportDetail["report_access"])
                          : s.data.report_access,
                      },
                    }
                  : s,
              )
            }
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
  const t = useT();
  const duplicateReason = codedText(r.duplicate_reason_code, r.duplicate_reason_params, r.duplicate_reason);
  const statusReason = codedText(r.status_reason_code, r.status_reason_params, r.status_reason);
  const items: ReactNode[] = [];
  if (r.snippet_only) {
    items.push(
      <Warn key="snippet" tone="orange" title={t("badge.snippet_only")}>
        {t("detail.snippet_body")}
      </Warn>,
    );
  }
  if (r.needs_review) {
    items.push(
      <Warn key="review" tone="red" title={t("badge.needs_review")}>
        {qualityNoteText(r.summary_check_note, r.summary_check_note_code, r.summary_check_note_params) ?? t("detail.check_default")}
      </Warn>,
    );
  }
  if (r.duplicate_of !== null) {
    items.push(
      <Warn key="dup" tone="gray" title={t("badge.duplicate")}>
        {duplicateReason && <p>{duplicateReason}</p>}
        <Link to={`/reports/${r.duplicate_of}`} className={LINK}>
          {t("detail.original_report", { id: r.duplicate_of })}
        </Link>
      </Warn>,
    );
  }
  if (r.content_insufficient) items.push(<Warn key="short" tone="gray" title={t("badge.insufficient")} />);
  if (r.status === "excluded") {
    items.push(
      <Warn key="excluded" tone="gray" title={t("badge.excluded")}>
        {statusReason}
      </Warn>,
    );
  }
  for (const [i, w] of warningTexts(r.warnings, r.warning_codes).entries()) items.push(<Warn key={`w${i}`} tone="red" title={w} />);
  if (!items.length) return null;
  return (
    <ul data-testid="warnings" aria-label={t("detail.warnings")} className="mb-4 space-y-2">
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

function textOf(item: unknown, t: TFunction): string {
  if (typeof item === "string") return item;
  if (item && typeof item === "object") {
    const o = item as Record<string, unknown>;
    if (o.value !== undefined) {
      const parts = [o.type, o.value].filter((x) => x !== undefined && x !== null);
      // "type: value" (the separator is the language's own); a lone type or value is shown as it is
      // the type is a fixed vocabulary (市場規模, 金額, ...): named in the interface language; the value is data
      return parts.length === 2
        ? t("detail.type_value", { type: keyNumberTypeText(String(parts[0])), value: String(parts[1]) })
        : parts.join("");
    }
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

/** The PDF kept in the system (full report B): shown in a new tab or saved as a file, both through the API (login needed). */
function SavedPdf({ id, pages }: { id: number; pages: number | null }) {
  const t = useT();
  // BTN's own hover is for enabled buttons; a link gets the same one here
  const button = `${BTN} px-3 py-1 text-sm hover:bg-fg/5`;
  return (
    <section
      data-testid="report-pdf"
      className="mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border border-line bg-surface px-4 py-3"
    >
      <div className="flex flex-wrap items-baseline gap-x-3">
        <h2 className="text-sm font-semibold">{t("detail.pdf_title")}</h2>
        {pages !== null && <span className="text-sm text-fg-sub tabular-nums">{t("detail.pdf_pages", { n: formatInt(pages) })}</span>}
      </div>
      <div className="flex flex-wrap gap-2">
        <a data-testid="pdf-open" href={reportPdfUrl(id)} target="_blank" rel="noopener noreferrer" className={button}>
          {t("detail.pdf_open")}
        </a>
        <a data-testid="pdf-download" href={reportPdfUrl(id, true)} download className={button}>
          {t("detail.pdf_download")}
        </a>
      </div>
    </section>
  );
}

type OnEnglish = (reportId: number, english: EnglishVersion) => void;

/** Full report C: the report asks for personal data. The system only says so; the client fills in the form on the application page. */
function PersonalData({ formPageUrl, fields }: { formPageUrl: string | null; fields: string[] }) {
  const t = useT();
  const formPage = safeExternalUrl(formPageUrl);
  return (
    <section data-testid="personal-data" className="mt-3 rounded-xl border border-line bg-surface px-4 py-3 text-sm">
      <p>{t("detail.personal_data_notice")}</p>
      <p className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1">
        {formPage && (
          <a data-testid="form-page-link" href={formPage} target="_blank" rel="noopener noreferrer" className={LINK}>
            {t("detail.form_page")}
          </a>
        )}
        <span data-testid="form-fields" className="min-w-0 break-words text-fg-sub">
          {fields.length > 0 ? t("detail.form_fields", { fields: fields.join(t("detail.form_fields_sep")) }) : t("detail.form_fields_none")}
        </span>
      </p>
    </section>
  );
}

function Detail({
  r,
  onEnglish,
  uploadDone,
  pollError,
  onUploadAccepted,
  onUploadTimedOut,
  onClassified,
}: {
  r: ReportDetail;
  onEnglish: OnEnglish;
  uploadDone: number;
  pollError: string | null;
  onUploadAccepted: (reportId: number) => void;
  onUploadTimedOut: (reportId: number) => void;
  onClassified: (reportId: number, curation: Curation) => void;
}) {
  const t = useT();
  const [lang] = useLang();
  const labels = useValueLabels();
  const showFinal = r.final_url && r.final_url !== r.url;
  const isUpload = r.source_type === "upload";
  // an uploaded report has no public address: only an https SharePoint link may be shown, never upload://
  const safeSharepoint = safeExternalUrl(r.sharepoint_url);
  const sharepointUrl = safeSharepoint?.startsWith("https:") ? safeSharepoint : null;
  // full report B: what the summary was written from (nothing for News, Short Article or no summary yet)
  const sourceKey = r.summary_source ? SUMMARY_SOURCE_LABEL_KEYS[r.summary_source] : undefined;
  const sourceCut = r.summary_source === "report_pdf" && r.report_text_cut === true && typeof r.report_text_used_chars === "number";
  const isFullReport = r.content_type === "full_report";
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
      <h1 className="font-title text-xl font-medium">{r.title || t("curate.no_title", { id: r.id })}</h1>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <RelevanceTag level={r.relevance_level} />
        <Badges badges={[...reportBadges(r), ...uploadBadges(r, { internalLabel: true })]} />
        {r.registration_obtained === true && (
          <span data-testid="registration-chip" className={`rounded px-1.5 py-0.5 text-xs ${CHIP}`}>
            {t("detail.registration")}
          </span>
        )}
      </div>
      <dl className="mt-4 rounded-xl border border-line bg-surface px-4 py-2">
        {isUpload ? (
          <>
            <Row label={t("detail.row_source_type")}>{t("detail.row_purchased")}</Row>
            <Row label={t("detail.row_license")}>{r.license_scope || null}</Row>
            <Row label={t("detail.row_source_link")}>
              {sharepointUrl ? (
                <ExternalLink url={sharepointUrl}>{sharepointUrl}</ExternalLink>
              ) : (
                t("detail.row_no_public_link")
              )}
            </Row>
          </>
        ) : (
          <Row label={t("detail.row_source_link")}>
            <ExternalLink url={r.url}>{r.url}</ExternalLink>
          </Row>
        )}
        {showFinal && !isUpload && (
          <Row label={t("detail.row_final_url")}>
            <ExternalLink url={r.final_url}>{r.final_url}</ExternalLink>
          </Row>
        )}
        <Row label={t("detail.row_source")}>{r.source_domain}</Row>
        <Row label={t("detail.row_publisher")}>{r.publisher}</Row>
        <Row label={t("detail.row_published")}>{formatDate(r.published_at)}</Row>
        <Row label={t("detail.row_found_at")}>{formatDateTime(r.found_at)}</Row>
        <Row label={t("detail.row_summarized_at")}>{formatDateTime(r.summarized_at)}</Row>
        <Row label={t("detail.row_relevance_reason")}>{r.relevance_reason}</Row>
        <Row label={t("detail.row_category")}>{[r.category, r.subcategory].filter(Boolean).join(" / ") || "—"}</Row>
        {r.category_note && <Row label={t("detail.row_category_note")}>{r.category_note}</Row>}
        <Row label={t("detail.row_primary_reader")}>{r.primary_reader ? labels.reader(r.primary_reader) : r.primary_reader}</Row>
        <Row label={t("detail.row_topic")}>{r.topic_ids.join(", ") || "—"}</Row>
        <Row label={t("detail.row_report_type")}>{r.report_type}</Row>
        <Row label={t("detail.row_content_type")}>
          <span data-testid="detail-content-type">
            {r.content_type ? CONTENT_TYPE_LABELS[r.content_type] : t("curate.type_not_judged")}
          </span>
        </Row>
        {r.content_type === "full_report" && r.report_access && (
          <Row label={t("detail.row_access")}>
            <span data-testid="detail-report-access">{t(ACCESS_LABEL_KEYS[r.report_access])}</span>
          </Row>
        )}
        {r.content_type === "full_report" && r.access_evidence && (
          <Row label={t("detail.row_access_evidence")}>
            <span data-testid="access-evidence" className="break-all">
              {localizeReason(r.access_evidence, lang)}
            </span>
          </Row>
        )}
        {sourceKey && (
          <Row label={t("detail.row_summary_source")}>
            <span data-testid="detail-summary-source" className="tabular-nums">
              {sourceCut ? t("summary_source.report_pdf_cut", { n: formatInt(r.report_text_used_chars) }) : t(sourceKey)}
            </span>
          </Row>
        )}
      </dl>

      {isFullReport && r.report_access === "form_required" && (
        <PersonalData formPageUrl={r.form_page_url ?? null} fields={Array.isArray(r.form_fields) ? r.form_fields.filter((f) => typeof f === "string") : []} />
      )}
      {r.report_error && (
        <p data-testid="report-error" className={`${ALERT_WARN} mt-3 break-words`}>
          {/* with a saved PDF nothing failed to arrive: the reason only says why it was not read */}
          {r.has_pdf
            ? localizeReason(r.report_error, lang)
            : t("detail.report_error", { reason: localizeReason(r.report_error, lang) })}
        </p>
      )}
      {r.has_pdf && <SavedPdf id={r.id} pages={r.pdf_pages ?? null} />}
      {/* not for an internal purchase, nor for a report of an excluded site (the server refuses both) */}
      {isFullReport && !isUpload && r.status !== "excluded" && (
        <ReportPdfUpload
          reportId={r.id}
          status={r.report_upload_status ?? null}
          failure={localizeReason(r.report_upload_error, lang) ?? null}
          doneSignal={uploadDone}
          onAccepted={onUploadAccepted}
          onTimedOut={onUploadTimedOut}
        />
      )}
      {pollError && (
        <p role="status" data-testid="report-pdf-poll-error" className={`${ALERT_WARN} mt-3 break-words`}>
          {t("detail.upload_pdf_poll_failed", { reason: pollError })}
        </p>
      )}

      <CurationPanel reportId={r.id} reportStatus={r.status} hasPdf={r.has_pdf === true} onSaved={(curation) => onClassified(r.id, curation)} />

      <SummaryLanguageSwitch english={english} onChange={setLanguage} />
      {english ? (
        <EnglishView r={r} onEnglish={onEnglish} write={write} setWrite={setWrite} />
      ) : (
        <>
          <Section title={t("detail.summary")}>
            {r.summary ? (
              <p className={`${CARD} whitespace-pre-wrap leading-[1.7]`}>
                {r.summary}
              </p>
            ) : (
              <p className="text-fg-sub">{r.summary_pending ? t("detail.summary_pending") : t("detail.no_summary")}</p>
            )}
          </Section>

          {r.key_points.length > 0 && (
            <Section title={t("detail.key_points")}>
              <ol className="list-decimal space-y-1.5 pl-6 leading-[1.7]">
                {r.key_points.map((p, i) => (
                  <li key={i}>{textOf(p, t)}</li>
                ))}
              </ol>
            </Section>
          )}

          {r.key_numbers.length > 0 && (
            <Section title={t("detail.key_numbers")}>
              <ul className="list-disc space-y-1.5 pl-6 leading-[1.7]">
                {r.key_numbers.map((n, i) => (
                  <li key={i}>{textOf(n, t)}</li>
                ))}
              </ul>
            </Section>
          )}

          {r.readers.length > 0 && (
            <Section title={t("detail.readers")}>
              {r.reader_reason_flag && (
                <p className={`${ALERT_WARN} mb-2`}>
                  {t("detail.reader_flag", {
                    flag: codedText(r.reader_reason_flag_code, r.reader_reason_flag_params, r.reader_reason_flag) ?? r.reader_reason_flag,
                  })}
                </p>
              )}
              <table className="w-full rounded-xl border border-line bg-surface text-left text-sm">
                <thead className="text-xs text-fg-sub">
                  <tr>
                    <th className="px-3 py-2 font-medium">{t("detail.col_reader")}</th>
                    <th className="px-3 py-2 font-medium">{t("detail.col_score")}</th>
                    <th className="px-3 py-2 font-medium">{t("detail.col_reason")}</th>
                  </tr>
                </thead>
                <tbody>
                  {r.readers.map((x, i) => {
                    const primary = x.reader !== undefined && x.reader === r.primary_reader;
                    return (
                      <tr key={i} className={`border-t border-line ${primary ? "font-semibold" : ""}`}>
                        <td className="px-3 py-2">
                          {x.reader ? labels.reader(x.reader) : (x.reader ?? "—")}
                          {primary && <span className="ml-1 text-xs text-fg-sub">{t("detail.primary_reader_tag")}</span>}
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

      <Section title={t("detail.evidence_title", { n: r.number_evidence.length })} testId="number-evidence">
        {r.number_evidence.length === 0 ? (
          <p className="text-fg-sub">{t("detail.evidence_empty")}</p>
        ) : (
          <EvidenceTable rows={r.number_evidence} omittedFallback={omittedFallbackCode(isUpload, sharepointUrl !== null)} />
        )}
      </Section>
    </article>
  );
}

/**
 * `omittedFallback` (a catalog code) is the sentence for an omitted number when the API sent neither a code nor a reason
 * (the API normally does, per report; see omitted_reason in routes_reports.py). An uploaded report has no public original:
 * point to SharePoint when it has a link, else say none (lib/backendLabels.ts).
 */
function EvidenceTable({ rows, omittedFallback }: { rows: NumberEvidence[]; omittedFallback: string }) {
  const t = useT();
  return (
    <div className="overflow-x-auto rounded-xl border border-line bg-surface">
      <table className="w-full min-w-[760px] text-left text-sm">
        <thead className="text-xs text-fg-sub">
          <tr>
            <th className="px-3 py-2 font-medium">{t("detail.col_number")}</th>
            <th className="px-3 py-2 font-medium">{t("detail.col_places")}</th>
            <th className="px-3 py-2 font-medium">{t("detail.col_cited")}</th>
            <th className="px-3 py-2 font-medium">{t("detail.col_sentence")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((e, i) => (
            <tr key={i} data-testid="evidence-row" className="border-t border-line align-top">
              <td className="whitespace-nowrap px-3 py-2 font-semibold tabular-nums">{e.number}</td>
              <td className="px-3 py-2 text-xs text-fg-sub">{e.places.map((p) => fieldLabelText(p)).join(t("detail.list_sep")) || "—"}</td>
              <td className="px-3 py-2">{e.cited_by_ai ? t("detail.yes") : t("detail.no")}</td>
              <td className="px-3 py-2">
                {e.found && e.source_sentence ? (
                  <Highlight text={e.source_sentence} needle={e.number} />
                ) : e.found && e.omitted ? (
                  <span className="text-fg-sub">{omittedReasonText(e.omitted_code, e.omitted_reason, omittedFallback)}</span>
                ) : (
                  <span className="font-semibold text-danger">{t("detail.not_found_number")}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Which language the report's own summary is shown in. Named apart from components/LanguageSwitch (the interface language). */
function SummaryLanguageSwitch({ english, onChange }: { english: boolean; onChange: (english: boolean) => void }) {
  const t = useT();
  const base =
    "px-3 py-1 text-sm transition-[background-color] duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-focus";
  const on = SEG_ON;
  const off = "text-fg hover:bg-fg/5";
  return (
    <div className="mt-6 inline-flex divide-x divide-line-strong overflow-hidden rounded-md border border-line-strong" role="group" aria-label={t("detail.summary_language")}>
      <button type="button" aria-pressed={!english} className={`${base} ${english ? off : on}`} onClick={() => onChange(false)}>
        {t("detail.summary_lang_zh")}
      </button>
      <button type="button" aria-pressed={english} className={`${base} ${english ? on : off}`} onClick={() => onChange(true)}>
        {t("detail.summary_lang_en")}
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
  const t = useT();
  const toasts = useToasts();
  const en = r.english;

  const generate = () => {
    setWrite({ status: "working" });
    apiFetch<EnglishWriteResult>(`/api/reports/${r.id}/english`, { method: "PUT", json: {} })
      .then((res) => {
        if (!res.english) throw new ApiError(0, translate("detail.english_not_returned"));
        for (const w of res.warnings) console.warn("[english]", r.id, w);
        setWrite({ status: "idle" });
        onEnglish(r.id, res.english);
        toasts.success("english_ready");
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return; // the auth provider goes to /login
        const message = err instanceof ApiError ? err.message : translate("curate.unexpected");
        console.error("[english]", r.id, message);
        setWrite({ status: "error", message: translate("detail.english_generate_failed", { message }) });
      });
  };

  if (!en) {
    return (
      <Section title="English summary" testId="english">
        {!r.english_available ? (
          <p className="text-fg-sub">{t("detail.english_needs_chinese")}</p>
        ) : (
          <div className="rounded-xl border border-line bg-surface p-4">
            <p className="text-sm text-fg-sub">
              {t("detail.english_none")}
            </p>
            <button
              type="button"
              onClick={generate}
              disabled={write.status === "working"}
              className={`${BTN_STRONG} mt-3 px-3 py-1.5 text-sm`}
            >
              {write.status === "working" ? t("detail.english_generating") : t("detail.english_generate")}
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
    <div data-testid="english" className={FADE_IN}>
      {en.check === "needs_review" && (
        <p role="status" className={`${ALERT_DANGER} mt-4`}>
          <span className="font-semibold">{t("detail.english_needs_review")}</span>
          {codedText(en.check_note_code, en.check_note_params, en.check_note) ?? t("detail.english_check_default")}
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
                      {(x.reader !== null && englishReaderName(x.reader)) || x.reader || "—"}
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
        {t("detail.english_generated_at", { time: formatDateTime(en.generated_at) })}
      </p>
    </div>
  );
}
