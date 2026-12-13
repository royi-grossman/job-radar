import type { components, operations } from "./schema";

type Schemas = components["schemas"];

export type Ats = Schemas["Ats"];
export type CompaniesPage = Schemas["CompaniesPage"];
export type CompanyRef = Schemas["CompanyRef"];
export type CompanyRow = Schemas["CompanyRow"];
export type Dashboard = Schemas["Dashboard"];
export type EvidenceItem = Schemas["EvidenceItem"];
export type JobDrawer = Schemas["JobDrawer"];
export type JobRow = Schemas["JobRow"];
export type JobsPage = Schemas["JobsPage"];
export type LabelBody = Schemas["LabelBody"];
export type LabelNext = Schemas["LabelNext"];
export type LabelOut = Schemas["LabelOut"];
export type LabelProgress = Schemas["LabelProgressOut"];
export type Order = Schemas["Order"];
export type RoleFamily = Schemas["RoleFamily"];
export type Sort = Schemas["Sort"];
export type Tab = Schemas["Tab"];
export type Verdict = Schemas["Verdict"];
export type WatchResult = Schemas["WatchResult"];

type QueryOf<Name extends keyof operations> = NonNullable<operations[Name]["parameters"]["query"]>;

/** Query of `GET /api/v1/jobs` without the paging parameters. */
export type JobsQuery = Omit<QueryOf<"list_jobs_api_v1_jobs_get">, "cursor">;
/** Query of `GET /api/v1/companies` without the paging parameters. */
export type CompaniesQuery = Omit<QueryOf<"list_companies_api_v1_companies_get">, "cursor">;
