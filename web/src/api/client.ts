import createClient, { type Client } from "openapi-fetch";
import type { paths } from "./schema";

/** The `fetch` the client calls: always with a `Request` object. */
export type FetchLike = (request: Request) => Promise<Response>;

export type ApiClient = Client<paths>;

/** A failed API call. `status` is 0 when the server could not be reached. */
export class ApiError extends Error {
  readonly status: number;
  /** The `detail` of the API's error body, when there is one. */
  readonly detail: unknown;

  constructor(status: number, detail?: unknown) {
    super(`API request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export interface ApiClientOptions {
  fetch?: FetchLike;
  /** Defaults to the page's own origin. */
  baseUrl?: string;
}

/** The typed client. Every write carries `Content-Type: application/json`. */
export function createApiClient(options: ApiClientOptions = {}): ApiClient {
  return createClient<paths>({
    // The same origin as the page, spelled out because `Request` needs an absolute URL in tests.
    baseUrl: options.baseUrl ?? globalThis.location?.origin ?? "",
    // Looked up at call time, so a test may also stub the global.
    fetch: options.fetch ?? ((request) => globalThis.fetch(request)),
  });
}
