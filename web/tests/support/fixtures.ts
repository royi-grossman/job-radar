import type {
  CompaniesSummary,
  CompanyDetail,
  CompanyRow,
  Dashboard,
  DashboardCharts,
  JobDrawer,
  JobRow,
  JobsPage,
  LabelNext,
  LabelProgress,
  Pipeline,
  PipelineCard,
  ReviewBoard,
  Sources,
} from "@/api/types";

export const AS_OF = "2026-12-13T10:00:00Z";

export function jobRow(overrides: Partial<JobRow> = {}): JobRow {
  return {
    id: 1,
    title: "Backend Developer",
    company: { id: 10, name: "Acme" },
    location: "Tel Aviv",
    abroad: false,
    ats: "greenhouse",
    url: "https://jobs.example/1",
    first_seen_at: "2026-12-13T08:00:00Z",
    published_at: null,
    closed: false,
    role_family: "backend",
    min_years: 2,
    seniority: "mid",
    method: "rules",
    verdict: "fit",
    score: 72,
    new_today: true,
    watch_reasons: [],
    facts_missing: false,
    ...overrides,
  };
}

export function jobDrawer(overrides: Partial<JobDrawer> = {}): JobDrawer {
  return {
    ...jobRow(),
    as_of: AS_OF,
    department: "R&D",
    apply_url: "https://jobs.example/1/apply",
    text: { title: "Backend Developer", body: "We need a developer." },
    evidence: [],
    rules_version: "1",
    classified_at: "2026-12-13T08:01:00Z",
    score_breakdown: {
      total: 72,
      factors: [{ factor: "verdict", points: 40, reason: "fit" }],
    },
    watched: false,
    label: null,
    ...overrides,
  };
}

export function jobsPage(
  items: JobRow[],
  nextCursor: string | null = null,
  asOf: string = AS_OF,
): JobsPage {
  return { items, next_cursor: nextCursor, as_of: asOf };
}

export function companyRow(overrides: Partial<CompanyRow> = {}): CompanyRow {
  return {
    id: 10,
    name: "Acme",
    name_he: null,
    domain: "acme.example",
    size: null,
    category: null,
    has_logo: false,
    boards: 1,
    open_israel_postings: 3,
    watched: false,
    ...overrides,
  };
}

export function dashboard(overrides: Partial<Dashboard> = {}): Dashboard {
  return {
    companies: 0,
    approved_boards: 0,
    open_israel_postings: 0,
    new_today: 0,
    fit_today: 0,
    new_this_week: 0,
    fit_open: 0,
    as_of: AS_OF,
    ...overrides,
  };
}

export function labelProgress(overrides: Partial<LabelProgress> = {}): LabelProgress {
  return { labelled: 0, labelled_hebrew: 0, target: 60, target_hebrew: 25, ...overrides };
}

export function labelNext(
  posting: Partial<JobDrawer> = {},
  progress: Partial<LabelProgress> = {},
): LabelNext {
  return { posting: jobDrawer(posting), progress: labelProgress(progress) };
}

export function companiesSummary(overrides: Partial<CompaniesSummary> = {}): CompaniesSummary {
  return {
    total: 0,
    coverage: { board: 0, careers_only: 0, none: 0 },
    sizes: [],
    categories: [],
    changed_last_7_days: 0,
    ...overrides,
  };
}

export function companyDetail(overrides: Partial<CompanyDetail> = {}): CompanyDetail {
  return {
    id: 10,
    name: "Acme",
    name_he: null,
    legal_name_he: null,
    domain: "acme.example",
    careers_url: "https://acme.example/careers",
    size: "51-200",
    category: "Fintech",
    company_number: "510000001",
    watched: false,
    has_logo: false,
    first_seen_at: "2026-11-01T08:00:00Z",
    updated_at: "2026-12-10T08:00:00Z",
    open_israel_postings: 2,
    boards: [],
    changes: [],
    ...overrides,
  };
}

export function dashboardCharts(overrides: Partial<DashboardCharts> = {}): DashboardCharts {
  return {
    role_family: [],
    funnel: { open: 0, software: 0, matches: 0 },
    top_companies: [],
    published: [],
    ...overrides,
  };
}

export function sources(overrides: Partial<Sources> = {}): Sources {
  return { sources: [], recent_runs: [], events: [], ...overrides };
}

export function reviewBoard(overrides: Partial<ReviewBoard> = {}): ReviewBoard {
  return {
    id: 1,
    company_id: 10,
    company_name: "Acme",
    company_domain: "acme.example",
    has_logo: false,
    ats: "greenhouse",
    token: "acme",
    board_url: "https://boards.example/acme",
    match_score: 0.91,
    found_by: "domain",
    last_error: null,
    ...overrides,
  };
}

export function pipelineCard(overrides: Partial<PipelineCard> = {}): PipelineCard {
  return {
    id: "card-1",
    stage: "saved",
    posting: {
      id: 1,
      title: "Backend Developer",
      company_id: 10,
      company_name: "Acme",
      has_logo: false,
      url: "https://jobs.example/1",
    },
    contact: { role: "Engineering manager", name: "Dana Test" },
    draft: "Hello, I saw the role.",
    updated_at: "2026-12-12T08:00:00Z",
    note: null,
    ...overrides,
  };
}

export function pipeline(overrides: Partial<Pipeline> = {}): Pipeline {
  return { cards: [], quota: { used: 0, limit: 10 }, ...overrides };
}
