import type { QueryClient, QueryKey } from "@tanstack/react-query";
import { queryKeys } from "../api/query-keys";
import { handleLiveEvent } from "./events";
import type { FeedStore } from "./feed";

/** A burst of events gives one refetch this long after its last event... */
export const DEBOUNCE_MS = 2000;
/** ...and a stream that never pauses still refetches this often. */
export const MAX_WAIT_MS = 10_000;

export type LiveStatus = "live" | "reconnecting" | "offline";

export interface LiveControllerOptions {
  queryClient: QueryClient;
  feed: FeedStore;
}

/** Applies the events of one stream to the query cache and the feed. */
export interface LiveController {
  onEvent(topic: string, data: string): void;
  /** The stream opened. After an error this marks every list and the dashboard stale at once. */
  onOpen(): void;
  /** The stream failed; `closed` means the browser will not reconnect by itself. */
  onError(closed: boolean): void;
  status(): LiveStatus;
  /** Calls `listener` on every status change; returns the unsubscribe function. */
  subscribe(listener: () => void): () => void;
  /** Drops pending debounced work. */
  dispose(): void;
}

type Target = "jobs" | "dashboard" | "companies" | "profile";

/** The queries each target covers; the cards and charts share numbers, so they refetch together. */
const TARGET_KEYS: Record<Target, readonly QueryKey[]> = {
  jobs: [queryKeys.jobsAll()],
  dashboard: [queryKeys.dashboard(), queryKeys.charts()],
  companies: [queryKeys.companiesAll()],
  profile: [queryKeys.profile()],
};

export function createLiveController({ queryClient, feed }: LiveControllerOptions): LiveController {
  const pending = new Map<Target, { timer: ReturnType<typeof setTimeout>; since: number }>();
  const listeners = new Set<() => void>();
  let status: LiveStatus = "reconnecting";
  let failed = false;
  let warned = false;

  const setStatus = (next: LiveStatus) => {
    if (next !== status) {
      status = next;
      for (const listener of listeners) {
        listener();
      }
    }
  };

  const dispose = () => {
    for (const { timer } of pending.values()) {
      clearTimeout(timer);
    }
    pending.clear();
  };

  const markStale = (target: Target) => {
    const now = Date.now();
    const current = pending.get(target);
    const since = current?.since ?? now;
    clearTimeout(current?.timer);
    const refetch = () => {
      pending.delete(target);
      for (const queryKey of TARGET_KEYS[target]) {
        void queryClient.invalidateQueries({ queryKey });
      }
    };
    const timer = setTimeout(refetch, Math.min(DEBOUNCE_MS, since + MAX_WAIT_MS - now));
    pending.set(target, { timer, since });
  };

  return {
    onEvent(topic, data) {
      for (const action of handleLiveEvent(topic, data)) {
        if (action.type === "stale") {
          markStale(action.target);
        } else if (action.type === "feed-add") {
          feed.add(action.postingId);
        } else if (action.type === "feed-refresh") {
          feed.refresh(action.postingId);
        } else if (!warned) {
          warned = true;
          console.warn(`Ignored a malformed live event of topic ${topic}`);
        }
      }
    },
    onOpen() {
      setStatus("live");
      if (!failed) {
        return;
      }
      failed = false;
      // Events may have been missed: everything that lists postings or companies is stale.
      dispose();
      for (const queryKey of [
        queryKeys.jobsAll(),
        queryKeys.companiesAll(),
        queryKeys.dashboard(),
        queryKeys.charts(),
        queryKeys.feedSeed(),
      ]) {
        void queryClient.invalidateQueries({ queryKey });
      }
    },
    onError(closed) {
      failed = true;
      setStatus(closed ? "offline" : "reconnecting");
    },
    status: () => status,
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    dispose,
  };
}
