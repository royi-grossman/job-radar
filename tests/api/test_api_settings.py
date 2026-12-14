"""ApiSettings: read from RADAR_* variables, standard library only."""

import dataclasses
from pathlib import Path

import pytest

from job_radar.settings import ApiSettings, EventSettings, SettingsError

URL = "postgresql+psycopg://u:secret-pw@127.0.0.1:5432/db"


def test_defaults() -> None:
    settings = ApiSettings.from_env({"RADAR_DB_API_URL": URL})
    assert settings.db_url == URL
    assert settings.cors_origins == ("http://localhost:5173", "http://127.0.0.1:5173")
    assert settings.sse_ping_seconds == 15.0
    assert settings.events == EventSettings.from_env({})


def test_allowed_hosts_default_to_the_local_names_and_can_be_set() -> None:
    assert ApiSettings.from_env({"RADAR_DB_API_URL": URL}).allowed_hosts == (
        "localhost",
        "127.0.0.1",
    )
    env = {"RADAR_DB_API_URL": URL, "RADAR_API_ALLOWED_HOSTS": " localhost, radar-api ,,"}
    assert ApiSettings.from_env(env).allowed_hosts == ("localhost", "radar-api")


def test_the_clone_and_local_data_folders_have_defaults_and_can_be_set() -> None:
    settings = ApiSettings.from_env({"RADAR_DB_API_URL": URL})
    assert settings.techmap_path == Path("./var/techmap")
    assert settings.local_data_dir == Path("var/local")
    env = {
        "RADAR_DB_API_URL": URL,
        "RADAR_TECHMAP_PATH": "/data/techmap",
        "RADAR_LOCAL_DATA_DIR": "/data/local",
    }
    moved = ApiSettings.from_env(env)
    assert moved.techmap_path == Path("/data/techmap")
    assert moved.local_data_dir == Path("/data/local")


def test_the_url_is_required_and_never_shown() -> None:
    with pytest.raises(SettingsError, match="RADAR_DB_API_URL"):
        ApiSettings.from_env({})
    assert "secret-pw" not in repr(ApiSettings.from_env({"RADAR_DB_API_URL": URL}))


def test_origins_are_split_stripped_and_empty_entries_dropped() -> None:
    env = {"RADAR_DB_API_URL": URL, "RADAR_API_CORS_ORIGINS": " http://a.test , ,http://b.test,"}
    assert ApiSettings.from_env(env).cors_origins == ("http://a.test", "http://b.test")


def test_event_settings_come_from_the_same_environment() -> None:
    env = {"RADAR_DB_API_URL": URL, "RADAR_KAFKA_BOOTSTRAP_SERVERS": "k:9092"}
    assert ApiSettings.from_env(env).events.kafka_bootstrap_servers == "k:9092"


@pytest.mark.parametrize("value", ["0", "-1", "abc", "nan"])
def test_the_ping_interval_must_be_a_positive_number(value: str) -> None:
    with pytest.raises(SettingsError):
        ApiSettings.from_env({"RADAR_DB_API_URL": URL, "RADAR_API_SSE_PING_SECONDS": value})


def test_the_ping_interval_can_be_set() -> None:
    env = {"RADAR_DB_API_URL": URL, "RADAR_API_SSE_PING_SECONDS": "0.5"}
    assert ApiSettings.from_env(env).sse_ping_seconds == 0.5


def test_settings_are_frozen_and_slotted() -> None:
    settings = ApiSettings.from_env({"RADAR_DB_API_URL": URL})
    assert not hasattr(settings, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.db_url = "x"  # type: ignore[misc]
