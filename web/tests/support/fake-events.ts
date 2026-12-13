import type { EventSourceFactory, EventSourceLike } from "@/live/event-source";

export class FakeEventSource implements EventSourceLike {
  readyState = 0;
  closed = false;
  private readonly target = new EventTarget();

  constructor(readonly url: string) {}

  addEventListener(type: string, listener: (event: Event) => void): void {
    this.target.addEventListener(type, listener);
  }

  close(): void {
    this.closed = true;
    this.readyState = 2;
  }

  open(): void {
    this.readyState = 1;
    this.target.dispatchEvent(new Event("open"));
  }

  /** `gone` means the browser gave up (readyState 2) instead of reconnecting. */
  fail(gone = false): void {
    this.readyState = gone ? 2 : 0;
    this.target.dispatchEvent(new Event("error"));
  }

  /** Sends one event; a string is sent as it is, anything else as JSON. */
  emit(topic: string, data: unknown): void {
    const text = typeof data === "string" ? data : JSON.stringify(data);
    this.target.dispatchEvent(new MessageEvent(topic, { data: text }));
  }
}

export interface FakeEvents {
  factory: EventSourceFactory;
  /** Every stream the app opened. */
  sources: FakeEventSource[];
  /** The latest stream; throws when none was opened. */
  current(): FakeEventSource;
}

export function createFakeEvents(): FakeEvents {
  const sources: FakeEventSource[] = [];
  return {
    sources,
    factory: (url) => {
      const source = new FakeEventSource(url);
      sources.push(source);
      return source;
    },
    current: () => {
      const source = sources.at(-1);
      if (source === undefined) {
        throw new Error("no event stream was opened");
      }
      return source;
    },
  };
}
