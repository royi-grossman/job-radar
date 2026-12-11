"""Request and response models. Their OpenAPI schema is what the web UI generates types from.

Field names are stable and snake_case; change one and the committed schema file must change too.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool

from job_radar.classify.api import RoleFamily


def _to_utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC)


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
    boards: int
    open_israel_postings: int
    watched: bool


class CompaniesPage(BaseModel):
    items: list[CompanyRow]
    next_cursor: str | None


class Dashboard(BaseModel):
    companies: int
    approved_boards: int
    open_israel_postings: int
    new_today: int
    fit_today: int
    as_of: Moment


class Health(BaseModel):
    status: Literal["ok"]
