from datetime import timedelta

import pytest

from job_radar.classify.api import Verdict
from job_radar.score.api import (
    DEFAULT_WEIGHTS,
    EmployerType,
    Factor,
    ScoreBreakdown,
    ScoreWeights,
    score,
)

from .support import NAIVE_NOW, NOW, days_ago, make_input

FACTOR_ORDER = [
    Factor.VERDICT,
    Factor.FRESHNESS,
    Factor.CV_MATCH,
    Factor.EMPLOYER_TYPE,
    Factor.WARM_PATH,
    Factor.FUNDING,
    Factor.OPEN_OUTREACH,
]


def by_factor(breakdown: ScoreBreakdown) -> dict[Factor, float]:
    return {item.factor: item.points for item in breakdown.factors}


def test_best_case_posting_adds_every_factor() -> None:
    inp = make_input(
        verdict=Verdict.FIT,
        freshness_date=NOW,
        cv_similarity=0.9,
        employer_type=EmployerType.LARGE,
        has_warm_path=True,
        latest_funding_at=days_ago(30),
        has_open_outreach=False,
    )
    breakdown = score(inp, NOW)
    assert breakdown.total == pytest.approx(135)
    assert by_factor(breakdown) == {
        Factor.VERDICT: 40,
        Factor.FRESHNESS: 25,
        Factor.CV_MATCH: 15,
        Factor.EMPLOYER_TYPE: 10,
        Factor.WARM_PATH: 20,
        Factor.FUNDING: 25,
        Factor.OPEN_OUTREACH: 0,
    }


def test_worst_case_posting_is_only_the_outreach_penalty() -> None:
    inp = make_input(
        verdict=Verdict.UNFIT,
        freshness_date=days_ago(10),
        cv_similarity=None,
        employer_type=None,
        has_warm_path=False,
        latest_funding_at=None,
        has_open_outreach=True,
    )
    breakdown = score(inp, NOW)
    assert breakdown.total == pytest.approx(-30)
    assert by_factor(breakdown) == {
        Factor.VERDICT: 0,
        Factor.FRESHNESS: 0,
        Factor.CV_MATCH: 0,
        Factor.EMPLOYER_TYPE: 0,
        Factor.WARM_PATH: 0,
        Factor.FUNDING: 0,
        Factor.OPEN_OUTREACH: -30,
    }


def test_breakdown_always_lists_all_factors_in_declaration_order() -> None:
    breakdown = score(make_input(), NOW)
    assert [item.factor for item in breakdown.factors] == FACTOR_ORDER
    assert isinstance(breakdown.factors, tuple)


def test_factor_declaration_order_matches_the_listed_order() -> None:
    assert list(Factor) == FACTOR_ORDER


def test_zero_point_factors_still_carry_a_reason() -> None:
    breakdown = score(make_input(), NOW)
    assert all(item.reason for item in breakdown.factors)
    reasons = {item.factor: item.reason for item in breakdown.factors}
    assert reasons[Factor.FRESHNESS] == "age unknown"
    assert reasons[Factor.CV_MATCH] == "no CV match yet"
    assert reasons[Factor.EMPLOYER_TYPE] == "employer type unknown"
    assert reasons[Factor.FUNDING] == "no recent funding"


WIDE_CV_BAND = ScoreWeights(cv_floor=0.5, cv_ceiling=0.9)


def test_total_is_the_sum_of_rounded_factor_points() -> None:
    inp = make_input(
        verdict=Verdict.UNKNOWN,
        freshness_date=days_ago(1),  # 21.428... -> 21.43
        cv_similarity=0.7333,  # 8.74875 -> 8.75
        employer_type=EmployerType.GROWING_STARTUP,
        has_warm_path=True,
        latest_funding_at=days_ago(100),  # 25 * 80/90 = 22.222... -> 22.22
    )
    breakdown = score(inp, NOW, WIDE_CV_BAND)
    points = by_factor(breakdown)
    assert points[Factor.FRESHNESS] == 21.43
    assert points[Factor.CV_MATCH] == 8.75
    assert points[Factor.FUNDING] == 22.22
    assert breakdown.total == round(sum(item.points for item in breakdown.factors), 2)
    assert breakdown.total == pytest.approx(15 + 21.43 + 8.75 + 3 + 20 + 22.22)


def test_every_factor_is_rounded_to_two_decimals() -> None:
    inp = make_input(
        freshness_date=days_ago(2.345),
        cv_similarity=0.6171,
        latest_funding_at=days_ago(117.3),
    )
    breakdown = score(inp, NOW)
    for item in breakdown.factors:
        assert item.points == round(item.points, 2)
    assert breakdown.total == round(breakdown.total, 2)


def test_documented_time_and_similarity_examples_inside_a_breakdown() -> None:
    inp = make_input(
        freshness_date=days_ago(3.5),
        cv_similarity=0.7,
        latest_funding_at=days_ago(135),
    )
    points = by_factor(score(inp, NOW, WIDE_CV_BAND))
    assert points[Factor.FRESHNESS] == pytest.approx(12.5)
    assert points[Factor.CV_MATCH] == pytest.approx(7.5)
    assert points[Factor.FUNDING] == pytest.approx(12.5)


def test_custom_weights_change_the_breakdown() -> None:
    weights = ScoreWeights(verdict_fit=1, warm_path=2, open_outreach=-3)
    inp = make_input(verdict=Verdict.FIT, has_warm_path=True, has_open_outreach=True)
    breakdown = score(inp, NOW, weights)
    assert breakdown.total == pytest.approx(0)
    assert by_factor(breakdown)[Factor.OPEN_OUTREACH] == -3


def test_default_weights_are_used_when_none_are_given() -> None:
    inp = make_input(verdict=Verdict.FIT, has_warm_path=True)
    assert score(inp, NOW) == score(inp, NOW, DEFAULT_WEIGHTS)


def test_same_inputs_give_the_same_breakdown() -> None:
    inp = make_input(verdict=Verdict.FIT, freshness_date=days_ago(2), cv_similarity=0.8)
    assert score(inp, NOW) == score(inp, NOW)


def test_now_moves_time_based_factors_only() -> None:
    inp = make_input(
        verdict=Verdict.FIT, freshness_date=NOW, latest_funding_at=NOW, has_warm_path=True
    )
    later = score(inp, NOW + timedelta(days=200))
    points = by_factor(later)
    assert points[Factor.FRESHNESS] == 0
    assert points[Factor.FUNDING] == 0
    assert points[Factor.VERDICT] == 40
    assert points[Factor.WARM_PATH] == 20


def test_score_rejects_naive_now() -> None:
    with pytest.raises(ValueError):
        score(make_input(), NAIVE_NOW)


def test_score_rejects_naive_freshness_date() -> None:
    with pytest.raises(ValueError):
        score(make_input(freshness_date=NAIVE_NOW), NOW)


def test_score_rejects_naive_funding_date() -> None:
    with pytest.raises(ValueError):
        score(make_input(latest_funding_at=NAIVE_NOW), NOW)


def test_score_input_and_results_are_immutable() -> None:
    inp = make_input()
    breakdown = score(inp, NOW)
    with pytest.raises(AttributeError):
        inp.has_warm_path = True  # type: ignore[misc]
    with pytest.raises(AttributeError):
        breakdown.total = 1  # type: ignore[misc]
    with pytest.raises(AttributeError):
        breakdown.factors[0].points = 1  # type: ignore[misc]
