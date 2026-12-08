"""Plain values going into and coming out of the classifier."""

from dataclasses import dataclass
from enum import StrEnum


class RoleFamily(StrEnum):
    FULL_STACK = "full_stack"
    BACKEND = "backend"
    FRONTEND = "frontend"
    SOFTWARE_ENGINEER = "software_engineer"
    GENERIC = "generic"
    MOBILE = "mobile"
    QA = "qa"
    DEVOPS = "devops"
    ML = "ml"
    DATA = "data"
    EMBEDDED = "embedded"
    SECURITY = "security"
    PRODUCT = "product"
    DESIGN = "design"
    OTHER = "other"
    UNKNOWN = "unknown"


class Seniority(StrEnum):
    ENTRY = "entry"
    MID = "mid"
    SENIOR = "senior"
    UNKNOWN = "unknown"


class Method(StrEnum):
    RULES = "rules"
    LLM = "llm"
    NONE = "none"


class Verdict(StrEnum):
    FIT = "fit"
    UNKNOWN = "unknown"
    UNFIT = "unfit"


class Field(StrEnum):
    TITLE = "title"
    BODY = "body"


@dataclass(slots=True, frozen=True)
class PostingForClassify:
    title: str
    body_text: str


@dataclass(slots=True, frozen=True)
class NormalisedPosting:
    title: str
    body_text: str


@dataclass(slots=True, frozen=True)
class Evidence:
    """The text behind a fact; `text` is `normalised_field[start:end]` and never empty."""

    fact: str
    field: Field
    start: int
    end: int
    text: str


@dataclass(slots=True, frozen=True)
class Facts:
    role_family: RoleFamily
    min_years: int | None
    seniority: Seniority
    method: Method
    evidence: tuple[Evidence, ...]
    version: str

    @property
    def decided(self) -> bool:
        if self.role_family == RoleFamily.OTHER:
            return True  # non-technical titles never need a second opinion
        return self.role_family != RoleFamily.UNKNOWN and (
            self.seniority != Seniority.UNKNOWN or self.min_years is not None
        )
