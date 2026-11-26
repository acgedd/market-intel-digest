import type { Badge, BadgeTone } from "../lib/badges";

const TONE: Record<BadgeTone, string> = {
  red: "border-red-300 bg-red-50 text-red-800",
  orange: "border-orange-300 bg-orange-50 text-orange-800",
  gray: "border-slate-300 bg-slate-100 text-slate-700",
  blue: "border-sky-300 bg-sky-50 text-sky-800",
  green: "border-emerald-300 bg-emerald-50 text-emerald-800",
};

export function Badges({ badges }: { badges: Badge[] }) {
  if (!badges.length) return null;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {badges.map((b) => (
        <span key={b.key} data-badge={b.key} className={`rounded border px-1.5 py-0.5 text-xs ${TONE[b.tone]}`}>
          {b.label}
        </span>
      ))}
    </span>
  );
}

const RELEVANCE_TONE: Record<string, string> = {
  高: "bg-emerald-100 text-emerald-900",
  中: "bg-sky-100 text-sky-900",
  低: "bg-slate-100 text-slate-700",
  無關: "bg-slate-100 text-slate-500",
};

export function RelevanceTag({ level }: { level: string | null }) {
  const text = level ?? "未篩選";
  return (
    <span
      className={`whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium ${RELEVANCE_TONE[text] ?? "bg-slate-50 text-slate-500"}`}
    >
      {text}
    </span>
  );
}
