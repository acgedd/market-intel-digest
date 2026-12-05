const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/**
 * The Monday of the week that `now` falls in, by Taiwan time (Asia/Taipei, UTC+8, no daylight saving), as
 * YYYY-MM-DD. The machine's own time zone is never used, so a browser in another country gets the same answer.
 */
export function taipeiMonday(now: Date): string {
  const parts: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Taipei",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    weekday: "short",
  }).formatToParts(now)) {
    parts[p.type] = p.value;
  }
  const sinceMonday = Math.max(0, WEEKDAYS.indexOf(parts.weekday));
  const day = new Date(Date.UTC(Number(parts.year), Number(parts.month) - 1, Number(parts.day)));
  day.setUTCDate(day.getUTCDate() - sinceMonday);
  return day.toISOString().slice(0, 10);
}
