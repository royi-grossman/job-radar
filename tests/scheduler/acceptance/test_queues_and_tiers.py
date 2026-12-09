"""Queue names, effective tiers and intervals (no database)."""

from datetime import timedelta

import pytest

from job_radar.db.api import AtsBoard, BoardTier, Company
from job_radar.feeds.api import Ats
from job_radar.scheduler.api import Queue, effective_tier, queue_for, tier_interval
from tests.scheduler.acceptance.support import make_settings


def test_queue_names_are_stable() -> None:
    assert Queue.GREENHOUSE.value == "poll.greenhouse"
    assert Queue.COMEET.value == "poll.comeet"
    assert Queue.LEVER.value == "poll.lever"
    assert Queue.CONTROL.value == "control"


@pytest.mark.parametrize(
    ("ats", "queue"),
    [
        (Ats.GREENHOUSE, Queue.GREENHOUSE),
        (Ats.COMEET, Queue.COMEET),
        (Ats.LEVER, Queue.LEVER),
    ],
)
def test_each_hiring_system_has_its_own_queue(ats: Ats, queue: Queue) -> None:
    assert queue_for(ats) is queue


def test_every_hiring_system_has_a_queue_and_they_are_all_different() -> None:
    queues = [queue_for(ats) for ats in Ats]
    assert len(set(queues)) == len(queues)
    assert Queue.CONTROL not in queues


def make_board(tier: str) -> AtsBoard:
    return AtsBoard(ats="greenhouse", token="acme", tier=tier)


def make_company(*, watchlisted: bool) -> Company:
    return Company(name="Acme Robotics", watchlisted=watchlisted)


@pytest.mark.parametrize("stored", list(BoardTier))
def test_watchlisted_company_is_always_fast(stored: BoardTier) -> None:
    board = make_board(stored.value)
    assert effective_tier(board, make_company(watchlisted=True)) is BoardTier.FAST


def test_normal_board_stays_normal() -> None:
    assert effective_tier(make_board("normal"), make_company(watchlisted=False)) is BoardTier.NORMAL


def test_stale_board_stays_stale() -> None:
    assert effective_tier(make_board("stale"), make_company(watchlisted=False)) is BoardTier.STALE


def test_a_stored_fast_value_counts_as_fast() -> None:
    assert effective_tier(make_board("fast"), make_company(watchlisted=False)) is BoardTier.FAST


def test_default_intervals() -> None:
    s = make_settings()
    assert tier_interval(BoardTier.FAST, s) == timedelta(minutes=30)
    assert tier_interval(BoardTier.NORMAL, s) == timedelta(hours=6)
    assert tier_interval(BoardTier.STALE, s) == timedelta(hours=24)


def test_intervals_follow_the_settings() -> None:
    s = make_settings(
        fast_every=timedelta(minutes=10),
        normal_every=timedelta(minutes=90),
        stale_every=timedelta(days=2),
    )
    assert tier_interval(BoardTier.FAST, s) == timedelta(minutes=10)
    assert tier_interval(BoardTier.NORMAL, s) == timedelta(minutes=90)
    assert tier_interval(BoardTier.STALE, s) == timedelta(days=2)
