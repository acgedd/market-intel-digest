const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const TAIPEI_OFFSET_MS = 8 * 60 * 60 * 1000; // UTC+8, no daylight saving

function mondayOf(year: number, month: number, day: number, sinceMonday: number): string {
  const monday = new Date(Date.UTC(year, month - 1, day));
  monday.setUTCDate(monday.getUTCDate() - sinceMonday);
  return monday.toISOString().slice(0, 10);
}

/**
 * The same answer without Intl: Taipei is UTC+8 all year, so shift the instant by 8 hours and read it in UTC.
 * Used when the formatter does not give a weekday (and checked against the Intl answer in the tests).
 */
export function taipeiMondayByOffset(now: Date): string {
  const shifted = new Date(now.getTime() + TAIPEI_OFFSET_MS);
  const sinceMonday = (shifted.getUTCDay() + 6) % 7; // getUTCDay: Sunday = 0
  return mondayOf(shifted.getUTCFullYear(), shifted.getUTCMonth() + 1, shifted.getUTCDate(), sinceMonday);
}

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
  const sinceMonday = WEEKDAYS.indexOf(parts.weekday);
  const year = Number(parts.year);
  const month = Number(parts.month);
  const day = Number(parts.day);
  // never guess: a formatter that gives no weekday (or no date) falls back to the plain offset calculation
  if (sinceMonday < 0 || !Number.isFinite(year) || !Number.isFinite(month) || !Number.isFinite(day)) {
    return taipeiMondayByOffset(now);
  }
  return mondayOf(year, month, day, sinceMonday);
}
