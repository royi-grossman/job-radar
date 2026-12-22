"""Request and response models. Their OpenAPI schema is what the web UI generates types from.

Field names are stable and snake_case; change one and the committed schema file must change too.
"""

from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool

from job_radar.classify.api import RoleFamily


def _to_utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC)


# A calendar day; the alias keeps a field called ``date`` from hiding the type.
Day = date

# Every timestamp in a response is ISO 8601 in UTC.
Moment = Annotated[datetime, AfterValidator(_to_utc)]


class Tab(StrEnum):
    FOR_ME = "for_me"
    WATCHLIST = "watchlist"
    ALL = "all"


class Sort(StrEnum):
    SCORE = "score"
    DATE = "date"
    COMPANY = "company"


class Order(StrEnum):
    ASC = "asc"
    DESC = "desc"


class CompanyRef(BaseModel):
    id: int
    name: str


class JobRow(BaseModel):
    """One posting in a list (and the top of the drawer)."""

    id: int
    title: str
    company: CompanyRef | None
    location: str
    abroad: bool
    ats: str | None
    url: str
    first_seen_at: Moment
    published_at: Moment | None
    closed: bool
    role_family: str | None
    min_years: int | None
    seniority: str | None
    method: str | None
    verdict: str
    score: int
    new_today: bool
    watch_reasons: list[Literal["company", "posting"]]
    facts_missing: bool


class JobsPage(BaseModel):
    items: list[JobRow]
    next_cursor: str | None
    as_of: Moment


class JobText(BaseModel):
    """The posting text as stored (not normalised)."""

    title: str
    body: str


class EvidenceItem(BaseModel):
    """The text behind a fact; ``start``/``end`` point into the original field, or are null."""

    fact: str
    field: str
    text: str
    start: int | None
    end: int | None


class FactorOut(BaseModel):
    factor: str
    points: float
    reason: str


class ScoreBreakdownOut(BaseModel):
    total: float
    factors: list[FactorOut]


class LabelOut(BaseModel):
    verdict: str
    role_family: str | None
    min_years: int | None
    labelled_at: Moment


class LabelProgressOut(BaseModel):
    labelled: int
    labelled_hebrew: int
    target: int
    target_hebrew: int


class JobDrawer(JobRow):
    """Everything about one posting, scored at ``as_of``."""

    as_of: Moment
    department: str | None
    apply_url: str | None
    text: JobText
    evidence: list[EvidenceItem]
    rules_version: str | None
    classified_at: Moment | None
    score_breakdown: ScoreBreakdownOut
    watched: bool
    label: LabelOut | None


class LabelNext(BaseModel):
    """The next posting to label, with the labelling progress."""

    posting: JobDrawer
    progress: LabelProgressOut


class WatchBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    watched: StrictBool


class WatchResult(BaseModel):
    watched: bool


class LabelBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    verdict: Literal["fit", "unfit", "unclear"]
    role_family: RoleFamily
    min_years: Annotated[int, Field(strict=True, ge=0)] | None = None


class SkipBody(BaseModel):
    model_config = ConfigDict(extra="ignore")


class CompanyRow(BaseModel):
    id: int
    name: str
    name_he: str | None
    domain: str | None
    size: str | None
    category: str | None
    has_logo: bool
    boards: int
    open_israel_postings: int
    watched: bool


class CompanySort(StrEnum):
    NAME = "name"
    ROLES = "roles"


class CompaniesPage(BaseModel):
    items: list[CompanyRow]
    next_cursor: str | None


class Dashboard(BaseModel):
    companies: int
    approved_boards: int
    open_israel_postings: int
    new_today: int
    fit_today: int
    new_this_week: int
    fit_open: int
    as_of: Moment


class Health(BaseModel):
    status: Literal["ok"]


class ValueCount(BaseModel):
    value: str
    count: int


class CompanyCoverage(BaseModel):
    """Every company is in exactly one part: they sum to the total."""

    board: int
    careers_only: int
    none: int


class CompaniesSummary(BaseModel):
    total: int
    coverage: CompanyCoverage
    sizes: list[ValueCount]
    categories: list[ValueCount]
    changed_last_7_days: int


class CompanyBoardOut(BaseModel):
    """A hiring-system board of a company (never its private details)."""

    id: int
    ats: str
    token: str
    status: str
    tier: str
    found_by: str
    match_score: float | None
    last_polled_at: Moment | None
    last_error: str | None


class CompanyChangeOut(BaseModel):
    field: str
    old_value: str | None
    new_value: str | None
    source: str
    at: Moment


class CompanyDetail(BaseModel):
    id: int
    name: str
    name_he: str | None
    legal_name_he: str | None
    domain: str | None
    careers_url: str | None
    size: str | None
    category: str | None
    company_number: str | None
    watched: bool
    has_logo: bool
    first_seen_at: Moment
    updated_at: Moment
    open_israel_postings: int
    boards: list[CompanyBoardOut]
    changes: list[CompanyChangeOut]


class SourceOut(BaseModel):
    """One hiring system (or the company dataset). Run counts cover the last 7 days."""

    key: str
    boards: dict[str, int]
    postings_open: int
    postings_israel: int
    runs: int
    failures: int
    last_run_at: Moment | None
    last_ok_at: Moment | None
    last_error: str | None
    items_new: int


class RunOut(BaseModel):
    id: int
    source: str
    company_name: str | None
    status: str
    http_status: int | None
    items_new: int
    started_at: Moment
    duration_ms: int | None
    error: str | None


class TopicCount(BaseModel):
    topic: str
    waiting: int
    sent: int


class Sources(BaseModel):
    sources: list[SourceOut]
    recent_runs: list[RunOut]
    events: list[TopicCount]


class ReviewBoard(BaseModel):
    id: int
    company_id: int
    company_name: str
    company_domain: str | None
    has_logo: bool
    ats: str
    token: str
    board_url: str | None
    match_score: float | None
    found_by: str
    last_error: str | None


class ReviewBoards(BaseModel):
    items: list[ReviewBoard]
    total: int


class BoardDecisionBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    decision: Literal["approve", "reject"]


class BoardDecision(BaseModel):
    id: int
    status: str


class TopCompany(BaseModel):
    id: int
    name: str
    has_logo: bool
    count: int


class DayCount(BaseModel):
    date: Day
    count: int


class Funnel(BaseModel):
    """Open Israeli postings, then those in software families, then the fits among them."""

    open: int
    software: int
    matches: int


class DashboardCharts(BaseModel):
    """Open Israeli postings counted by family, the funnel and the top companies.

    ``published`` has one entry per Israel day, by publish date.
    """

    role_family: list[ValueCount]
    funnel: Funnel
    top_companies: list[TopCompany]
    published: list[DayCount]


class SimilarJob(BaseModel):
    id: int
    title: str
    company_name: str
    company_id: int
    has_logo: bool
    score: int


class ModelInsight(BaseModel):
    """A written assessment of one posting by a language model, read from a local file."""

    model_config = ConfigDict(extra="ignore")

    model: str
    verdict: str
    summary: str
    quotes: list[str] = []
    strengths: list[str] = []
    gaps: list[str] = []


class JobInsights(BaseModel):
    similar: list[SimilarJob]
    model: ModelInsight | None


Stage = Literal["saved", "contacted", "applied", "interview", "offer"]


class PipelinePosting(BaseModel):
    id: int
    title: str
    company_id: int | None
    company_name: str | None
    has_logo: bool
    url: str


class PipelineContact(BaseModel):
    role: str | None
    name: str | None


class PipelineCard(BaseModel):
    id: str
    stage: Stage
    posting: PipelinePosting
    contact: PipelineContact | None
    draft: str | None
    updated_at: Moment | None
    note: str | None


class PipelineQuota(BaseModel):
    used: int
    limit: int


class Pipeline(BaseModel):
    cards: list[PipelineCard]
    quota: PipelineQuota


class ProfileOut(BaseModel):
    """What the user is looking for, and whether that is the built-in default."""

    target_families: list[str]
    seniority: list[str]
    min_years: int
    max_years: int | None
    is_default: bool
