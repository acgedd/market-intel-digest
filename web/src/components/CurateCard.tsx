import * as m from "motion/react-m";
import { Link } from "react-router";
import { curationBadges, uploadBadges } from "../lib/badges";
import { warningTexts } from "../lib/backendLabels";
import { formatDate, monthDay } from "../lib/format";
import { ACCESS_LABEL_KEYS, CONTENT_TYPE_LABELS, SUMMARY_SOURCE_LABEL_KEYS } from "../lib/curateFilters";
import { useT } from "../lib/i18n";
import { DUR, ease, STAGGER_CARDS, STAGGER_STEP, useStart } from "../lib/motion";
import type { PushError } from "../lib/notices";
import { READERS } from "../lib/reportFilters";
import type { Curation, CurationListItem, CurationReader } from "../lib/types";
import { CARD, CHIP, CHIP_WARN, FADED, FOCUS_RING } from "../lib/ui";
import { useValueLabels } from "../lib/valueLabels";
import { Badges, RelevanceTag } from "./Badges";
import { CurationControls } from "./CurationControls";

/** The access values that need a person's attention (warning colour); free and not checked are plain. */
const ACCESS_NEEDS_ATTENTION: ReadonlySet<string> = new Set(["form_required", "paid", "failed"]);

/**
 * One report on the 挑選與歸類 page, as a card in two parts. Upper part: title (left) and date (right), the
 * source and topic line, the summary preview, the warnings and the tags. A thin line. Lower part: the reader
 * scores on the left and the controls (採用 / 不採用 / 未決定, 文件庫, 子資料夾) on the right; when there is not
 * enough room the controls drop to the next line.
 */
export function CurateCard({
  item,
  from,
  note,
  onSaved,
  onLateSaved,
  onError,
  onSaveStart,
  onSaveEnd,
  index = STAGGER_CARDS,
}: {
  item: CurationListItem;
  /** Place on the page: the first 10 fade in one after another when they appear (motion.feature M-16). */
  index?: number;
  from: string;
  /** Set when a save moved this report out of the current filters: the card stays, faded, with this label. */
  note: string | null;
  onSaved: (id: number, curation: Curation) => void;
  onLateSaved: (id: number, curation: Curation) => void;
  onError: PushError;
  onSaveStart: () => void;
  onSaveEnd: () => void;
}) {
  const t = useT();
  const published = formatDate(item.published_at);
  // the saved state, so a change shows at once; the access exists only for a Full Report
  const type = item.curation.content_type?.value ?? null;
  const access = item.curation.report_access?.value ?? null;
  const sourceKey = item.summary_source ? SUMMARY_SOURCE_LABEL_KEYS[item.summary_source] : undefined;
  // Full report C. 不下載 follows the saved state at once; 待下載 comes from the server and is dropped as soon as the
  // saved state says the report cannot be waiting (marked 不下載, another type or access). Taking 不下載 back shows it again.
  const skipped = item.curation.skip_download ?? item.skip_download ?? false;
  const canWait = type === "full_report" && access === "form_required" && !item.has_pdf;
  const waiting = canWait && !skipped && (item.download_pending === true || item.skip_download === true);
  const meta = [item.source_domain, item.topic_ids.join(", ")].filter((v) => v && v !== "—");
  // The fade-in is on a wrapper, so the card's own FADED opacity (a class) is never overridden by an inline style.
  // Only when the card first appears: a quiet refresh keeps the same keys and does not replay it.
  const stagger = index < STAGGER_CARDS;
  const start = useStart(stagger ? { opacity: 0, y: 4 } : false);
  return (
    <m.div
      initial={start}
      animate={{ opacity: 1, y: 0 }}
      transition={{ ...ease(DUR.base), delay: stagger ? index * STAGGER_STEP : 0 }}
    >
      <article
        className={`${CARD} transition-[opacity] duration-200 ${note !== null ? FADED : ""}`}
        data-testid="curate-row"
        data-off-filter={note !== null ? "true" : undefined}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 break-words font-title font-medium text-fg">
            <Link
              to={`/reports/${item.id}`}
              state={{ from }}
              className={`rounded-sm hover:underline hover:underline-offset-3 ${FOCUS_RING}`}
            >
              {item.title || t("curate.no_title", { id: item.id })}
            </Link>
          </div>
          {published !== "—" && <span className="shrink-0 text-sm text-fg-sub tabular-nums">{published}</span>}
        </div>
        <p className="mt-1 min-w-0 break-words text-xs text-fg-sub">{meta.join(" · ") || "—"}</p>
        {item.summary_preview && <p className="mt-2 text-sm leading-relaxed text-fg-sub">{item.summary_preview}</p>}
        {warningTexts(item.warnings, item.warning_codes).map((w, i) => (
          <p key={`${i}-${w}`} className="mt-1.5 text-sm text-warn">
            {w}
          </p>
        ))}
        <div className="mt-3 flex flex-wrap items-center gap-1">
          <RelevanceTag level={item.relevance_level} />
          {/* A plain space between the chips: invisible in the flex row, but the card's text then reads "High Summary
              pending" (not "HighSummary pending") to copy, search and screen readers. */}
          {" "}
          <Badges badges={[...curationBadges(item), ...uploadBadges(item, { internalLabel: false })]} />
          {type && (
            <span data-testid="content-type-chip" className={`rounded px-1.5 py-0.5 text-xs ${CHIP}`}>
              {CONTENT_TYPE_LABELS[type]}
            </span>
          )}
          {type === "full_report" && access && (
            <span
              data-testid="report-access-chip"
              className={`rounded px-1.5 py-0.5 text-xs ${ACCESS_NEEDS_ATTENTION.has(access) ? CHIP_WARN : CHIP}`}
            >
              {t(ACCESS_LABEL_KEYS[access])}
            </span>
          )}
          {waiting && (
            <span data-testid="download-pending-chip" className={`rounded px-1.5 py-0.5 text-xs ${CHIP_WARN}`}>
              {t("curate.download_pending")}
            </span>
          )}
          {canWait && skipped && (
            <span data-testid="skip-download-chip" className={`rounded px-1.5 py-0.5 text-xs ${CHIP}`}>
              {t("curate.download_skipped")}
            </span>
          )}
          {sourceKey && (
            <span
              data-testid="summary-source-chip"
              className={`rounded px-1.5 py-0.5 text-xs ${item.summary_source === "web_intro" ? CHIP_WARN : CHIP}`}
            >
              {t(sourceKey)}
            </span>
          )}
          {item.newsletter_used && (
            <span data-testid="newsletter-used" className={`rounded px-1.5 py-0.5 text-xs ${CHIP}`}>
              {t("curate.newsletter_used", { date: monthDay(item.newsletter_used.date) })}
            </span>
          )}
          {note !== null && (
            <>
              <span data-testid="off-filter-note" className={`rounded px-1.5 py-0.5 text-xs ${CHIP}`}>
                {note}
              </span>
              <span className="sr-only">{t("curate.off_filter_hint")}</span>
            </>
          )}
        </div>

        <div className="mt-3 flex flex-wrap items-start justify-between gap-x-4 gap-y-3 border-t border-line pt-3">
          <div data-testid="reader-scores" className="min-w-0 py-1 text-sm">
            <ReaderScores readers={item.readers} primary={item.primary_reader} />
          </div>
          <CurationControls
            reportId={item.id}
            curation={item.curation}
            reportStatus={item.status}
            hasPdf={item.has_pdf === true}
            compact
            onSaved={(c) => onSaved(item.id, c)}
            onLateSaved={onLateSaved}
            onError={onError}
            onSaveStart={onSaveStart}
            onSaveEnd={onSaveEnd}
          />
        </div>
      </article>
    </m.div>
  );
}

/** `業務 1 · 研發 2 · PM 2 · 主管 3` in a fixed order; the primary reader is bold and bright. */
function ReaderScores({ readers, primary }: { readers: CurationReader[]; primary: string | null }) {
  const labels = useValueLabels();
  if (readers.length === 0) return <span className="text-fg-sub">—</span>;
  const scoreOf = (name: string) => readers.find((r) => r.reader === name)?.score ?? null;
  // A reader name we do not know is still shown (after the four), never dropped.
  const extra = readers
    .map((r) => r.reader)
    .filter((name): name is string => !!name && !(READERS as readonly string[]).includes(name));
  const names = [...READERS, ...new Set(extra)] as string[];
  return (
    <>
      {names.map((name, i) => {
        const score = scoreOf(name);
        return (
          <span key={name}>
            {i > 0 && <span className="text-fg-sub"> · </span>}
            <span className={name === primary ? "font-semibold text-fg" : "text-fg-sub"}>
              {labels.reader(name)} {score ?? "—"}
            </span>
          </span>
        );
      })}
    </>
  );
}
