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
  companiesSummary: () => ["companies-summary"] as const,
  companyAll: () => ["company"] as const,
  company: (id: number) => ["company", id] as const,
  charts: () => ["dashboard-charts"] as const,
  insights: (id: number) => ["insights", id] as const,
  sources: () => ["sources"] as const,
  reviewBoards: () => ["review-boards"] as const,
  pipeline: () => ["pipeline"] as const,
  feedSeed: () => ["feed-seed"] as const,
  profile: () => ["profile"] as const,
  label: () => ["label"] as const,
  labelNext: () => ["label", "next"] as const,
  labelProgress: () => ["label", "progress"] as const,
};
