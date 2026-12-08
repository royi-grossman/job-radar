from datetime import datetime

import pytest

from job_radar.classify.api import Verdict
from job_radar.score.api import (
    DEFAULT_WEIGHTS,
    EmployerType,
    Factor,
    ScoreInput,
    ScoreWeights,
)


def test_factor_values_are_lower_snake_case() -> None:
    assert Factor.CV_MATCH.value == "cv_match"
    assert next(iter(Factor)) is Factor.VERDICT
    assert len(Factor) == 7


def test_defaults_match_documented_points() -> None:
    w = DEFAULT_WEIGHTS
    assert (w.verdict_fit, w.verdict_unknown, w.verdict_unfit) == (40, 15, 0)
    assert w.employer_type[EmployerType.LARGE] == 10
    assert w.employer_type[EmployerType.VERY_SMALL_STARTUP] == 2
    assert w.open_outreach == -30


def test_from_mapping_empty_gives_defaults() -> None:
    assert ScoreWeights.from_mapping({}) == DEFAULT_WEIGHTS


def test_from_mapping_overrides_and_keeps_other_defaults() -> None:
    w = ScoreWeights.from_mapping({"warm_path": 5, "employer_type": {"LARGE": 1}})
    assert w.warm_path == 5
    assert w.employer_type[EmployerType.LARGE] == 1
    assert w.employer_type[EmployerType.MID_SIZE] == 7


@pytest.mark.parametrize(
    "data",
    [
        {"nope": 1},
        {"warm_path": True},
        {"warm_path": "5"},
        {"warm_path": float("nan")},
        {"warm_path": float("inf")},
        {"warm_path": -1},
        {"open_outreach": 1},
        {"freshness_days": 0},
        {"cv_floor": 0.9, "cv_ceiling": 0.5},
        {"cv_ceiling": 1.5},
        {"funding_full_days": 200},
        {"employer_type": {"huge": 3}},
        {"employer_type": {"large": -1}},
        {"employer_type": [("large", 1)]},
    ],
)
def test_from_mapping_rejects_bad_input(data: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping(data)


def test_direct_construction_is_validated() -> None:
    with pytest.raises(ValueError):
        ScoreWeights(freshness_days=-1)


def test_employer_type_mapping_is_read_only() -> None:
    with pytest.raises(TypeError):
        DEFAULT_WEIGHTS.employer_type[EmployerType.LARGE] = 99  # type: ignore[index]


def test_naive_datetime_in_input_is_rejected() -> None:
    with pytest.raises(ValueError):
        ScoreInput(Verdict.FIT, datetime(2026, 6, 1), None, None, False, None, False)
