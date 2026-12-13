import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createContext, type ReactNode, useContext } from "react";
import { type ApiClient, createApiClient, type FetchLike } from "./api/client";
import { getJob } from "./api/endpoints";
import { browserEventSource, type EventSourceFactory } from "./live/event-source";
import { createFeedStore, type FeedStore } from "./live/feed";

/** Everything the app talks to, built once per running app (or per test). */
export interface Services {
  api: ApiClient;
  queryClient: QueryClient;
  feed: FeedStore;
  eventSource: EventSourceFactory;
}

export interface ServicesOptions {
  fetch?: FetchLike;
  eventSource?: EventSourceFactory;
  /** Retry a failed query once (off in tests). Defaults to true. */
  retry?: boolean;
}

export function createServices(options: ServicesOptions = {}): Services {
  const api = createApiClient({ fetch: options.fetch });
  const queryClient = new QueryClient({
    defaultOptions: {
      // The event stream says when data is stale, so results stay fresh for a while.
      queries: { staleTime: 30_000, retry: options.retry === false ? false : 1 },
      mutations: { retry: false },
    },
  });
  return {
    api,
    queryClient,
    feed: createFeedStore({ fetchPosting: (postingId) => getJob(api, postingId) }),
    eventSource: options.eventSource ?? browserEventSource,
  };
}

const ServicesContext = createContext<Services | null>(null);

export function ServicesProvider({
  services,
  children,
}: {
  services: Services;
  children: ReactNode;
}) {
  return (
    <ServicesContext value={services}>
      <QueryClientProvider client={services.queryClient}>{children}</QueryClientProvider>
    </ServicesContext>
  );
}

export function useServices(): Services {
  const services = useContext(ServicesContext);
  if (services === null) {
    throw new Error("ServicesProvider is missing");
  }
  return services;
}
