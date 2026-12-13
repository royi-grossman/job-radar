import type { QueryClient } from "@tanstack/react-query";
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

export function createLiveController(_options: LiveControllerOptions): LiveController {
  throw new Error("not implemented");
}
