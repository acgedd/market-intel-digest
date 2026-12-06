import type { Badge, BadgeTone } from "../lib/badges";
import { useT } from "../lib/i18n";
import { relevanceTier } from "../lib/reportFilters";
import { CHIP, CHIP_DANGER, CHIP_HIGH, CHIP_MID, CHIP_WARN } from "../lib/ui";
import { useValueLabels } from "../lib/valueLabels";

// Red is only for "needs review", orange is a warning; gray, blue and green are all the plain chip
// (sage and sand are reserved for relevance high and medium).
const TONE: Record<BadgeTone, string> = {
  red: CHIP_DANGER,
  orange: CHIP_WARN,
  gray: CHIP,
  blue: CHIP,
  green: CHIP,
};

export function Badges({ badges }: { badges: Badge[] }) {
  const t = useT();
  if (!badges.length) return null;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {badges.map((b) => (
        <span key={b.key} data-badge={b.key} className={`rounded px-1.5 py-0.5 text-xs ${TONE[b.tone]}`}>
          {t(b.labelKey)}
        </span>
      ))}
    </span>
  );
}

const RELEVANCE_TONE = { high: CHIP_HIGH, mid: CHIP_MID, other: CHIP } as const;

/** The relevance of a report (the data value is high / medium / low / not relevant / null = not screened yet). */
export function RelevanceTag({ level }: { level: string | null }) {
  const labels = useValueLabels();
  return (
    <span className={`whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium ${RELEVANCE_TONE[relevanceTier(level)]}`}>
      {labels.relevance(level)}
    </span>
  );
}
