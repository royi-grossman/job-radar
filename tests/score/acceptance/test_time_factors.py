from datetime import timedelta

import pytest

from job_radar.score.api import (
    DEFAULT_WEIGHTS,
    Factor,
    ScoreWeights,
    freshness_points,
    funding_points,
)

from .support import NAIVE_NOW, NOW, days_ago

# Freshness -----------------------------------------------------------------


def test_freshness_unknown_age_gives_nothing() -> None:
    result = freshness_points(None, NOW, DEFAULT_WEIGHTS)
    assert result.factor is Factor.FRESHNESS
    assert result.points == 0
    assert result.reason == "age unknown"


def test_freshness_seen_right_now_gives_full_points() -> None:
    result = freshness_points(NOW, NOW, DEFAULT_WEIGHTS)
    assert result.points == 25
    assert result.reason == "seen today"


def test_freshness_future_date_gives_full_points() -> None:
    result = freshness_points(NOW + timedelta(hours=5), NOW, DEFAULT_WEIGHTS)
    assert result.points == 25


def test_freshness_half_a_day_old_is_still_seen_today() -> None:
    result = freshness_points(days_ago(0.5), NOW, DEFAULT_WEIGHTS)
    assert result.reason == "seen today"
    assert result.points == pytest.approx(25 * (1 - 0.5 / 7), abs=0.01)


def test_freshness_one_day_old_reason_is_singular() -> None:
    result = freshness_points(days_ago(1), NOW, DEFAULT_WEIGHTS)
    assert result.reason == "seen 1 day ago"
    assert result.points == pytest.approx(21.43)


def test_freshness_three_and_a_half_days_gives_half_points() -> None:
    result = freshness_points(days_ago(3.5), NOW, DEFAULT_WEIGHTS)
    assert result.points == pytest.approx(12.5)
    assert result.reason == "seen 3 days ago"


def test_freshness_just_under_a_week_still_scores_and_names_whole_days() -> None:
    result = freshness_points(days_ago(6.9), NOW, DEFAULT_WEIGHTS)
    assert result.points == pytest.approx(0.36)
    assert result.reason == "seen 6 days ago"


def test_freshness_exactly_seven_days_gives_zero() -> None:
    result = freshness_points(days_ago(7), NOW, DEFAULT_WEIGHTS)
    assert result.points == 0
    assert result.reason == "older than 7 days"


def test_freshness_ten_days_gives_zero() -> None:
    result = freshness_points(days_ago(10), NOW, DEFAULT_WEIGHTS)
    assert result.points == 0
    assert result.reason == "older than 7 days"


def test_freshness_follows_custom_weights() -> None:
    weights = ScoreWeights(freshness_max=10, freshness_days=2)
    assert freshness_points(days_ago(1), NOW, weights).points == pytest.approx(5)
    assert freshness_points(days_ago(2), NOW, weights).points == 0
    assert freshness_points(NOW, NOW, weights).points == 10


def test_freshness_rejects_naive_date() -> None:
    with pytest.raises(ValueError):
        freshness_points(NAIVE_NOW - timedelta(days=1), NOW, DEFAULT_WEIGHTS)


def test_freshness_rejects_naive_now() -> None:
    with pytest.raises(ValueError):
        freshness_points(days_ago(1), NAIVE_NOW, DEFAULT_WEIGHTS)


# Funding -------------------------------------------------------------------


def test_funding_missing_gives_nothing() -> None:
    result = funding_points(None, NOW, DEFAULT_WEIGHTS)
    assert result.factor is Factor.FUNDING
    assert result.points == 0
    assert result.reason == "no recent funding"


def test_funding_thirty_days_ago_gives_full_points() -> None:
    result = funding_points(days_ago(30), NOW, DEFAULT_WEIGHTS)
    assert result.points == 25
    assert result.reason == "funding announced 30 days ago"


def test_funding_announced_in_the_future_gives_full_points() -> None:
    assert funding_points(NOW + timedelta(days=2), NOW, DEFAULT_WEIGHTS).points == 25


def test_funding_exactly_ninety_days_is_still_full() -> None:
    result = funding_points(days_ago(90), NOW, DEFAULT_WEIGHTS)
    assert result.points == 25
    assert result.reason == "funding announced 90 days ago"


def test_funding_just_past_ninety_days_starts_to_fall() -> None:
    result = funding_points(days_ago(91), NOW, DEFAULT_WEIGHTS)
    assert result.points == pytest.approx(25 * (1 - 1 / 90), abs=0.01)
    assert result.points < 25


def test_funding_halfway_between_full_and_zero_gives_half_points() -> None:
    result = funding_points(days_ago(135), NOW, DEFAULT_WEIGHTS)
    assert result.points == pytest.approx(12.5)
    assert result.reason == "funding announced 135 days ago"


def test_funding_exactly_one_hundred_eighty_days_gives_zero() -> None:
    assert funding_points(days_ago(180), NOW, DEFAULT_WEIGHTS).points == 0


def test_funding_older_than_one_hundred_eighty_days_gives_zero() -> None:
    result = funding_points(days_ago(400), NOW, DEFAULT_WEIGHTS)
    assert result.points == 0
    assert result.reason == "no recent funding"


def test_funding_follows_custom_weights() -> None:
    weights = ScoreWeights(funding_max=10, funding_full_days=10, funding_zero_days=20)
    assert funding_points(days_ago(10), NOW, weights).points == 10
    assert funding_points(days_ago(15), NOW, weights).points == pytest.approx(5)
    assert funding_points(days_ago(20), NOW, weights).points == 0


def test_funding_rejects_naive_date() -> None:
    with pytest.raises(ValueError):
        funding_points(NAIVE_NOW - timedelta(days=30), NOW, DEFAULT_WEIGHTS)


def test_funding_rejects_naive_now() -> None:
    with pytest.raises(ValueError):
        funding_points(days_ago(30), NAIVE_NOW, DEFAULT_WEIGHTS)
