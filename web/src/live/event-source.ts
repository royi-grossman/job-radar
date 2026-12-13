/** The part of `EventSource` the app uses. */
export interface EventSourceLike {
  /** 0 connecting, 1 open, 2 closed. */
  readonly readyState: number;
  addEventListener(type: string, listener: (event: Event) => void): void;
  close(): void;
}

export type EventSourceFactory = (url: string) => EventSourceLike;

export const EVENTS_URL = "/api/events";

/** After the browser gives up on a stream (readyState 2), a new one is opened after this long. */
export const REOPEN_MS = 5000;

export const browserEventSource: EventSourceFactory = (url) => new EventSource(url);
