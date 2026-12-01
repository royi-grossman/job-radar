import pytest

from job_radar.settings import DbSettings, RawStoreSettings, SettingsError

DB_ENV = {
    "RADAR_DB_OWNER_URL": "postgresql+psycopg://o:x@127.0.0.1:5432/radar",
    "RADAR_DB_CORE_URL": "postgresql+psycopg://c:x@127.0.0.1:5432/radar",
    "RADAR_DB_API_URL": "postgresql+psycopg://a:x@127.0.0.1:5432/radar",
}
S3_ENV = {
    "RADAR_S3_ENDPOINT": "http://127.0.0.1:8333",
    "RADAR_S3_ACCESS_KEY": "key",
    "RADAR_S3_SECRET_KEY": "secret",
    "RADAR_S3_BUCKET": "radar",
    "RADAR_RAW_EXPIRE_DAYS": "14",
}


def test_db_settings_read_all_three_urls() -> None:
    settings = DbSettings.from_env(DB_ENV)
    assert settings.owner_url == DB_ENV["RADAR_DB_OWNER_URL"]
    assert settings.core_url == DB_ENV["RADAR_DB_CORE_URL"]
    assert settings.api_url == DB_ENV["RADAR_DB_API_URL"]


def test_db_settings_read_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in DB_ENV.items():
        monkeypatch.setenv(name, value)
    assert DbSettings.from_env().core_url == DB_ENV["RADAR_DB_CORE_URL"]


def test_missing_variables_are_all_named() -> None:
    with pytest.raises(SettingsError) as info:
        DbSettings.from_env({"RADAR_DB_API_URL": "x"})
    message = str(info.value)
    assert "RADAR_DB_OWNER_URL" in message
    assert "RADAR_DB_CORE_URL" in message
    assert "RADAR_DB_API_URL" not in message


def test_empty_value_counts_as_missing() -> None:
    with pytest.raises(SettingsError, match="RADAR_S3_BUCKET"):
        RawStoreSettings.from_env(S3_ENV | {"RADAR_S3_BUCKET": ""})


def test_raw_store_settings_read_values() -> None:
    settings = RawStoreSettings.from_env(S3_ENV)
    assert settings.endpoint == "http://127.0.0.1:8333"
    assert settings.access_key == "key"
    assert settings.secret_key == "secret"
    assert settings.bucket == "radar"
    assert settings.expire_days == 14


def test_expire_days_defaults_to_30() -> None:
    env = {k: v for k, v in S3_ENV.items() if k != "RADAR_RAW_EXPIRE_DAYS"}
    assert RawStoreSettings.from_env(env).expire_days == 30


@pytest.mark.parametrize("bad", ["abc", "0", "-3", "1.5"])
def test_bad_expire_days_is_rejected(bad: str) -> None:
    with pytest.raises(SettingsError, match="RADAR_RAW_EXPIRE_DAYS"):
        RawStoreSettings.from_env(S3_ENV | {"RADAR_RAW_EXPIRE_DAYS": bad})


def test_repr_of_settings_hides_passwords_and_secrets() -> None:
    shown = repr(DbSettings.from_env(DB_ENV)) + repr(RawStoreSettings.from_env(S3_ENV))
    assert "postgresql" not in shown
    assert "secret" not in shown
    assert "radar" in shown  # the bucket name is still shown
