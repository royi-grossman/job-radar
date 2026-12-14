import math
from dataclasses import FrozenInstanceError, fields
from typing import Any

import pytest

from job_radar.score.api import (
    DEFAULT_WEIGHTS,
    EmployerType,
    Factor,
    ScoreWeights,
)

DEFAULT_EMPLOYER_POINTS = {
    EmployerType.LARGE: 10,
    EmployerType.MID_SIZE: 7,
    EmployerType.SERVICE: 7,
    EmployerType.NON_TECH: 5,
    EmployerType.GROWING_STARTUP: 3,
    EmployerType.VERY_SMALL_STARTUP: 2,
}


def test_default_weights_match_the_documented_values() -> None:
    w = DEFAULT_WEIGHTS
    assert w.verdict_fit == 40
    assert w.verdict_unknown == 15
    assert w.verdict_unfit == 0
    assert w.freshness_max == 25
    assert w.freshness_days == 7
    assert w.cv_max == 15
    assert w.cv_floor == 0.83
    assert w.cv_ceiling == 0.9
    assert w.warm_path == 20
    assert w.funding_max == 25
    assert w.funding_full_days == 90
    assert w.funding_zero_days == 180
    assert w.open_outreach == -30
    assert dict(w.employer_type) == DEFAULT_EMPLOYER_POINTS


def test_a_plain_constructor_call_equals_the_defaults() -> None:
    assert ScoreWeights() == DEFAULT_WEIGHTS


def test_factor_and_employer_type_values_are_lower_snake_case() -> None:
    assert Factor.CV_MATCH.value == "cv_match"
    assert Factor.WARM_PATH.value == "warm_path"
    assert Factor.OPEN_OUTREACH.value == "open_outreach"
    assert Factor.VERDICT.value == "verdict"
    assert all(item.value == item.value.lower() for item in EmployerType)


def test_weights_cannot_be_reassigned() -> None:
    with pytest.raises(FrozenInstanceError):
        DEFAULT_WEIGHTS.warm_path = 99  # type: ignore[misc]


def test_employer_type_mapping_is_read_only() -> None:
    weights = ScoreWeights()
    with pytest.raises(TypeError):
        weights.employer_type[EmployerType.LARGE] = 99  # type: ignore[index]
    with pytest.raises(TypeError):
        del weights.employer_type[EmployerType.LARGE]  # type: ignore[attr-defined]
    assert weights.employer_type[EmployerType.LARGE] == 10


def test_employer_type_mapping_is_read_only_after_from_mapping() -> None:
    weights = ScoreWeights.from_mapping({"employer_type": {"large": 4}})
    with pytest.raises(TypeError):
        weights.employer_type[EmployerType.LARGE] = 99  # type: ignore[index]


def test_changing_the_source_mapping_later_does_not_change_the_weights() -> None:
    source = {"large": 4}
    weights = ScoreWeights.from_mapping({"employer_type": source})
    source["large"] = 99
    assert weights.employer_type[EmployerType.LARGE] == 4


# from_mapping --------------------------------------------------------------


def test_from_mapping_empty_gives_the_defaults() -> None:
    assert ScoreWeights.from_mapping({}) == DEFAULT_WEIGHTS


def test_from_mapping_overrides_named_fields_and_keeps_the_rest() -> None:
    weights = ScoreWeights.from_mapping({"verdict_fit": 50, "cv_floor": 0.6})
    assert weights.verdict_fit == 50
    assert weights.cv_floor == 0.6
    assert weights.verdict_unknown == 15
    assert weights.cv_ceiling == 0.9


def test_from_mapping_accepts_every_field_name_with_its_default_value() -> None:
    data = {
        f.name: getattr(DEFAULT_WEIGHTS, f.name)
        for f in fields(ScoreWeights)
        if f.name != "employer_type"
    }
    assert ScoreWeights.from_mapping(data) == DEFAULT_WEIGHTS


def test_from_mapping_accepts_integers_and_floats() -> None:
    weights = ScoreWeights.from_mapping({"warm_path": 12, "freshness_max": 12.5})
    assert weights.warm_path == 12
    assert weights.freshness_max == 12.5


def test_from_mapping_employer_type_overrides_some_and_keeps_the_rest() -> None:
    weights = ScoreWeights.from_mapping({"employer_type": {"large": 1, "service": 2.5}})
    assert weights.employer_type[EmployerType.LARGE] == 1
    assert weights.employer_type[EmployerType.SERVICE] == 2.5
    assert weights.employer_type[EmployerType.MID_SIZE] == 7
    assert len(weights.employer_type) == len(EmployerType)


@pytest.mark.parametrize("spelling", ["LARGE", "Large", "large"])
def test_from_mapping_employer_type_names_are_case_insensitive(spelling: str) -> None:
    weights = ScoreWeights.from_mapping({"employer_type": {spelling: 4}})
    assert weights.employer_type[EmployerType.LARGE] == 4


def test_from_mapping_rejects_unknown_key() -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"warm_pathh": 3})


def test_from_mapping_rejects_unknown_key_next_to_valid_ones() -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"warm_path": 3, "bonus": 1})


def test_from_mapping_rejects_unknown_employer_type() -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"employer_type": {"huge": 3}})


@pytest.mark.parametrize("bad", [True, False, "5", None, [5], math.nan, math.inf, -math.inf])
def test_from_mapping_rejects_non_finite_or_non_numeric_values(bad: object) -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"warm_path": bad})


@pytest.mark.parametrize("bad", [True, "5", None, math.nan, math.inf])
def test_from_mapping_rejects_bad_employer_type_values(bad: object) -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"employer_type": {"large": bad}})


def test_from_mapping_rejects_employer_type_that_is_not_a_mapping() -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"employer_type": 5})


def test_from_mapping_runs_the_same_validation_as_the_constructor() -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"freshness_days": 0})
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"open_outreach": 5})


# Validation ----------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"freshness_days": 0},
        {"freshness_days": -1},
        {"cv_floor": -0.1},
        {"cv_floor": 0.9},
        {"cv_floor": 0.95},
        {"cv_ceiling": 0.5},
        {"cv_ceiling": 1.1},
        {"funding_full_days": -1},
        {"funding_full_days": 180},
        {"funding_full_days": 200},
        {"funding_zero_days": 90},
        {"open_outreach": 0.1},
        {"verdict_fit": -1},
        {"verdict_unknown": -1},
        {"verdict_unfit": -1},
        {"freshness_max": -1},
        {"cv_max": -1},
        {"warm_path": -1},
        {"funding_max": -1},
    ],
)
def test_constructor_rejects_invalid_weights(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        ScoreWeights(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"cv_floor": 0, "cv_ceiling": 1},
        {"funding_full_days": 0},
        {"open_outreach": 0},
        {"verdict_fit": 0, "verdict_unknown": 0, "verdict_unfit": 0},
        {"freshness_days": 0.5},
        {"warm_path": 0, "funding_max": 0, "freshness_max": 0, "cv_max": 0},
    ],
)
def test_constructor_accepts_boundary_weights(kwargs: dict[str, Any]) -> None:
    ScoreWeights(**kwargs)


def test_negative_employer_type_points_are_rejected() -> None:
    with pytest.raises(ValueError):
        ScoreWeights.from_mapping({"employer_type": {"large": -1}})
