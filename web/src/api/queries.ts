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
  getCompaniesSummary,
  getCompany,
  getDashboard,
  getDashboardCharts,
  getJob,
  getJobInsights,
  getLabelProgress,
  getNextLabel,
  getPipeline,
  getProfile,
  getReviewBoards,
  getSources,
  listCompanies,
  listJobs,
} from "./endpoints";
import { queryKeys } from "./query-keys";
import type {
  CompaniesPage,
  CompaniesQuery,
  CompaniesSummary,
  CompanyDetail,
  Dashboard,
  DashboardCharts,
  JobDrawer,
  JobInsights,
  JobsPage,
  JobsQuery,
  LabelNext,
  LabelProgress,
  Pipeline,
  Profile,
  ReviewBoards,
  Sources,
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

export function useProfile(): UseQueryResult<Profile, ApiError> {
  const { api } = useServices();
  return useQuery<Profile, ApiError>({
    queryKey: queryKeys.profile(),
    queryFn: ({ signal }) => getProfile(api, signal),
  });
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

function simple<T>(
  key: readonly unknown[],
  fetcher: (signal: AbortSignal) => Promise<T>,
  enabled = true,
) {
  return {
    queryKey: key,
    queryFn: ({ signal }: { signal: AbortSignal }) => fetcher(signal),
    enabled,
  };
}

export function useCompaniesSummary(): UseQueryResult<CompaniesSummary, ApiError> {
  const { api } = useServices();
  return useQuery<CompaniesSummary, ApiError>(
    simple(queryKeys.companiesSummary(), (signal) => getCompaniesSummary(api, signal)),
  );
}

export function useCompany(id: number | undefined): UseQueryResult<CompanyDetail, ApiError> {
  const { api } = useServices();
  return useQuery<CompanyDetail, ApiError>(
    simple(
      queryKeys.company(id ?? 0),
      (signal) => getCompany(api, id as number, signal),
      id !== undefined,
    ),
  );
}

export function useDashboardCharts(): UseQueryResult<DashboardCharts, ApiError> {
  const { api } = useServices();
  return useQuery<DashboardCharts, ApiError>(
    simple(queryKeys.charts(), (signal) => getDashboardCharts(api, signal)),
  );
}

export function useJobInsights(id: number | undefined): UseQueryResult<JobInsights, ApiError> {
  const { api } = useServices();
  return useQuery<JobInsights, ApiError>(
    simple(
      queryKeys.insights(id ?? 0),
      (signal) => getJobInsights(api, id as number, signal),
      id !== undefined,
    ),
  );
}

export function useSources(): UseQueryResult<Sources, ApiError> {
  const { api } = useServices();
  return useQuery<Sources, ApiError>(
    simple(queryKeys.sources(), (signal) => getSources(api, signal)),
  );
}

export function useReviewBoards(): UseQueryResult<ReviewBoards, ApiError> {
  const { api } = useServices();
  return useQuery<ReviewBoards, ApiError>(
    simple(queryKeys.reviewBoards(), (signal) => getReviewBoards(api, signal)),
  );
}

export function usePipeline(): UseQueryResult<Pipeline, ApiError> {
  const { api } = useServices();
  return useQuery<Pipeline, ApiError>(
    simple(queryKeys.pipeline(), (signal) => getPipeline(api, signal)),
  );
}
