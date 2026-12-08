from datetime import UTC, datetime, timedelta

import pytest

from job_radar.feeds.api import Ats
from job_radar.score.api import DEFAULT_WEIGHTS, Factor
from job_radar.score.time_factors import freshness_date, freshness_points, funding_points

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=UTC)
W = DEFAULT_WEIGHTS


def ago(**kw: float) -> datetime:
    return NOW - timedelta(**kw)


def test_not_first_sync_uses_first_seen() -> None:
    seen = ago(days=3)
    got = freshness_date(
        ats=Ats.COMEET, first_seen_at=seen, published_at=ago(days=30), seen_in_first_sync=False
    )
    assert got == seen


@pytest.mark.parametrize("ats", [Ats.GREENHOUSE, Ats.LEVER])
def test_first_sync_uses_published_date_when_not_after_first_seen(ats: Ats) -> None:
    seen, published = ago(days=1), ago(days=3)
    assert (
        freshness_date(ats=ats, first_seen_at=seen, published_at=published, seen_in_first_sync=True)
        == published
    )


@pytest.mark.parametrize("published", [None, NOW])
def test_first_sync_without_usable_published_date_is_unknown(published: datetime | None) -> None:
    got = freshness_date(
        ats=Ats.GREENHOUSE,
        first_seen_at=ago(days=1),
        published_at=published,
        seen_in_first_sync=True,
    )
    assert got is None


def test_comeet_first_sync_is_always_unknown() -> None:
    got = freshness_date(
        ats=Ats.COMEET,
        first_seen_at=ago(days=1),
        published_at=ago(days=2),
        seen_in_first_sync=True,
    )
    assert got is None


def test_naive_datetimes_are_rejected() -> None:
    naive = datetime(2026, 6, 1)
    with pytest.raises(ValueError):
        freshness_date(
            ats=Ats.LEVER, first_seen_at=naive, published_at=None, seen_in_first_sync=False
        )
    with pytest.raises(ValueError):
        freshness_points(naive, NOW, W)
    with pytest.raises(ValueError):
        freshness_points(NOW, naive, W)
    with pytest.raises(ValueError):
        funding_points(naive, NOW, W)


def test_freshness_unknown_age() -> None:
    s = freshness_points(None, NOW, W)
    assert (s.factor, s.points, s.reason) == (Factor.FRESHNESS, 0, "age unknown")


@pytest.mark.parametrize(
    ("date", "points", "reason"),
    [
        (NOW, 25, "seen today"),
        (ago(days=-2), 25, "seen today"),
        (ago(days=1), 21.43, "seen 1 day ago"),
        (ago(days=3.5), 12.5, "seen 3 days ago"),
        (ago(days=7), 0, "older than 7 days"),
        (ago(days=20), 0, "older than 7 days"),
    ],
)
def test_freshness_points(date: datetime, points: float, reason: str) -> None:
    s = freshness_points(date, NOW, W)
    assert (s.points, s.reason) == (points, reason)


@pytest.mark.parametrize(
    ("latest", "points", "reason"),
    [
        (None, 0, "no recent funding"),
        (ago(days=-1), 25, "funding announced today"),
        (ago(days=30), 25, "funding announced 30 days ago"),
        (ago(days=90), 25, "funding announced 90 days ago"),
        (ago(days=135), 12.5, "funding announced 135 days ago"),
        (ago(days=180), 0, "no recent funding"),
        (ago(days=400), 0, "no recent funding"),
    ],
)
def test_funding_points(latest: datetime | None, points: float, reason: str) -> None:
    s = funding_points(latest, NOW, W)
    assert (s.factor, s.points, s.reason) == (Factor.FUNDING, points, reason)
