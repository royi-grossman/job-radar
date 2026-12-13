import type { JobRow } from "../api/types";

export const FEED_LIMIT = 50;
export const FEED_CONCURRENCY = 4;

export interface FeedEntry {
  posting: JobRow;
  /** True for a posting that arrived as an event (it slides in), false for a seeded one. */
  fresh: boolean;
}

export interface FeedStoreOptions {
  /** Rejects with `ApiError`; a 404 drops the item. */
  fetchPosting: (postingId: number) => Promise<JobRow>;
}

/** The live feed: at most `FEED_LIMIT` postings, newest first, one per posting id. */
export interface FeedStore {
  /** Adds the postings the feed starts with, below any that arrived as events. */
  seed(rows: readonly JobRow[]): void;
  /** A posting was discovered: fetch it and put it at the top (ids already known are ignored). */
  add(postingId: number): void;
  /** A posting changed: fetch it again if the feed has it or is fetching it. */
  refresh(postingId: number): void;
  /** The loaded entries, newest first. The same array until something changes. */
  entries(): readonly FeedEntry[];
  subscribe(listener: () => void): () => void;
}

export function createFeedStore(_options: FeedStoreOptions): FeedStore {
  const stub = (): never => {
    throw new Error("not implemented");
  };
  return { seed: stub, add: stub, refresh: stub, entries: stub, subscribe: stub };
}
