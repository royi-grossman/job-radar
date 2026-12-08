from datetime import timedelta

import pytest

from job_radar.db.api import Ats, AtsBoard, BoardTier, Company
from job_radar.scheduler.api import (
    Queue,
    ScheduleSettings,
    effective_tier,
    queue_for,
    tier_interval,
)
from job_radar.settings import SettingsError

REDIS = "redis://:secret-pw@127.0.0.1:6379/0"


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


def test_queue_names_are_stable() -> None:
    assert [q.value for q in Queue] == ["poll.greenhouse", "poll.comeet", "poll.lever", "control"]


def test_every_hiring_system_is_routed() -> None:
    assert {queue_for(ats) for ats in Ats} == {Queue.GREENHOUSE, Queue.COMEET, Queue.LEVER}


def test_defaults_when_only_the_redis_url_is_set() -> None:
    s = ScheduleSettings.from_env({"RADAR_REDIS_URL": REDIS})
    assert s.redis_url == REDIS
    assert s.fast_every == timedelta(minutes=30)
    assert s.normal_every == timedelta(hours=6)
    assert s.stale_every == timedelta(hours=24)
    assert s.dispatch_every == timedelta(minutes=5)
    assert s.check_every == timedelta(hours=6)
    assert s.sync_at == "03:00"
    assert s.resume_paused_after == timedelta(hours=24)
    assert s.task_time_limit_s == 600


def test_tier_intervals_can_be_overridden_in_whole_minutes() -> None:
    s = ScheduleSettings.from_env(
        {
            "RADAR_REDIS_URL": REDIS,
            "RADAR_TIER_FAST_MINUTES": "10",
            "RADAR_TIER_NORMAL_MINUTES": "90",
            "RADAR_TIER_STALE_MINUTES": "2880",
        }
    )
    assert (s.fast_every, s.normal_every, s.stale_every) == (
        timedelta(minutes=10),
        timedelta(minutes=90),
        timedelta(minutes=2880),
    )


def test_a_missing_redis_url_is_named() -> None:
    with pytest.raises(SettingsError, match="RADAR_REDIS_URL"):
        ScheduleSettings.from_env({})


@pytest.mark.parametrize("value", ["abc", "1.5", "0", "-3"])
def test_an_invalid_tier_override_names_the_variable(value: str) -> None:
    with pytest.raises(SettingsError, match="RADAR_TIER_NORMAL_MINUTES"):
        ScheduleSettings.from_env({"RADAR_REDIS_URL": REDIS, "RADAR_TIER_NORMAL_MINUTES": value})


def test_an_empty_override_keeps_the_default() -> None:
    s = ScheduleSettings.from_env({"RADAR_REDIS_URL": REDIS, "RADAR_TIER_FAST_MINUTES": ""})
    assert s.fast_every == timedelta(minutes=30)


@pytest.mark.parametrize("value", ["3:00", "24:00", "25:99", "03:60", "3am", "noon", ""])
def test_a_malformed_sync_time_is_refused(value: str) -> None:
    with pytest.raises(SettingsError, match="sync_at"):
        ScheduleSettings(redis_url=REDIS, sync_at=value)


@pytest.mark.parametrize(
    "name",
    ["RADAR_TIER_FAST_MINUTES", "RADAR_TIER_NORMAL_MINUTES", "RADAR_TIER_STALE_MINUTES"],
)
def test_each_empty_tier_variable_gives_the_default(name: str) -> None:
    s = ScheduleSettings.from_env({"RADAR_REDIS_URL": REDIS, name: ""})
    assert s == ScheduleSettings(redis_url=REDIS)


def test_the_redis_url_is_optional_for_commands_that_do_not_need_it() -> None:
    assert ScheduleSettings.from_env({}, require_redis=False).redis_url == ""


def test_the_redis_url_never_shows_in_the_repr() -> None:
    assert "secret-pw" not in repr(ScheduleSettings(redis_url=REDIS))


def board(tier: str) -> AtsBoard:
    return AtsBoard(ats="greenhouse", token="acme", found_by="test", tier=tier)


@pytest.mark.parametrize("tier", ["normal", "stale", "fast"])
def test_a_watchlisted_company_is_always_fast(tier: str) -> None:
    assert effective_tier(board(tier), Company(name="Acme", watchlisted=True)) is BoardTier.FAST


@pytest.mark.parametrize(
    ("stored", "expected"),
    [("normal", BoardTier.NORMAL), ("stale", BoardTier.STALE), ("fast", BoardTier.FAST)],
)
def test_other_companies_keep_the_stored_tier(stored: str, expected: BoardTier) -> None:
    assert effective_tier(board(stored), Company(name="Acme", watchlisted=False)) is expected


def test_tier_intervals_come_from_the_settings() -> None:
    s = ScheduleSettings(
        redis_url=REDIS,
        fast_every=timedelta(minutes=1),
        normal_every=timedelta(minutes=2),
        stale_every=timedelta(minutes=3),
    )
    assert [tier_interval(t, s) for t in BoardTier] == [
        timedelta(minutes=1),
        timedelta(minutes=2),
        timedelta(minutes=3),
    ]
