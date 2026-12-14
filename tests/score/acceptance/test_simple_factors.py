import math

import pytest

from job_radar.classify.api import Verdict
from job_radar.score.api import (
    DEFAULT_WEIGHTS,
    EmployerType,
    Factor,
    ScoreWeights,
    cv_match_points,
    employer_type_points,
    open_outreach_points,
    verdict_points,
    warm_path_points,
)

# Verdict -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("verdict", "points", "reason"),
    [
        (Verdict.FIT, 40, "fits your profile"),
        (Verdict.UNKNOWN, 15, "fit unknown"),
        (Verdict.UNFIT, 0, "does not fit your profile"),
    ],
)
def test_verdict_points_and_reason(verdict: Verdict, points: float, reason: str) -> None:
    result = verdict_points(verdict, DEFAULT_WEIGHTS)
    assert result.factor is Factor.VERDICT
    assert result.points == points
    assert result.reason == reason


def test_verdict_follows_custom_weights() -> None:
    weights = ScoreWeights(verdict_fit=50, verdict_unknown=5, verdict_unfit=1)
    assert verdict_points(Verdict.FIT, weights).points == 50
    assert verdict_points(Verdict.UNKNOWN, weights).points == 5
    assert verdict_points(Verdict.UNFIT, weights).points == 1


# CV match ------------------------------------------------------------------


def test_cv_match_missing_gives_nothing() -> None:
    result = cv_match_points(None, DEFAULT_WEIGHTS)
    assert result.factor is Factor.CV_MATCH
    assert result.points == 0
    assert result.reason == "no CV match yet"


def test_cv_match_nan_is_treated_as_missing() -> None:
    result = cv_match_points(math.nan, DEFAULT_WEIGHTS)
    assert result.points == 0
    assert result.reason == "no CV match yet"


def test_cv_match_at_floor_gives_zero() -> None:
    result = cv_match_points(0.83, DEFAULT_WEIGHTS)
    assert result.points == 0
    assert result.reason == "CV similarity 0.83"


def test_cv_match_below_floor_gives_zero() -> None:
    assert cv_match_points(0.3, DEFAULT_WEIGHTS).points == 0


def test_cv_match_negative_similarity_gives_zero() -> None:
    assert cv_match_points(-0.4, DEFAULT_WEIGHTS).points == 0


def test_cv_match_midway_between_floor_and_ceiling() -> None:
    result = cv_match_points(0.865, DEFAULT_WEIGHTS)
    assert result.points == pytest.approx(7.5)
    assert result.reason == "CV similarity 0.86"


def test_cv_match_at_ceiling_gives_full_points() -> None:
    result = cv_match_points(0.9, DEFAULT_WEIGHTS)
    assert result.points == 15
    assert result.reason == "CV similarity 0.90"


def test_cv_match_above_ceiling_is_clamped() -> None:
    assert cv_match_points(0.97, DEFAULT_WEIGHTS).points == 15
    assert cv_match_points(1.0, DEFAULT_WEIGHTS).points == 15


def test_cv_match_reason_shows_two_decimals() -> None:
    assert cv_match_points(0.78, DEFAULT_WEIGHTS).reason == "CV similarity 0.78"


def test_cv_match_points_are_rounded_to_two_decimals() -> None:
    # (0.7333 - 0.5) / 0.4 * 15 = 8.74875
    assert cv_match_points(0.7333, ScoreWeights(cv_floor=0.5, cv_ceiling=0.9)).points == 8.75


def test_cv_match_follows_custom_weights() -> None:
    weights = ScoreWeights(cv_max=20, cv_floor=0.2, cv_ceiling=0.6)
    assert cv_match_points(0.2, weights).points == 0
    assert cv_match_points(0.4, weights).points == pytest.approx(10)
    assert cv_match_points(0.6, weights).points == 20


# Employer type -------------------------------------------------------------


@pytest.mark.parametrize(
    ("employer_type", "points"),
    [
        (EmployerType.LARGE, 10),
        (EmployerType.MID_SIZE, 7),
        (EmployerType.SERVICE, 7),
        (EmployerType.NON_TECH, 5),
        (EmployerType.GROWING_STARTUP, 3),
        (EmployerType.VERY_SMALL_STARTUP, 2),
    ],
)
def test_employer_type_default_points(employer_type: EmployerType, points: float) -> None:
    result = employer_type_points(employer_type, DEFAULT_WEIGHTS)
    assert result.factor is Factor.EMPLOYER_TYPE
    assert result.points == points


@pytest.mark.parametrize(
    ("employer_type", "words"),
    [
        (EmployerType.LARGE, "large"),
        (EmployerType.MID_SIZE, "mid size"),
        (EmployerType.SERVICE, "service"),
        (EmployerType.NON_TECH, "non tech"),
        (EmployerType.GROWING_STARTUP, "growing startup"),
        (EmployerType.VERY_SMALL_STARTUP, "very small startup"),
    ],
)
def test_employer_type_reason_names_the_type_in_words(
    employer_type: EmployerType, words: str
) -> None:
    reason = employer_type_points(employer_type, DEFAULT_WEIGHTS).reason.lower()
    assert "_" not in reason
    assert words in reason.replace("-", " ")


def test_employer_type_unknown_gives_nothing() -> None:
    result = employer_type_points(None, DEFAULT_WEIGHTS)
    assert result.points == 0
    assert result.reason == "employer type unknown"


def test_employer_type_follows_custom_weights() -> None:
    weights = ScoreWeights.from_mapping({"employer_type": {"large": 4.5}})
    assert employer_type_points(EmployerType.LARGE, weights).points == 4.5
    assert employer_type_points(EmployerType.MID_SIZE, weights).points == 7


# Warm path -----------------------------------------------------------------


def test_warm_path_present() -> None:
    result = warm_path_points(True, DEFAULT_WEIGHTS)
    assert result.factor is Factor.WARM_PATH
    assert result.points == 20
    assert result.reason == "you have a warm path"


def test_warm_path_absent() -> None:
    result = warm_path_points(False, DEFAULT_WEIGHTS)
    assert result.points == 0
    assert result.reason == "no warm path"


def test_warm_path_follows_custom_weights() -> None:
    assert warm_path_points(True, ScoreWeights(warm_path=12)).points == 12


# Open outreach -------------------------------------------------------------


def test_open_outreach_present_is_a_penalty() -> None:
    result = open_outreach_points(True, DEFAULT_WEIGHTS)
    assert result.factor is Factor.OPEN_OUTREACH
    assert result.points == -30
    assert result.reason == "you already have an open outreach at this company"


def test_open_outreach_absent() -> None:
    result = open_outreach_points(False, DEFAULT_WEIGHTS)
    assert result.points == 0
    assert result.reason == "no open outreach"


def test_open_outreach_follows_custom_weights() -> None:
    assert open_outreach_points(True, ScoreWeights(open_outreach=-5)).points == -5
