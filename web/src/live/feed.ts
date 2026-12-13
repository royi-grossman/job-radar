import { ApiError } from "../api/client";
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

interface Slot {
  id: number;
  fresh: boolean;
  /** Absent until the posting has been fetched. */
  entry?: FeedEntry;
}

export function createFeedStore({ fetchPosting }: FeedStoreOptions): FeedStore {
  let slots: Slot[] = [];
  let shown: readonly FeedEntry[] = [];
  const queued = new Set<number>();
  const running = new Set<number>();
  /** Ids that changed while they were being fetched. */
  const changed = new Set<number>();
  const listeners = new Set<() => void>();

  const find = (id: number) => slots.find((slot) => slot.id === id);

  const publish = () => {
    const next: FeedEntry[] = [];
    for (const slot of slots) {
      if (slot.entry !== undefined) {
        next.push(slot.entry);
      }
    }
    if (next.length === shown.length && next.every((entry, i) => entry === shown[i])) {
      return;
    }
    shown = next;
    for (const listener of listeners) {
      listener();
    }
  };

  const trim = () => {
    for (const { id } of slots.splice(FEED_LIMIT)) {
      queued.delete(id);
    }
  };

  const load = (id: number) => {
    running.add(id);
    new Promise<JobRow>((resolve) => resolve(fetchPosting(id)))
      .then(
        (posting) => {
          const slot = find(id);
          if (slot !== undefined) {
            slot.entry = { posting, fresh: slot.fresh };
          }
        },
        (error: unknown) => {
          const slot = find(id);
          const gone = error instanceof ApiError && error.status === 404;
          // A failed refresh keeps the old item, unless the posting is gone.
          if (slot !== undefined && (slot.entry === undefined || gone)) {
            slots = slots.filter((other) => other !== slot);
          }
        },
      )
      .finally(() => {
        running.delete(id);
        if (changed.delete(id) && find(id) !== undefined) {
          queued.add(id);
        }
        publish();
        pump();
      });
  };

  const pump = () => {
    for (const id of queued) {
      if (running.size >= FEED_CONCURRENCY) {
        return;
      }
      if (!running.has(id)) {
        queued.delete(id);
        load(id);
      }
    }
  };

  return {
    seed(rows) {
      const known = new Set(slots.map((slot) => slot.id));
      const added: Slot[] = [];
      for (const posting of rows) {
        if (!known.has(posting.id)) {
          known.add(posting.id);
          added.push({ id: posting.id, fresh: false, entry: { posting, fresh: false } });
        }
      }
      // Below what arrived as events; rows seeded again are newer than the earlier seed.
      const arrived = slots.filter((slot) => slot.fresh);
      slots = [...arrived, ...added, ...slots.filter((slot) => !slot.fresh)];
      trim();
      publish();
    },
    add(postingId) {
      if (find(postingId) !== undefined) {
        return;
      }
      slots.unshift({ id: postingId, fresh: true });
      trim();
      if (!running.has(postingId)) {
        queued.add(postingId);
      }
      publish();
      pump();
    },
    refresh(postingId) {
      if (find(postingId) === undefined) {
        return;
      }
      if (running.has(postingId)) {
        changed.add(postingId);
      } else {
        queued.add(postingId);
        pump();
      }
    },
    entries: () => shown,
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}
