import type { LiveStatus } from "./controller";

/**
 * Opens the app's one event stream (the services' factory, `EVENTS_URL`) and feeds it into the
 * services' query client and feed. Called once, by the shell. Returns the connection state.
 */
export function useLiveEvents(): LiveStatus {
  throw new Error("not implemented");
}
