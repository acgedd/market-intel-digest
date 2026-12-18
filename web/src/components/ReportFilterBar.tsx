import { useEffect, useState, type FormEvent } from "react";
import {
  ACCESS_LABEL_KEYS,
  ACCESS_VALUES,
  CONTENT_TYPE_FILTERS,
  CONTENT_TYPE_LABELS,
  DECISIONS,
  DECISION_LABEL_KEYS,
  LIBRARIES,
  type CurateExtras,
} from "../lib/curateFilters";
import { useT } from "../lib/i18n";
import {
  CATEGORIES,
  READERS,
  RELEVANCE_LEVELS,
  isValidDomain,
  toggleRelevance,
  type CategoryName,
  type ReaderName,
  type ReportFilters,
} from "../lib/reportFilters";
import type { ContentType, Decision, FilterOptions, Library, ReportAccess } from "../lib/types";
import { ALERT_WARN, BTN, FOCUS_RING, INPUT, LINK } from "../lib/ui";
import { useValueLabels } from "../lib/valueLabels";

const SELECT = `${INPUT} px-2 py-1.5 text-sm`;

interface Props {
  filters: ReportFilters & Partial<CurateExtras>;
  options: FilterOptions | null;
  warning: string | null;
  onChange: (change: Partial<ReportFilters & CurateExtras>) => void;
  onClear: () => void;
  /**
   * The Review & Classify page: also show Decision and Library (the page keeps them in `filters.decision` and
   * `filters.library`). Left out, the bar has only the base filters of reportFilters.ts.
   */
  curate?: boolean;
  /** Label of the category filter (the curation page calls it Subfolder). Default: Category. */
  categoryLabel?: string;
}

/** The filter bar of Review & Classify (`curate`); without `curate` it shows only the base filters. */
export function ReportFilterBar({
  filters,
  options,
  warning,
  onChange,
  onClear,
  curate = false,
  categoryLabel,
}: Props) {
  const t = useT();
  const labels = useValueLabels();
  const [sourceText, setSourceText] = useState(filters.source ?? "");
  const [sourceError, setSourceError] = useState(false);
  useEffect(() => {
    setSourceText(filters.source ?? "");
    setSourceError(false);
  }, [filters.source]);

  const applySource = (event?: FormEvent) => {
    event?.preventDefault();
    const value = sourceText.trim().toLowerCase();
    if (value && !isValidDomain(value)) {
      setSourceError(true);
      return;
    }
    setSourceError(false);
    if ((filters.source ?? "") !== value) onChange({ source: value || null });
  };

  const topics = options?.topics ?? [];
  const categories = (options?.categories.length ? options.categories : [...CATEGORIES]) as string[];

  return (
    <div className="mt-4 rounded-xl border border-line bg-surface p-4" aria-label={t("curate.filter")} role="group">
      {warning && (
        <p role="status" className={`${ALERT_WARN} mb-3`}>
          {warning}
        </p>
      )}
      <div className="flex flex-wrap items-end gap-4">
        <fieldset className="flex items-center gap-3">
          <legend className="mb-1 text-xs font-medium text-fg-sub">{t("curate.filter_relevance")}</legend>
          {RELEVANCE_LEVELS.map((level) => {
            const checked = filters.relevance !== "any" && filters.relevance.includes(level);
            return (
              <label key={level} className="flex items-center gap-1 text-sm">
                {/* key includes the value: the box is re-created when the URL changes, so the screen
                    always matches the URL (Chromium otherwise kept or restored the old tick). */}
                <input
                  key={`${level}-${checked}`}
                  type="checkbox"
                  autoComplete="off"
                  className="accent-fg"
                  aria-label={t("curate.filter_relevance_option", { level: labels.relevance(level) })}
                  checked={checked}
                  onChange={() => onChange({ relevance: toggleRelevance(filters.relevance, level) })}
                />
                {labels.relevance(level)}
              </label>
            );
          })}
          {filters.relevance === "any" && <span className="text-xs text-fg-sub">{t("curate.filter_any_relevance")}</span>}
        </fieldset>

        <label className="flex flex-col text-xs font-medium text-fg-sub">
          {t("curate.filter_topic")}
          <select
            className={SELECT}
            value={filters.topic ?? ""}
            onChange={(e) => onChange({ topic: e.target.value || null })}
          >
            <option value="">{t("curate.filter_all_topics")}</option>
            {filters.topic && !topics.some((x) => x.id === filters.topic) && (
              <option value={filters.topic}>{filters.topic}</option>
            )}
            {topics.map((topic) => (
              <option key={topic.id} value={topic.id}>
                {topic.name_zh ? `${topic.id} ${topic.name_zh}` : topic.id}
              </option>
            ))}
          </select>
        </label>

        <form onSubmit={applySource} className="flex flex-col text-xs font-medium text-fg-sub">
          <label htmlFor="source-filter">{t("curate.filter_source")}</label>
          <div className="flex gap-1">
            <input
              id="source-filter"
              list="source-options"
              value={sourceText}
              placeholder={t("curate.filter_source_placeholder")}
              onChange={(e) => setSourceText(e.target.value)}
              onBlur={() => applySource()}
              aria-invalid={sourceError}
              className={`${SELECT} w-48`}
            />
            <button type="submit" className={`${BTN} px-2 text-sm`}>
              {t("curate.filter_apply")}
            </button>
          </div>
          <datalist id="source-options">
            {(options?.sources ?? []).map((s) => (
              <option key={s.domain} value={s.domain}>{t("curate.filter_source_count", { count: s.count })}</option>
            ))}
          </datalist>
          {sourceError && <span className="mt-1 text-danger">{t("curate.filter_source_invalid")}</span>}
        </form>

        <label className="flex flex-col text-xs font-medium text-fg-sub">
          {t("curate.filter_primary_reader")}
          <select
            className={SELECT}
            value={filters.reader ?? ""}
            onChange={(e) => onChange({ reader: (e.target.value || null) as ReaderName | null })}
          >
            <option value="">{t("curate.filter_all")}</option>
            {READERS.map((r) => (
              <option key={r} value={r}>
                {labels.reader(r)}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col text-xs font-medium text-fg-sub">
          {categoryLabel ?? t("curate.filter_category")}
          <select
            className={SELECT}
            value={filters.category ?? ""}
            onChange={(e) => onChange({ category: (e.target.value || null) as CategoryName | null })}
          >
            <option value="">{t("curate.filter_all")}</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>

        {curate && (
          <>
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              {t("curate.filter_decision")}
              <select
                className={SELECT}
                value={filters.decision ?? ""}
                onChange={(e) => onChange({ decision: (e.target.value || null) as Decision | null })}
              >
                <option value="">{t("curate.filter_all")}</option>
                {DECISIONS.map((d) => (
                  <option key={d} value={d}>
                    {t(DECISION_LABEL_KEYS[d])}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              {t("curate.filter_library")}
              <select
                className={SELECT}
                value={filters.library ?? ""}
                onChange={(e) => onChange({ library: (e.target.value || null) as Library | null })}
              >
                <option value="">{t("curate.filter_all")}</option>
                {LIBRARIES.map((l) => (
                  <option key={l} value={l}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              {t("curate.filter_type")}
              <select
                className={SELECT}
                value={filters.contentType ?? ""}
                onChange={(e) => onChange({ contentType: (e.target.value || null) as ContentType | "none" | null })}
              >
                <option value="">{t("curate.filter_all")}</option>
                {CONTENT_TYPE_FILTERS.map((c) => (
                  <option key={c} value={c}>
                    {c === "none" ? t("curate.type_not_judged") : CONTENT_TYPE_LABELS[c]}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              {t("curate.filter_access")}
              <select
                className={SELECT}
                value={filters.access ?? ""}
                onChange={(e) => onChange({ access: (e.target.value || null) as ReportAccess | null })}
              >
                <option value="">{t("curate.filter_all")}</option>
                {ACCESS_VALUES.map((a) => (
                  <option key={a} value={a}>
                    {t(ACCESS_LABEL_KEYS[a])}
                  </option>
                ))}
              </select>
            </label>
            {/* 待下載 in the count row sets this filter (FG-08); here it is seen and can be taken away */}
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              {t("curate.filter_download")}
              <select
                className={SELECT}
                value={filters.download ?? ""}
                onChange={(e) => onChange({ download: e.target.value === "pending" ? "pending" : null })}
              >
                <option value="">{t("curate.filter_all")}</option>
                <option value="pending">{t("curate.download_pending")}</option>
              </select>
            </label>
          </>
        )}

        <label className="flex flex-col text-xs font-medium text-fg-sub">
          {t("curate.filter_date_basis")}
          <select
            className={SELECT}
            value={filters.dateField}
            onChange={(e) => onChange({ dateField: e.target.value === "found" ? "found" : "published" })}
          >
            <option value="published">{t("curate.filter_published")}</option>
            <option value="found">{t("curate.filter_found")}</option>
          </select>
        </label>
        <label className="flex flex-col text-xs font-medium text-fg-sub">
          {t("curate.filter_from")}
          <input
            type="date"
            className={SELECT}
            value={filters.from ?? ""}
            onChange={(e) => onChange({ from: e.target.value || null })}
          />
        </label>
        <label className="flex flex-col text-xs font-medium text-fg-sub">
          {t("curate.filter_to")}
          <input
            type="date"
            className={SELECT}
            value={filters.to ?? ""}
            onChange={(e) => onChange({ to: e.target.value || null })}
          />
        </label>

        <label className="flex flex-col text-xs font-medium text-fg-sub">
          {t("curate.filter_summary")}
          <select
            className={SELECT}
            value={filters.summarized ?? ""}
            onChange={(e) => onChange({ summarized: (e.target.value || null) as "yes" | "no" | null })}
          >
            <option value="">{t("curate.filter_all")}</option>
            <option value="yes">{t("curate.filter_summarized")}</option>
            <option value="no">{t("curate.filter_not_summarized")}</option>
          </select>
        </label>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-4">
        <label className="flex items-center gap-2 text-sm">
          <input
            key={`hidden-${filters.hidden}`}
            type="checkbox"
            autoComplete="off"
            className="accent-fg"
            checked={filters.hidden}
            onChange={(e) => onChange({ hidden: e.target.checked })}
          />
          {t("curate.filter_hidden")}
        </label>
        <button type="button" onClick={onClear} className={`${LINK} text-sm ${FOCUS_RING}`}>
          {t("curate.clear_filters")}
        </button>
      </div>
    </div>
  );
}
