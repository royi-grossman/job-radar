export const TIME_ZONE = "Asia/Jerusalem";

/**
 * How long ago `iso` was, in English: on the same Jerusalem calendar day "now" (under a minute),
 * "5 minutes ago" or "3 hours ago"; otherwise by calendar days: "yesterday", "3 days ago".
 */
export function formatRelative(_iso: string, _now: Date): string {
  throw new Error("not implemented");
}

/** Date and time in Jerusalem, such as "13 Dec 2026, 14:05". */
export function formatDateTime(_iso: string): string {
  throw new Error("not implemented");
}
