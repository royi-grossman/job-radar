from datetime import UTC, datetime, timedelta

import pytest

from job_radar.classify.api import Verdict
from job_radar.score.api import (
    EmployerType,
    Factor,
    ScoreInput,
    ScoreWeights,
    score,
)

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=UTC)


def test_best_case_sums_every_factor() -> None:
    inp = ScoreInput(
        verdict=Verdict.FIT,
        freshness_date=NOW,
        cv_similarity=0.9,
        employer_type=EmployerType.LARGE,
        has_warm_path=True,
        latest_funding_at=NOW - timedelta(days=30),
        has_open_outreach=False,
    )
    assert score(inp, NOW).total == 135


def test_worst_case_is_only_the_outreach_penalty() -> None:
    inp = ScoreInput(
        verdict=Verdict.UNFIT,
        freshness_date=NOW - timedelta(days=10),
        cv_similarity=None,
        employer_type=None,
        has_warm_path=False,
        latest_funding_at=None,
        has_open_outreach=True,
    )
    assert score(inp, NOW).total == -30


@pytest.mark.parametrize("verdict", list(Verdict))
def test_breakdown_lists_all_factors_in_order_and_total_matches(verdict: Verdict) -> None:
    inp = ScoreInput(verdict, NOW - timedelta(days=1), 0.7, None, False, None, False)
    result = score(inp, NOW)
    assert [f.factor for f in result.factors] == list(Factor)
    assert result.total == round(sum(f.points for f in result.factors), 2)


def test_custom_weights_are_used() -> None:
    inp = ScoreInput(Verdict.FIT, None, None, None, True, None, False)
    w = ScoreWeights(verdict_fit=1, warm_path=2)
    assert score(inp, NOW, w).total == 3
