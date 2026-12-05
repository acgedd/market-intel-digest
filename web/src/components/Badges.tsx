import type { Badge, BadgeTone } from "../lib/badges";
import { CHIP, CHIP_DANGER, CHIP_HIGH, CHIP_MID, CHIP_WARN } from "../lib/ui";

// Red is only for "needs review", orange is a warning; gray, blue and green are all the plain chip
// (sage and sand are reserved for relevance 高 and 中).
const TONE: Record<BadgeTone, string> = {
  red: CHIP_DANGER,
  orange: CHIP_WARN,
  gray: CHIP,
  blue: CHIP,
  green: CHIP,
};

export function Badges({ badges }: { badges: Badge[] }) {
  if (!badges.length) return null;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {badges.map((b) => (
        <span key={b.key} data-badge={b.key} className={`rounded px-1.5 py-0.5 text-xs ${TONE[b.tone]}`}>
          {b.label}
        </span>
      ))}
    </span>
  );
}

const RELEVANCE_TONE: Record<string, string> = {
  高: CHIP_HIGH,
  中: CHIP_MID,
};

export function RelevanceTag({ level }: { level: string | null }) {
  const text = level ?? "未篩選";
  return (
    <span className={`whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium ${RELEVANCE_TONE[text] ?? CHIP}`}>
      {text}
    </span>
  );
}
