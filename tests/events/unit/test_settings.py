"""EventSettings parsing: defaults, overrides and the errors for bad values."""

import pytest

from job_radar.settings import EventSettings, SettingsError


def test_empty_environment_gives_the_defaults() -> None:
    settings = EventSettings.from_env({})
    assert settings == EventSettings()
    assert settings.kafka_bootstrap_servers == "localhost:9092"
    assert settings.relay_batch_size == 500
    assert settings.retry_limit_quota_seconds == 172800.0


def test_empty_values_use_the_defaults() -> None:
    env = {"RADAR_KAFKA_BOOTSTRAP_SERVERS": "", "RADAR_RELAY_BATCH_SIZE": ""}
    assert EventSettings.from_env(env) == EventSettings()


def test_every_variable_is_read() -> None:
    env = {
        "RADAR_KAFKA_BOOTSTRAP_SERVERS": "kafka:9092",
        "RADAR_TOPIC_PREFIX": "t1.",
        "RADAR_RELAY_BATCH_SIZE": "10",
        "RADAR_RELAY_POLL_SECONDS": "0.5",
        "RADAR_DELIVERY_TIMEOUT_SECONDS": "3",
        "RADAR_HEALTH_CHECK_SECONDS": "0",
        "RADAR_CONSUMER_MAX_ATTEMPTS": "4",
        "RADAR_DEAD_LETTER_STREAK_LIMIT": "2",
        "RADAR_RETRY_BASE_SECONDS": "1",
        "RADAR_RETRY_MAX_SECONDS": "8",
        "RADAR_RETRY_LIMIT_QUOTA_SECONDS": "100",
        "RADAR_RETRY_LIMIT_OTHER_SECONDS": "50",
    }
    assert EventSettings.from_env(env) == EventSettings(
        kafka_bootstrap_servers="kafka:9092",
        topic_prefix="t1.",
        relay_batch_size=10,
        relay_poll_seconds=0.5,
        delivery_timeout_seconds=3.0,
        health_check_seconds=0.0,
        max_attempts=4,
        dead_letter_streak_limit=2,
        retry_base_seconds=1.0,
        retry_max_seconds=8.0,
        retry_limit_quota_seconds=100.0,
        retry_limit_other_seconds=50.0,
    )


def test_process_environment_is_the_default_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RADAR_TOPIC_PREFIX", "env.")
    assert EventSettings.from_env().topic_prefix == "env."


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("RADAR_RELAY_BATCH_SIZE", "abc"),
        ("RADAR_RELAY_BATCH_SIZE", "0"),
        ("RADAR_RELAY_BATCH_SIZE", "2.5"),
        ("RADAR_CONSUMER_MAX_ATTEMPTS", "0"),
        ("RADAR_DEAD_LETTER_STREAK_LIMIT", "-1"),
        ("RADAR_RELAY_POLL_SECONDS", "fast"),
        ("RADAR_RETRY_BASE_SECONDS", "-1"),
        ("RADAR_RETRY_MAX_SECONDS", "nan"),
        ("RADAR_DELIVERY_TIMEOUT_SECONDS", "inf"),
        ("RADAR_RELAY_POLL_SECONDS", "0"),
        ("RADAR_DELIVERY_TIMEOUT_SECONDS", "0"),
        ("RADAR_RETRY_LIMIT_QUOTA_SECONDS", "0"),
        ("RADAR_RETRY_LIMIT_OTHER_SECONDS", "0"),
    ],
)
def test_bad_values_raise_and_name_the_variable(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=name):
        EventSettings.from_env({name: value})


def test_a_zero_health_check_and_retry_delay_are_allowed() -> None:
    env = {"RADAR_HEALTH_CHECK_SECONDS": "0", "RADAR_RETRY_BASE_SECONDS": "0"}
    settings = EventSettings.from_env(env)
    assert (settings.health_check_seconds, settings.retry_base_seconds) == (0.0, 0.0)
