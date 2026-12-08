"""ScheduleSettings: defaults, environment overrides, invalid and missing values."""

import dataclasses
from datetime import timedelta

import pytest

from job_radar.scheduler.api import ScheduleSettings
from job_radar.settings import SettingsError
from tests.scheduler.acceptance.support import REDIS_URL, SECRET_REDIS_URL

URL_ENV = {"RADAR_REDIS_URL": REDIS_URL}


def test_defaults() -> None:
    s = ScheduleSettings.from_env(URL_ENV)
    assert s.redis_url == REDIS_URL
    assert s.fast_every == timedelta(minutes=30)
    assert s.normal_every == timedelta(hours=6)
    assert s.stale_every == timedelta(hours=24)
    assert s.dispatch_every == timedelta(minutes=5)
    assert s.check_every == timedelta(hours=6)
    assert s.sync_at == "03:00"
    assert s.resume_paused_after == timedelta(hours=24)
    assert s.task_time_limit_s == 600


def test_direct_construction_has_the_same_defaults() -> None:
    assert ScheduleSettings(redis_url=REDIS_URL) == ScheduleSettings.from_env(URL_ENV)


def test_settings_are_frozen() -> None:
    s = ScheduleSettings.from_env(URL_ENV)
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.fast_every = timedelta(minutes=1)  # type: ignore[misc]


def test_tier_minutes_can_be_overridden() -> None:
    s = ScheduleSettings.from_env(
        {
            **URL_ENV,
            "RADAR_TIER_FAST_MINUTES": "10",
            "RADAR_TIER_NORMAL_MINUTES": "90",
            "RADAR_TIER_STALE_MINUTES": "2880",
        }
    )
    assert s.fast_every == timedelta(minutes=10)
    assert s.normal_every == timedelta(minutes=90)
    assert s.stale_every == timedelta(minutes=2880)


def test_one_override_leaves_the_others_at_their_defaults() -> None:
    s = ScheduleSettings.from_env({**URL_ENV, "RADAR_TIER_NORMAL_MINUTES": "120"})
    assert s.normal_every == timedelta(minutes=120)
    assert s.fast_every == timedelta(minutes=30)
    assert s.stale_every == timedelta(hours=24)


@pytest.mark.parametrize(
    "name", ["RADAR_TIER_FAST_MINUTES", "RADAR_TIER_NORMAL_MINUTES", "RADAR_TIER_STALE_MINUTES"]
)
@pytest.mark.parametrize("value", ["0", "-5", "abc", "1.5", "10m", " "])
def test_invalid_tier_minutes_are_rejected_and_named(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=name):
        ScheduleSettings.from_env({**URL_ENV, name: value})


def test_missing_redis_url_is_rejected_and_named() -> None:
    with pytest.raises(SettingsError, match="RADAR_REDIS_URL"):
        ScheduleSettings.from_env({})


def test_empty_redis_url_counts_as_missing() -> None:
    with pytest.raises(SettingsError, match="RADAR_REDIS_URL"):
        ScheduleSettings.from_env({"RADAR_REDIS_URL": ""})


def test_from_env_reads_the_process_environment_when_none_is_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RADAR_REDIS_URL", REDIS_URL)
    monkeypatch.setenv("RADAR_TIER_FAST_MINUTES", "15")
    s = ScheduleSettings.from_env()
    assert s.redis_url == REDIS_URL
    assert s.fast_every == timedelta(minutes=15)


def test_error_message_never_contains_the_redis_url() -> None:
    env = {"RADAR_REDIS_URL": SECRET_REDIS_URL, "RADAR_TIER_FAST_MINUTES": "nope"}
    with pytest.raises(SettingsError) as caught:
        ScheduleSettings.from_env(env)
    assert "hunter2-secret" not in str(caught.value)


def test_repr_hides_the_redis_password() -> None:
    s = ScheduleSettings.from_env({"RADAR_REDIS_URL": SECRET_REDIS_URL})
    assert "hunter2-secret" not in repr(s)
    assert "hunter2-secret" not in str(s)
