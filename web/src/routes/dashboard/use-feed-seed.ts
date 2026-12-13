import { type UseQueryResult, useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import type { ApiError } from "../../api/client";
import { listJobs } from "../../api/endpoints";
import { queryKeys } from "../../api/query-keys";
import type { JobsPage, JobsQuery } from "../../api/types";
import { useServices } from "../../services";

const SEED_QUERY: JobsQuery = { tab: "all", sort: "date", limit: 20 };

/** Loads the postings the live feed starts with and hands them to it. */
export function useFeedSeed(): UseQueryResult<JobsPage, ApiError> {
  const { api, feed } = useServices();
  const seed = useQuery<JobsPage, ApiError>({
    queryKey: queryKeys.feedSeed(),
    queryFn: ({ signal }) => listJobs(api, SEED_QUERY, null, signal),
    // Fetched again on each visit; the feed itself keeps what it has.
    gcTime: 0,
  });
  useEffect(() => {
    if (seed.data !== undefined) {
      feed.seed(seed.data.items);
    }
  }, [feed, seed.data]);
  return seed;
}
