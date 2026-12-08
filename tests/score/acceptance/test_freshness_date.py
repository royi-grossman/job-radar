from datetime import UTC, datetime, timedelta, timezone

import pytest

from job_radar.feeds.api import Ats
from job_radar.score.api import freshness_date

FIRST_SEEN = datetime(2026, 6, 8, 9, 0, tzinfo=UTC)


def pick(
    ats: Ats,
    *,
    first_sync: bool,
    published: datetime | None,
    first_seen: datetime = FIRST_SEEN,
) -> datetime | None:
    return freshness_date(
        ats=ats,
        first_seen_at=first_seen,
        published_at=published,
        seen_in_first_sync=first_sync,
    )


@pytest.mark.parametrize("ats", list(Ats))
def test_posting_seen_after_first_sync_uses_first_seen(ats: Ats) -> None:
    published = FIRST_SEEN - timedelta(days=30)
    assert pick(ats, first_sync=False, published=published) == FIRST_SEEN


@pytest.mark.parametrize("ats", list(Ats))
def test_posting_seen_after_first_sync_uses_first_seen_without_published(ats: Ats) -> None:
    assert pick(ats, first_sync=False, published=None) == FIRST_SEEN


@pytest.mark.parametrize("ats", [Ats.GREENHOUSE, Ats.LEVER])
def test_first_sync_uses_published_date_before_first_seen(ats: Ats) -> None:
    published = FIRST_SEEN - timedelta(days=2)
    assert pick(ats, first_sync=True, published=published) == published


@pytest.mark.parametrize("ats", [Ats.GREENHOUSE, Ats.LEVER])
def test_first_sync_uses_published_date_equal_to_first_seen(ats: Ats) -> None:
    assert pick(ats, first_sync=True, published=FIRST_SEEN) == FIRST_SEEN


@pytest.mark.parametrize("ats", [Ats.GREENHOUSE, Ats.LEVER])
def test_first_sync_ignores_published_date_after_first_seen(ats: Ats) -> None:
    published = FIRST_SEEN + timedelta(seconds=1)
    assert pick(ats, first_sync=True, published=published) is None


@pytest.mark.parametrize("ats", [Ats.GREENHOUSE, Ats.LEVER])
def test_first_sync_without_published_date_is_unknown(ats: Ats) -> None:
    assert pick(ats, first_sync=True, published=None) is None


@pytest.mark.parametrize("published", [None, FIRST_SEEN - timedelta(days=2)])
def test_comeet_first_sync_is_always_unknown(published: datetime | None) -> None:
    assert pick(Ats.COMEET, first_sync=True, published=published) is None


def test_comeet_after_first_sync_uses_first_seen() -> None:
    assert pick(Ats.COMEET, first_sync=False, published=None) == FIRST_SEEN


def test_first_sync_compares_published_and_first_seen_across_offsets() -> None:
    tel_aviv = timezone(timedelta(hours=3))
    # 11:30 +03:00 is 08:30 UTC, which is before the 09:00 UTC first sighting.
    published = datetime(2026, 6, 8, 11, 30, tzinfo=tel_aviv)
    assert pick(Ats.GREENHOUSE, first_sync=True, published=published) == published
    # 12:30 +03:00 is 09:30 UTC, which is after it.
    later = datetime(2026, 6, 8, 12, 30, tzinfo=tel_aviv)
    assert pick(Ats.GREENHOUSE, first_sync=True, published=later) is None


@pytest.mark.parametrize("first_sync", [True, False])
def test_naive_first_seen_is_rejected(first_sync: bool) -> None:
    with pytest.raises(ValueError):
        pick(
            Ats.GREENHOUSE,
            first_sync=first_sync,
            published=None,
            first_seen=datetime(2026, 6, 8, 9, 0),
        )


@pytest.mark.parametrize("ats", [Ats.GREENHOUSE, Ats.LEVER])
def test_naive_published_date_is_rejected_on_first_sync(ats: Ats) -> None:
    with pytest.raises(ValueError):
        pick(ats, first_sync=True, published=datetime(2026, 6, 6, 9, 0))
