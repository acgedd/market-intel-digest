/** Display helpers. Backend times are UTC ("...Z"); the dashboard shows Taipei time. */

const TAIPEI = new Intl.DateTimeFormat("en-US", {
  timeZone: "Asia/Taipei",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

function taipeiParts(iso: string): Record<string, string> | null {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return Object.fromEntries(TAIPEI.formatToParts(d).map((p) => [p.type, p.value]));
}

/** "2026-11-26 22:15" in Taipei time; "—" when empty; the raw text when it cannot be read. */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const p = taipeiParts(iso);
  return p ? `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}` : iso;
}

/** "22:15:08" in Taipei time, for the live activity list. */
export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const p = taipeiParts(iso);
  return p ? `${p.hour}:${p.minute}:${p.second}` : iso;
}

/** Date-only fields (YYYY-MM-DD) are shown as they are: no time zone change, so the day never shifts. */
export function formatDate(value: string | null | undefined): string {
  return value || "—";
}

/** "12/08" from a Taiwan date "2026-12-08" (date-only: no time zone change); the raw text when it cannot be read. */
export function monthDay(value: string | null | undefined): string {
  const match = /^\d{4}-(\d{2})-(\d{2})$/.exec(value ?? "");
  return match ? `${match[1]}/${match[2]}` : (value ?? "—");
}

/** US$ with up to 6 decimals, trailing zeros removed (at least 2 decimals). */
export function formatCost(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  let text = value.toFixed(6).replace(/0+$/, "");
  const decimals = text.split(".")[1] ?? "";
  if (decimals.length < 2) text = value.toFixed(2);
  return `US$${text}`;
}

export function formatInt(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : value.toLocaleString("en-US");
}
