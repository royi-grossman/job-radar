"""What the tools return. Titles, names and facts only, never a posting's description."""

from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SortBy(StrEnum):
    SCORE = "score"
    DATE = "date"


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


class PostingOut(_Out):
    id: int
    title: str
    company: str | None
    role_family: str
    verdict: str
    score: int
    opened_on: date = Field(description="Day the posting opened, in Israel time.")
    date_basis: Literal["published", "first_seen"] = Field(
        description="'published' when the employer gave a publish date, else 'first_seen' "
        "(the day this radar first saw it)."
    )
    hiring_system: str | None
    url: str | None


class SearchResult(_Out):
    total: int = Field(description="How many open Israel postings match the filters.")
    returned: int
    postings: list[PostingOut]


class BoardOut(_Out):
    hiring_system: str
    status: str


class CompanyOut(_Out):
    id: int
    name: str
    domain: str | None
    sector: str | None
    boards: list[BoardOut]
    open_roles_in_israel: int
    roles: list[PostingOut] = Field(description="Up to 10 of the open roles, best score first.")


class CandidateOut(_Out):
    id: int
    name: str
    domain: str | None


class CompanyResult(_Out):
    status: Literal["found", "ambiguous", "not_found"]
    company: CompanyOut | None = None
    candidates: list[CandidateOut] = Field(default_factory=list)
    message: str


class SystemHealth(_Out):
    hiring_system: str
    boards: int
    healthy: int
    failing: int
    last_successful_poll: datetime | None


class FailingBoard(_Out):
    board_id: int
    company: str
    hiring_system: str
    status: str
    consecutive_failures: int
    last_polled_at: datetime | None


class SourceHealth(_Out):
    systems: list[SystemHealth]
    failing_boards: list[FailingBoard] = Field(description="At most 20, the longest failing first.")
    failing_total: int
