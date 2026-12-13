import type { CompaniesQuery, JobsQuery } from "./types";

/** Every TanStack Query key. Invalidating a `...All` key covers everything under it. */
export const queryKeys = {
  dashboard: () => ["dashboard"] as const,
  jobsAll: () => ["jobs"] as const,
  jobs: (query: JobsQuery) => ["jobs", query] as const,
  jobAll: () => ["job"] as const,
  job: (id: number, asOf?: string) => ["job", id, asOf ?? null] as const,
  companiesAll: () => ["companies"] as const,
  companies: (query: CompaniesQuery) => ["companies", query] as const,
  feedSeed: () => ["feed-seed"] as const,
  label: () => ["label"] as const,
  labelNext: () => ["label", "next"] as const,
  labelProgress: () => ["label", "progress"] as const,
};
