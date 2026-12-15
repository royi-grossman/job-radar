import type { components, operations } from "./schema";

type Schemas = components["schemas"];

export type Ats = Schemas["Ats"];
export type CompaniesPage = Schemas["CompaniesPage"];
export type BoardDecision = Schemas["BoardDecision"];
export type CompaniesSummary = Schemas["CompaniesSummary"];
export type CompanyBoard = Schemas["CompanyBoardOut"];
export type CompanyChange = Schemas["CompanyChangeOut"];
export type CompanyDetail = Schemas["CompanyDetail"];
export type DashboardCharts = Schemas["DashboardCharts"];
export type JobInsights = Schemas["JobInsights"];
export type ModelInsight = Schemas["ModelInsight"];
export type Pipeline = Schemas["Pipeline"];
export type Profile = Schemas["ProfileOut"];
/** What the profile form sends; the same four fields, without `is_default`. */
export type ProfileBody = Omit<Profile, "is_default">;
export type PipelineCard = Schemas["PipelineCard"];
export type ReviewBoard = Schemas["ReviewBoard"];
export type ReviewBoards = Schemas["ReviewBoards"];
export type RunOut = Schemas["RunOut"];
export type SimilarJob = Schemas["SimilarJob"];
export type SourceOut = Schemas["SourceOut"];
export type Sources = Schemas["Sources"];
export type TopicCount = Schemas["TopicCount"];
export type ValueCount = Schemas["ValueCount"];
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
