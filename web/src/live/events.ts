export const LIVE_TOPICS = [
  "posting.discovered",
  "posting.classified",
  "source.run",
  "company.changed",
] as const;

export type LiveTopic = (typeof LIVE_TOPICS)[number];

/** What one event asks of the caches. */
export type CacheAction =
  | { type: "stale"; target: "jobs" | "dashboard" | "companies" }
  | { type: "feed-add"; postingId: number }
  | { type: "feed-refresh"; postingId: number }
  | { type: "malformed" };

/**
 * Pure mapping of an event to cache actions. An unknown topic gives `[]`; data that is not the
 * expected JSON gives `[{ type: "malformed" }]`. Posting topics carry `posting_id`.
 */
export function handleLiveEvent(_topic: string, _data: string): CacheAction[] {
  throw new Error("not implemented");
}
