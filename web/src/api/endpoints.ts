import type { ApiClient } from "./client";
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

export function getDashboard(_api: ApiClient, _signal?: AbortSignal): Promise<Dashboard> {
  throw new Error("not implemented");
}

export function listJobs(
  _api: ApiClient,
  _query: JobsQuery,
  _cursor: string | null,
  _signal?: AbortSignal,
): Promise<JobsPage> {
  throw new Error("not implemented");
}

export function getJob(
  _api: ApiClient,
  _id: number,
  _asOf?: string,
  _signal?: AbortSignal,
): Promise<JobDrawer> {
  throw new Error("not implemented");
}

export function putJobWatch(_api: ApiClient, _id: number, _watched: boolean): Promise<WatchResult> {
  throw new Error("not implemented");
}

export function listCompanies(
  _api: ApiClient,
  _query: CompaniesQuery,
  _cursor: string | null,
  _signal?: AbortSignal,
): Promise<CompaniesPage> {
  throw new Error("not implemented");
}

export function putCompanyWatch(
  _api: ApiClient,
  _id: number,
  _watched: boolean,
): Promise<WatchResult> {
  throw new Error("not implemented");
}

/** `null` when the queue is done (204). */
export function getNextLabel(_api: ApiClient, _signal?: AbortSignal): Promise<LabelNext | null> {
  throw new Error("not implemented");
}

export function getLabelProgress(_api: ApiClient, _signal?: AbortSignal): Promise<LabelProgress> {
  throw new Error("not implemented");
}

export function putLabel(
  _api: ApiClient,
  _postingId: number,
  _body: LabelBody,
): Promise<LabelProgress> {
  throw new Error("not implemented");
}

export function skipLabel(_api: ApiClient, _postingId: number): Promise<LabelProgress> {
  throw new Error("not implemented");
}
