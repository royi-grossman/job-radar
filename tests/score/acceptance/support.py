"""Shared builders for the score acceptance tests."""

from datetime import UTC, datetime, timedelta

from job_radar.classify.api import Verdict
from job_radar.score.api import EmployerType, ScoreInput

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=UTC)
NAIVE_NOW = datetime(2026, 6, 10, 12, 0)


def days_ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def make_input(
    *,
    verdict: Verdict = Verdict.UNFIT,
    freshness_date: datetime | None = None,
    cv_similarity: float | None = None,
    employer_type: EmployerType | None = None,
    has_warm_path: bool = False,
    latest_funding_at: datetime | None = None,
    has_open_outreach: bool = False,
) -> ScoreInput:
    return ScoreInput(
        verdict=verdict,
        freshness_date=freshness_date,
        cv_similarity=cv_similarity,
        employer_type=employer_type,
        has_warm_path=has_warm_path,
        latest_funding_at=latest_funding_at,
        has_open_outreach=has_open_outreach,
    )
