import { createMemoryHistory } from "@tanstack/react-router";
import { render } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import type { ReactNode } from "react";
import { App } from "@/App";
import { createAppRouter } from "@/routes/router";
import { createServices, type Services, ServicesProvider } from "@/services";
import { createFakeApi, type FakeApi } from "./fake-api";
import { createFakeEvents, type FakeEvents } from "./fake-events";

export interface Harness {
  api: FakeApi;
  events: FakeEvents;
  services: Services;
}

export interface HarnessOptions {
  api?: FakeApi;
  events?: FakeEvents;
}

/** Services wired to the fakes, without retries. */
export function createHarness(options: HarnessOptions = {}): Harness {
  const api = options.api ?? createFakeApi();
  const events = options.events ?? createFakeEvents();
  const services = createServices({ fetch: api.fetch, eventSource: events.factory, retry: false });
  return { api, events, services };
}

/** A `wrapper` for `render` and `renderHook`. */
export function wrapperFor(services: Services) {
  return ({ children }: { children: ReactNode }) => (
    <ServicesProvider services={services}>{children}</ServicesProvider>
  );
}

/** The whole app at `path` (with any search parameters), on a memory history. */
export function renderApp(options: HarnessOptions & { path?: string } = {}) {
  const harness = createHarness(options);
  const history = createMemoryHistory({ initialEntries: [options.path ?? "/"] });
  const router = createAppRouter({ history });
  const user: UserEvent = userEvent.setup();
  const view = render(<App services={harness.services} router={router} />);
  return { ...view, ...harness, router, history, user };
}

/** One component inside the services, without the router. */
export function renderWithServices(ui: ReactNode, options: HarnessOptions = {}) {
  const harness = createHarness(options);
  const user: UserEvent = userEvent.setup();
  const view = render(ui, { wrapper: wrapperFor(harness.services) });
  return { ...view, ...harness, user };
}
