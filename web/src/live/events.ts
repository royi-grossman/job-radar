export const LIVE_TOPICS = [
  "posting.discovered",
  "posting.classified",
  "source.run",
  "company.changed",
  "profile.changed",
] as const;

export type LiveTopic = (typeof LIVE_TOPICS)[number];

/** What one event asks of the caches. */
export type CacheAction =
  | { type: "stale"; target: "jobs" | "dashboard" | "companies" | "profile" }
  | { type: "feed-add"; postingId: number }
  | { type: "feed-refresh"; postingId: number }
  | { type: "malformed" };

const KNOWN: ReadonlySet<string> = new Set(LIVE_TOPICS);

/**
 * Pure mapping of an event to cache actions. An unknown topic gives `[]`; data that is not the
 * expected JSON gives `[{ type: "malformed" }]`. Posting topics carry `posting_id`.
 */
export function handleLiveEvent(topic: string, data: string): CacheAction[] {
  if (!KNOWN.has(topic)) {
    return [];
  }
  let payload: unknown;
  try {
    payload = JSON.parse(data);
  } catch {
    return [{ type: "malformed" }];
  }
  if (typeof payload !== "object" || payload === null || Array.isArray(payload)) {
    return [{ type: "malformed" }];
  }
  if (topic === "profile.changed") {
    return [
      { type: "stale", target: "jobs" },
      { type: "stale", target: "dashboard" },
      { type: "stale", target: "companies" },
      { type: "stale", target: "profile" },
    ];
  }
  if (topic === "source.run") {
    return [{ type: "stale", target: "dashboard" }];
  }
  if (topic === "company.changed") {
    return [{ type: "stale", target: "companies" }];
  }
  const postingId = "posting_id" in payload ? payload.posting_id : undefined;
  if (typeof postingId !== "number" || !Number.isInteger(postingId)) {
    return [{ type: "malformed" }];
  }
  return [
    { type: "stale", target: "jobs" },
    { type: "stale", target: "dashboard" },
    { type: topic === "posting.discovered" ? "feed-add" : "feed-refresh", postingId },
  ];
}
