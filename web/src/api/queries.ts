import {
  type InfiniteData,
  type UseInfiniteQueryResult,
  type UseQueryResult,
  useInfiniteQuery,
  useQuery,
} from "@tanstack/react-query";
import { useServices } from "../services";
import type { ApiError } from "./client";
import {
  getDashboard,
  getJob,
  getLabelProgress,
  getNextLabel,
  listCompanies,
  listJobs,
} from "./endpoints";
import { queryKeys } from "./query-keys";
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
  const { api } = useServices();
  return useQuery<Dashboard, ApiError>({
    queryKey: queryKeys.dashboard(),
    queryFn: ({ signal }) => getDashboard(api, signal),
  });
}

export function useJobsList(
  query: JobsQuery,
): UseInfiniteQueryResult<InfiniteData<JobsPage, string | null>, ApiError> {
  const { api } = useServices();
  return useInfiniteQuery({
    queryKey: queryKeys.jobs(query),
    queryFn: ({ pageParam, signal }) => listJobs(api, query, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last: JobsPage) => last.next_cursor,
  }) as UseInfiniteQueryResult<InfiniteData<JobsPage, string | null>, ApiError>;
}

/** Disabled while `id` is undefined or `enabled` is false. */
export function useJob(
  id: number | undefined,
  asOf?: string,
  enabled = true,
): UseQueryResult<JobDrawer, ApiError> {
  const { api } = useServices();
  return useQuery<JobDrawer, ApiError>({
    queryKey: queryKeys.job(id ?? 0, asOf),
    queryFn: ({ signal }) => getJob(api, id as number, asOf, signal),
    enabled: enabled && id !== undefined,
    // A new `as_of` keeps the same posting on screen while it loads.
    placeholderData: (previous) => (previous?.id === id ? previous : undefined),
  });
}

export function useCompaniesList(
  query: CompaniesQuery,
): UseInfiniteQueryResult<InfiniteData<CompaniesPage, string | null>, ApiError> {
  const { api } = useServices();
  return useInfiniteQuery({
    queryKey: queryKeys.companies(query),
    queryFn: ({ pageParam, signal }) => listCompanies(api, query, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last: CompaniesPage) => last.next_cursor,
  }) as UseInfiniteQueryResult<InfiniteData<CompaniesPage, string | null>, ApiError>;
}

export function useNextLabel(): UseQueryResult<LabelNext | null, ApiError> {
  const { api } = useServices();
  return useQuery<LabelNext | null, ApiError>({
    queryKey: queryKeys.labelNext(),
    queryFn: ({ signal }) => getNextLabel(api, signal),
    // The posting being labelled does not change under the user's hands: it is fetched when the
    // screen opens, after an answer and on Retry.
    refetchOnMount: "always",
    refetchOnReconnect: false,
    refetchOnWindowFocus: false,
  });
}

export function useLabelProgress(): UseQueryResult<LabelProgress, ApiError> {
  const { api } = useServices();
  return useQuery<LabelProgress, ApiError>({
    queryKey: queryKeys.labelProgress(),
    queryFn: ({ signal }) => getLabelProgress(api, signal),
    refetchOnMount: "always",
    refetchOnReconnect: false,
    refetchOnWindowFocus: false,
  });
}
