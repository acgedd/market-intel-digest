import { useEffect, useState, type FormEvent } from "react";
import { DECISIONS, DECISION_LABELS, LIBRARIES, type CurateExtras } from "../lib/curateFilters";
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
import type { Decision, FilterOptions, Library } from "../lib/types";
import { ALERT_WARN, BTN, FOCUS_RING, INPUT, LINK } from "../lib/ui";

const SELECT = `${INPUT} px-2 py-1.5 text-sm`;

interface Props {
  filters: ReportFilters & Partial<CurateExtras>;
  options: FilterOptions | null;
  warning: string | null;
  onChange: (change: Partial<ReportFilters & CurateExtras>) => void;
  onClear: () => void;
  /**
   * The 挑選與歸類 page: also show 決定 and 文件庫 (the page keeps them in `filters.decision` and
   * `filters.library`). Left out, the bar has only the base filters of reportFilters.ts.
   */
  curate?: boolean;
  /** Label of the category filter (the curation page calls it 子資料夾). */
  categoryLabel?: string;
}

/** The filter bar of 「挑選與歸類」 (`curate`); without `curate` it shows only the base filters. */
export function ReportFilterBar({
  filters,
  options,
  warning,
  onChange,
  onClear,
  curate = false,
  categoryLabel = "類別",
}: Props) {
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
    <div className="mt-4 rounded-xl border border-line bg-surface p-4" aria-label="篩選" role="group">
      {warning && (
        <p role="status" className={`${ALERT_WARN} mb-3`}>
          {warning}
        </p>
      )}
      <div className="flex flex-wrap items-end gap-4">
        <fieldset className="flex items-center gap-3">
          <legend className="mb-1 text-xs font-medium text-fg-sub">相關度</legend>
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
                  aria-label={`相關度：${level}`}
                  checked={checked}
                  onChange={() => onChange({ relevance: toggleRelevance(filters.relevance, level) })}
                />
                {level}
              </label>
            );
          })}
          {filters.relevance === "any" && <span className="text-xs text-fg-sub">不限（含未篩選）</span>}
        </fieldset>

        <label className="flex flex-col text-xs font-medium text-fg-sub">
          主題
          <select
            className={SELECT}
            value={filters.topic ?? ""}
            onChange={(e) => onChange({ topic: e.target.value || null })}
          >
            <option value="">全部主題</option>
            {filters.topic && !topics.some((t) => t.id === filters.topic) && (
              <option value={filters.topic}>{filters.topic}</option>
            )}
            {topics.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name_zh ? `${t.id} ${t.name_zh}` : t.id}
              </option>
            ))}
          </select>
        </label>

        <form onSubmit={applySource} className="flex flex-col text-xs font-medium text-fg-sub">
          <label htmlFor="source-filter">來源網域</label>
          <div className="flex gap-1">
            <input
              id="source-filter"
              list="source-options"
              value={sourceText}
              placeholder="例如 example.com"
              onChange={(e) => setSourceText(e.target.value)}
              onBlur={() => applySource()}
              aria-invalid={sourceError}
              className={`${SELECT} w-48`}
            />
            <button type="submit" className={`${BTN} px-2 text-sm`}>
              套用
            </button>
          </div>
          <datalist id="source-options">
            {(options?.sources ?? []).map((s) => (
              <option key={s.domain} value={s.domain}>{`${s.count} 篇`}</option>
            ))}
          </datalist>
          {sourceError && <span className="mt-1 text-danger">來源網域格式不對</span>}
        </form>

        <label className="flex flex-col text-xs font-medium text-fg-sub">
          主要讀者
          <select
            className={SELECT}
            value={filters.reader ?? ""}
            onChange={(e) => onChange({ reader: (e.target.value || null) as ReaderName | null })}
          >
            <option value="">全部</option>
            {READERS.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col text-xs font-medium text-fg-sub">
          {categoryLabel}
          <select
            className={SELECT}
            value={filters.category ?? ""}
            onChange={(e) => onChange({ category: (e.target.value || null) as CategoryName | null })}
          >
            <option value="">全部</option>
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
              決定
              <select
                className={SELECT}
                value={filters.decision ?? ""}
                onChange={(e) => onChange({ decision: (e.target.value || null) as Decision | null })}
              >
                <option value="">全部</option>
                {DECISIONS.map((d) => (
                  <option key={d} value={d}>
                    {DECISION_LABELS[d]}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col text-xs font-medium text-fg-sub">
              文件庫
              <select
                className={SELECT}
                value={filters.library ?? ""}
                onChange={(e) => onChange({ library: (e.target.value || null) as Library | null })}
              >
                <option value="">全部</option>
                {LIBRARIES.map((l) => (
                  <option key={l} value={l}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}

        <label className="flex flex-col text-xs font-medium text-fg-sub">
          日期依據
          <select
            className={SELECT}
            value={filters.dateField}
            onChange={(e) => onChange({ dateField: e.target.value === "found" ? "found" : "published" })}
          >
            <option value="published">發布日期</option>
            <option value="found">找到日期</option>
          </select>
        </label>
        <label className="flex flex-col text-xs font-medium text-fg-sub">
          從
          <input
            type="date"
            className={SELECT}
            value={filters.from ?? ""}
            onChange={(e) => onChange({ from: e.target.value || null })}
          />
        </label>
        <label className="flex flex-col text-xs font-medium text-fg-sub">
          到
          <input
            type="date"
            className={SELECT}
            value={filters.to ?? ""}
            onChange={(e) => onChange({ to: e.target.value || null })}
          />
        </label>

        <label className="flex flex-col text-xs font-medium text-fg-sub">
          摘要
          <select
            className={SELECT}
            value={filters.summarized ?? ""}
            onChange={(e) => onChange({ summarized: (e.target.value || null) as "yes" | "no" | null })}
          >
            <option value="">全部</option>
            <option value="yes">已摘要</option>
            <option value="no">未摘要</option>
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
          也顯示排除、近似重複、內容不足
        </label>
        <button type="button" onClick={onClear} className={`${LINK} text-sm ${FOCUS_RING}`}>
          清除篩選
        </button>
      </div>
    </div>
  );
}
