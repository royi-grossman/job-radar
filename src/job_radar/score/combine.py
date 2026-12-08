"""Combine the factor functions into one explainable breakdown."""

from datetime import datetime

from job_radar.score.factors import (
    cv_match_points,
    employer_type_points,
    open_outreach_points,
    verdict_points,
    warm_path_points,
)
from job_radar.score.models import (
    DEFAULT_WEIGHTS,
    ScoreBreakdown,
    ScoreInput,
    ScoreWeights,
    round_points,
)
from job_radar.score.time_factors import freshness_points, funding_points


def score(inp: ScoreInput, now: datetime, w: ScoreWeights = DEFAULT_WEIGHTS) -> ScoreBreakdown:
    """All seven factors in Factor order, plus their total."""
    factors = (
        verdict_points(inp.verdict, w),
        freshness_points(inp.freshness_date, now, w),
        cv_match_points(inp.cv_similarity, w),
        employer_type_points(inp.employer_type, w),
        warm_path_points(inp.has_warm_path, w),
        funding_points(inp.latest_funding_at, now, w),
        open_outreach_points(inp.has_open_outreach, w),
    )
    return ScoreBreakdown(total=round_points(sum(f.points for f in factors)), factors=factors)
