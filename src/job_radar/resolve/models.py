"""Plain data shapes of the name matcher."""

from dataclasses import dataclass
from enum import StrEnum


class MatchOutcome(StrEnum):
    """What to do with a pair of names."""

    ACCEPT = "accept"
    REVIEW = "review"
    REJECT = "reject"


@dataclass(slots=True, frozen=True)
class NameMatch:
    """The score of two names and the outcome it leads to."""

    score: float
    outcome: MatchOutcome
    a_normalised: str
    b_normalised: str


@dataclass(slots=True, frozen=True)
class MatchThresholds:
    """Scores that accept or review a pair: 0 <= review_at < accept_at <= 100."""

    accept_at: float = 90
    review_at: float = 60

    def __post_init__(self) -> None:
        if not 0 <= self.review_at < self.accept_at <= 100:
            raise ValueError("thresholds must satisfy 0 <= review_at < accept_at <= 100")
