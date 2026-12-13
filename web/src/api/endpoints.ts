import { type ApiClient, ApiError } from "./client";
import type {
  CompaniesPage,
  CompaniesQuery,
  Dashboard,
  JobDrawer,
  JobsPage,
  JobsQuery,
  LabelBody,
  LabelNext,
  LabelProgress,
  WatchResult,
} from "./types";

// One function per endpoint. Each rejects with `ApiError` on a network error or a non-2xx status.

interface ApiResult<T> {
  data?: T;
  error?: unknown;
  response: Response;
}

async function call<T>(request: Promise<ApiResult<T>>, signal?: AbortSignal): Promise<T> {
  let result: ApiResult<T>;
  try {
    result = await request;
  } catch (error) {
    // A cancelled request is not a failure of the server.
    if (signal?.aborted) {
      throw error;
    }
    throw new ApiError(0);
  }
  const { data, error, response } = result;
  if (!response.ok) {
    const detailed = typeof error === "object" && error !== null && "detail" in error;
    throw new ApiError(response.status, detailed ? error.detail : undefined);
  }
  return data as T;
}

export function getDashboard(api: ApiClient, signal?: AbortSignal): Promise<Dashboard> {
  return call(api.GET("/api/v1/dashboard", { signal }), signal);
}

export function listJobs(
  api: ApiClient,
  query: JobsQuery,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<JobsPage> {
  const params = { query: { ...query, cursor: cursor ?? undefined } };
  return call(api.GET("/api/v1/jobs", { params, signal }), signal);
}

export function getJob(
  api: ApiClient,
  id: number,
  asOf?: string,
  signal?: AbortSignal,
): Promise<JobDrawer> {
  const params = { path: { id }, query: { as_of: asOf } };
  return call(api.GET("/api/v1/jobs/{id}", { params, signal }), signal);
}

export function putJobWatch(api: ApiClient, id: number, watched: boolean): Promise<WatchResult> {
  const params = { path: { id } };
  return call(api.PUT("/api/v1/jobs/{id}/watch", { params, body: { watched } }));
}

export function listCompanies(
  api: ApiClient,
  query: CompaniesQuery,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<CompaniesPage> {
  const params = { query: { ...query, cursor: cursor ?? undefined } };
  return call(api.GET("/api/v1/companies", { params, signal }), signal);
}

export function putCompanyWatch(
  api: ApiClient,
  id: number,
  watched: boolean,
): Promise<WatchResult> {
  const params = { path: { id } };
  return call(api.PUT("/api/v1/companies/{id}/watch", { params, body: { watched } }));
}

/** `null` when the queue is done (204). */
export async function getNextLabel(
  api: ApiClient,
  signal?: AbortSignal,
): Promise<LabelNext | null> {
  const request = api.GET("/api/v1/labels/next", { signal });
  const data = await call<LabelNext | undefined>(request, signal);
  return data ?? null;
}

export function getLabelProgress(api: ApiClient, signal?: AbortSignal): Promise<LabelProgress> {
  return call(api.GET("/api/v1/labels/progress", { signal }), signal);
}

export function putLabel(
  api: ApiClient,
  postingId: number,
  body: LabelBody,
): Promise<LabelProgress> {
  const params = { path: { posting_id: postingId } };
  return call(api.PUT("/api/v1/labels/{posting_id}", { params, body }));
}

export function skipLabel(api: ApiClient, postingId: number): Promise<LabelProgress> {
  const params = { path: { posting_id: postingId } };
  return call(api.POST("/api/v1/labels/{posting_id}/skip", { params, body: {} }));
}
