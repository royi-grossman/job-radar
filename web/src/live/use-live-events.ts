import { useEffect, useState } from "react";
import { useServices } from "../services";
import { createLiveController, type LiveStatus } from "./controller";
import { EVENTS_URL, type EventSourceLike, REOPEN_MS } from "./event-source";
import { LIVE_TOPICS } from "./events";

/**
 * Opens the app's one event stream (the services' factory, `EVENTS_URL`) and feeds it into the
 * services' query client and feed. Called once, by the shell. Returns the connection state.
 */
export function useLiveEvents(): LiveStatus {
  const { queryClient, feed, eventSource } = useServices();
  const [status, setStatus] = useState<LiveStatus>("reconnecting");

  useEffect(() => {
    const controller = createLiveController({ queryClient, feed });
    const unsubscribe = controller.subscribe(() => setStatus(controller.status()));
    let source: EventSourceLike;
    let reopen: ReturnType<typeof setTimeout> | undefined;

    const open = () => {
      const stream = eventSource(EVENTS_URL);
      source = stream;
      stream.addEventListener("open", () => controller.onOpen());
      stream.addEventListener("error", () => {
        const closed = stream.readyState === 2;
        controller.onError(closed);
        if (closed) {
          stream.close();
          reopen = setTimeout(open, REOPEN_MS);
        }
      });
      for (const topic of LIVE_TOPICS) {
        stream.addEventListener(topic, (event) => {
          controller.onEvent(topic, (event as MessageEvent<string>).data);
        });
      }
    };
    open();

    return () => {
      clearTimeout(reopen);
      source.close();
      unsubscribe();
      controller.dispose();
    };
  }, [queryClient, feed, eventSource]);

  return status;
}
