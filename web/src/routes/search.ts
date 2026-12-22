import type {
  Ats,
  CompaniesQuery,
  JobsQuery,
  Order,
  RoleFamily,
  Sort,
  Tab,
  Verdict,
} from "../api/types";
import { en } from "../strings/en";

// The typed search parameters of every view. A missing value means the default.

export interface DashboardSearch {
  /** The posting open in the drawer. */
  posting?: number;
}

export interface JobsSearch {
  tab?: Tab;
  verdict?: Verdict[];
  role_family?: RoleFamily[];
  ats?: Ats[];
  /** YYYY-MM-DD */
  seen_since?: string;
  seen_until?: string;
  include_closed?: boolean;
  include_abroad?: boolean;
  /** A company id. */
  company?: number;
  sort?: Sort;
  order?: Order;
  posting?: number;
}

export interface CompaniesSearch {
  q?: string;
  watched?: boolean;
  has_boards?: boolean;
  ats?: Ats[];
  size?: string[];
  category?: string[];
}

export interface CompanySearch {
  posting?: number;
}

export const TABS = ["for_me", "watchlist", "all"] as const satisfies readonly Tab[];
export const VERDICTS = ["fit", "unknown", "unfit"] as const satisfies readonly Verdict[];
export const SORTS = ["score", "date", "company"] as const satisfies readonly Sort[];
export const ORDERS = ["asc", "desc"] as const satisfies readonly Order[];
export const ROLE_FAMILIES = Object.keys(en.roleFamily) as RoleFamily[];
export const ATS_VALUES = Object.keys(en.ats) as Ats[];

type Raw = Record<string, unknown>;

function oneOf<T extends string>(value: unknown, allowed: readonly T[]): T | undefined {
  return allowed.find((item) => item === value);
}

/** Accepts a list or a single value; unknown entries are dropped. */
function manyOf<T extends string>(value: unknown, allowed: readonly T[]): T[] | undefined {
  const values: unknown[] = Array.isArray(value) ? value : [value];
  const found = allowed.filter((item) => values.includes(item));
  return found.length > 0 ? found : undefined;
}

function id(value: unknown): number | undefined {
  const number = typeof value === "string" ? Number(value) : value;
  return typeof number === "number" && Number.isSafeInteger(number) && number > 0
    ? number
    : undefined;
}

function flag(value: unknown): true | undefined {
  return value === true || value === "true" ? true : undefined;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;

function day(value: unknown): string | undefined {
  return typeof value === "string" && DAY.test(value) ? value : undefined;
}

/** Accepts a list or a single text; empty and over-long entries are dropped. */
function texts(value: unknown): string[] | undefined {
  const values: unknown[] = Array.isArray(value) ? value : [value];
  const found = values
    .map((item) => (typeof item === "number" ? String(item) : item))
    .filter(
      (item): item is string => typeof item === "string" && item !== "" && item.length <= 100,
    );
  return found.length > 0 ? [...new Set(found)] : undefined;
}

/** Drops the keys without a value, so defaults stay out of the URL. */
function compact<T extends object>(values: { [K in keyof T]: T[K] | undefined }): T {
  return Object.fromEntries(Object.entries(values).filter(([, v]) => v !== undefined)) as T;
}

export { id as parseId };

export function parseDashboardSearch(raw: Raw): DashboardSearch {
  return compact<DashboardSearch>({ posting: id(raw.posting) });
}

export function parseJobsSearch(raw: Raw): JobsSearch {
  return compact<JobsSearch>({
    tab: oneOf(raw.tab, TABS),
    verdict: manyOf(raw.verdict, VERDICTS),
    role_family: manyOf(raw.role_family, ROLE_FAMILIES),
    ats: manyOf(raw.ats, ATS_VALUES),
    seen_since: day(raw.seen_since),
    seen_until: day(raw.seen_until),
    include_closed: flag(raw.include_closed),
    include_abroad: flag(raw.include_abroad),
    company: id(raw.company),
    sort: oneOf(raw.sort, SORTS),
    order: oneOf(raw.order, ORDERS),
    posting: id(raw.posting),
  });
}

export function parseCompaniesSearch(raw: Raw): CompaniesSearch {
  const q = typeof raw.q === "number" ? String(raw.q) : raw.q;
  return compact<CompaniesSearch>({
    q: typeof q === "string" && q !== "" ? q.slice(0, 200) : undefined,
    watched: flag(raw.watched),
    has_boards: flag(raw.has_boards),
    ats: manyOf(raw.ats, ATS_VALUES),
    size: texts(raw.size),
    category: texts(raw.category),
  });
}

export function parseCompanySearch(raw: Raw): CompanySearch {
  return compact<CompanySearch>({ posting: id(raw.posting) });
}

/** The API query for a jobs view; the open drawer is not part of it. */
export function toJobsQuery(search: JobsSearch): JobsQuery {
  const { posting: _, company, tab, ...filters } = search;
  return compact<JobsQuery>({ ...filters, tab: tab ?? "for_me", company_id: company });
}

/** The API query for the companies view: those with the most open roles first. */
export function toCompaniesQuery(search: CompaniesSearch): CompaniesQuery {
  return compact<CompaniesQuery>({ ...search, sort: "roles" });
}
