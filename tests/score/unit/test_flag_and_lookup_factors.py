import math

import pytest

from job_radar.classify.api import Verdict
from job_radar.score.api import DEFAULT_WEIGHTS, EmployerType, Factor
from job_radar.score.factors import (
    cv_match_points,
    employer_type_points,
    open_outreach_points,
    verdict_points,
    warm_path_points,
)

W = DEFAULT_WEIGHTS


@pytest.mark.parametrize(
    ("verdict", "points", "reason"),
    [
        (Verdict.FIT, 40, "fits your profile"),
        (Verdict.UNKNOWN, 15, "fit unknown"),
        (Verdict.UNFIT, 0, "does not fit your profile"),
    ],
)
def test_verdict_points(verdict: Verdict, points: float, reason: str) -> None:
    s = verdict_points(verdict, W)
    assert (s.factor, s.points, s.reason) == (Factor.VERDICT, points, reason)


@pytest.mark.parametrize(
    ("similarity", "points"),
    [
        (0.9, 15),
        (0.95, 15),
        (0.865, 7.5),
        (0.83, 0),
        (0.2, 0),
        (-1.0, 0),
    ],
)
def test_cv_points_are_linear_and_clamped(similarity: float, points: float) -> None:
    assert cv_match_points(similarity, W).points == points


@pytest.mark.parametrize("similarity", [None, math.nan])
def test_cv_missing_or_nan_means_no_match_yet(similarity: float | None) -> None:
    s = cv_match_points(similarity, W)
    assert (s.points, s.reason) == (0, "no CV match yet")


def test_cv_reason_shows_similarity() -> None:
    assert cv_match_points(0.784, W).reason == "CV similarity 0.78"


def test_employer_type_points_and_words() -> None:
    s = employer_type_points(EmployerType.GROWING_STARTUP, W)
    assert (s.points, s.reason) == (3, "growing startup")
    assert employer_type_points(EmployerType.LARGE, W).points == 10


def test_employer_type_unknown() -> None:
    s = employer_type_points(None, W)
    assert (s.points, s.reason) == (0, "employer type unknown")


def test_warm_path() -> None:
    assert warm_path_points(True, W).points == 20
    assert warm_path_points(False, W).reason == "no warm path"


def test_open_outreach_is_negative() -> None:
    s = open_outreach_points(True, W)
    assert s.points == -30
    assert open_outreach_points(False, W).points == 0
