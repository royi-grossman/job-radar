import functools
import math
from datetime import UTC, datetime, timedelta

import pytest

from job_radar.classify.api import Verdict
from job_radar.score.api import (
    DEFAULT_WEIGHTS,
    EmployerType,
    ScoreInput,
    ScoreWeights,
    cv_match_points,
    freshness_points,
    funding_points,
    score,
    verdict_points,
    warm_path_points,
)

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=UTC)
W = DEFAULT_WEIGHTS


def test_weights_are_hashable() -> None:
    assert hash(ScoreWeights()) == hash(ScoreWeights())
    assert len({ScoreWeights(), ScoreWeights(), ScoreWeights(warm_path=1)}) == 2

    @functools.cache
    def pick(w: ScoreWeights) -> float:
        return w.warm_path

    assert pick(ScoreWeights()) == 20


@pytest.mark.parametrize("data", [{1: 2, "a": 1}, [("warm_path", 1)], None, "x"])
def test_from_mapping_bad_container_or_keys_is_value_error(data: object) -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping(data)  # type: ignore[arg-type]


def test_from_mapping_huge_integer_is_value_error() -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"cv_max": 10**400})


def test_duplicate_employer_names_differing_in_case_are_rejected() -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"employer_type": {"LARGE": 1, "large": 2}})


def test_reason_follows_rounded_points() -> None:
    funding = funding_points(NOW - timedelta(days=179.99999), NOW, W)
    assert (funding.points, funding.reason) == (0.0, "no recent funding")
    fresh = freshness_points(NOW - timedelta(days=6.99999), NOW, W)
    assert (fresh.points, fresh.reason) == (0.0, "older than 7 days")


def test_points_are_always_floats() -> None:
    inp = ScoreInput(Verdict.FIT, NOW, 0.9, EmployerType.LARGE, True, NOW, False)
    result = score(inp, NOW)
    assert all(type(f.points) is float for f in result.factors)
    assert type(result.total) is float
    assert type(verdict_points(Verdict.FIT, W).points) is float
    assert type(warm_path_points(True, W).points) is float


def test_negative_zero_is_normalised() -> None:
    w = ScoreWeights(open_outreach=-0.0)
    result = score(ScoreInput(Verdict.UNFIT, None, None, None, False, None, True), NOW, w)
    assert math.copysign(1, result.total) == 1
    assert all(math.copysign(1, f.points) == 1 for f in result.factors)


@pytest.mark.parametrize("similarity", [math.inf, -math.inf])
def test_infinite_similarity_means_no_cv_match(similarity: float) -> None:
    s = cv_match_points(similarity, W)
    assert (s.points, s.reason) == (0.0, "no CV match yet")
