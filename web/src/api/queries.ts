import type { InfiniteData, UseInfiniteQueryResult, UseQueryResult } from "@tanstack/react-query";
import type { ApiError } from "./client";
import type {
  CompaniesPage,
  CompaniesQuery,
  Dashboard,
  JobDrawer,
  JobsPage,
  JobsQuery,
  LabelNext,
  LabelProgress,
} from "./types";

// Query hooks. They take the API client from the services in context.

export function useDashboard(): UseQueryResult<Dashboard, ApiError> {
  throw new Error("not implemented");
}

export function useJobsList(
  _query: JobsQuery,
): UseInfiniteQueryResult<InfiniteData<JobsPage, string | null>, ApiError> {
  throw new Error("not implemented");
}

/** Disabled while `id` is undefined or `enabled` is false. */
export function useJob(
  _id: number | undefined,
  _asOf?: string,
  _enabled?: boolean,
): UseQueryResult<JobDrawer, ApiError> {
  throw new Error("not implemented");
}

export function useCompaniesList(
  _query: CompaniesQuery,
): UseInfiniteQueryResult<InfiniteData<CompaniesPage, string | null>, ApiError> {
  throw new Error("not implemented");
}

export function useNextLabel(): UseQueryResult<LabelNext | null, ApiError> {
  throw new Error("not implemented");
}

export function useLabelProgress(): UseQueryResult<LabelProgress, ApiError> {
  throw new Error("not implemented");
}
