export const TIME_ZONE = "Asia/Jerusalem";

const DAY_MS = 86_400_000;

/** `en-CA` writes a date as YYYY-MM-DD, which parses as a UTC midnight. */
const DAY_KEY = new Intl.DateTimeFormat("en-CA", {
  timeZone: TIME_ZONE,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});
const RELATIVE = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const DATE_TIME = new Intl.DateTimeFormat("en-US", {
  timeZone: TIME_ZONE,
  year: "numeric",
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

/**
 * How long ago `iso` was, in English: on the same Jerusalem calendar day "now" (under a minute),
 * "5 minutes ago" or "3 hours ago"; otherwise by calendar days: "yesterday", "3 days ago".
 */
export function formatRelative(iso: string, now: Date): string {
  const then = new Date(iso);
  const days = Math.round(
    (Date.parse(DAY_KEY.format(now)) - Date.parse(DAY_KEY.format(then))) / DAY_MS,
  );
  if (days !== 0) {
    return RELATIVE.format(-days, "day");
  }
  const minutes = Math.floor((now.getTime() - then.getTime()) / 60_000);
  if (minutes < 1) {
    return RELATIVE.format(0, "second");
  }
  return minutes < 60
    ? RELATIVE.format(-minutes, "minute")
    : RELATIVE.format(-Math.floor(minutes / 60), "hour");
}

/** Date and time in Jerusalem, such as "13 Dec 2026, 14:05". */
export function formatDateTime(iso: string): string {
  const parts: Record<string, string> = {};
  for (const part of DATE_TIME.formatToParts(new Date(iso))) {
    parts[part.type] = part.value;
  }
  return `${parts.day} ${parts.month} ${parts.year}, ${parts.hour}:${parts.minute}`;
}

const DAY_LABEL = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  day: "numeric",
  month: "short",
});

/** A `YYYY-MM-DD` calendar date such as "13 Dec" (no time zone shift: it is already a date). */
export function formatDay(day: string): string {
  return DAY_LABEL.format(new Date(`${day}T00:00:00Z`));
}

/** The Jerusalem calendar day of `now`, such as "2026-12-14". */
export function jerusalemDay(now: Date): string {
  return DAY_KEY.format(now);
}
