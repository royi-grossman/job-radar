import type { FetchLike } from "@/api/client";
import {
  companiesSummary,
  dashboard,
  dashboardCharts,
  jobsPage,
  labelProgress,
  pipeline,
  sources,
} from "./fixtures";

export interface RecordedCall {
  method: string;
  url: URL;
  path: string;
  query: URLSearchParams;
  headers: Headers;
  /** The parsed JSON body, or undefined without one. */
  body: unknown;
  /** The `:name` parts of the matched pattern. */
  params: Record<string, string>;
}

/** Returns a `Response`, or any other value to send as JSON with status 200. */
export type Handler = (call: RecordedCall) => unknown;

export interface FakeApi {
  fetch: FetchLike;
  /** Every request made, in order. */
  calls: RecordedCall[];
  /** Sets (or replaces) a route, such as `on("GET /api/v1/jobs/:id", ...)`. */
  on(route: string, handler: Handler): void;
  /** The calls that matched a route pattern. */
  callsTo(route: string): RecordedCall[];
}

export const json = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

export const noContent = (): Response => new Response(null, { status: 204 });

/** Use inside a handler to fail as an unreachable server does. */
export const networkError = (): never => {
  throw new TypeError("Failed to fetch");
};

function match(route: string, method: string, path: string): Record<string, string> | null {
  const [wantedMethod, pattern = ""] = route.split(" ");
  const want = pattern.split("/");
  const got = path.split("/");
  if (wantedMethod !== method || want.length !== got.length) {
    return null;
  }
  const params: Record<string, string> = {};
  for (const [index, part] of want.entries()) {
    if (part.startsWith(":")) {
      params[part.slice(1)] = got[index] as string;
    } else if (part !== got[index]) {
      return null;
    }
  }
  return params;
}

/**
 * A stand-in for the API. By default the dashboard is all zeros, the lists are empty and the
 * label queue is done; anything else answers 404.
 */
export function createFakeApi(routes: Record<string, Handler> = {}): FakeApi {
  const handlers = new Map<string, Handler>(
    Object.entries({
      "GET /api/v1/dashboard": () => dashboard(),
      "GET /api/v1/jobs": () => jobsPage([]),
      "GET /api/v1/companies": () => ({ items: [], next_cursor: null }),
      "GET /api/v1/companies/summary": () => companiesSummary(),
      "GET /api/v1/dashboard/charts": () => dashboardCharts(),
      "GET /api/v1/jobs/:id/insights": () => ({ similar: [], model: null }),
      "GET /api/v1/sources": () => sources(),
      "GET /api/v1/review/boards": () => ({ items: [], total: 0 }),
      "GET /api/v1/pipeline": () => pipeline(),
      "GET /api/v1/profile": () => ({
        target_families: ["backend", "frontend", "full_stack", "generic", "software_engineer"],
        seniority: ["entry"],
        min_years: 0,
        max_years: 2,
        is_default: true,
      }),
      "GET /api/v1/labels/next": () => noContent(),
      "GET /api/v1/labels/progress": () => labelProgress(),
      ...routes,
    }),
  );
  const calls: RecordedCall[] = [];
  return {
    calls,
    on: (route, handler) => {
      handlers.set(route, handler);
    },
    callsTo: (route) =>
      calls.filter((call) => match(route, call.method, call.url.pathname) !== null),
    fetch: async (request) => {
      const url = new URL(request.url);
      const text = await request.clone().text();
      const call: RecordedCall = {
        method: request.method,
        url,
        path: url.pathname,
        query: url.searchParams,
        headers: request.headers,
        body: text === "" ? undefined : JSON.parse(text),
        params: {},
      };
      calls.push(call);
      // An exact route wins over a pattern.
      const found = [...handlers]
        .map(([route, handler]) => ({
          route,
          handler,
          params: match(route, call.method, call.path),
        }))
        .filter((entry) => entry.params !== null)
        .sort((a, b) => Number(a.route.includes(":")) - Number(b.route.includes(":")))[0];
      if (found === undefined) {
        return json({ detail: "not found" }, 404);
      }
      call.params = found.params ?? {};
      const result = await found.handler(call);
      return result instanceof Response ? result : json(result);
    },
  };
}
