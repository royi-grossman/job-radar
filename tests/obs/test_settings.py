import pytest

from job_radar.settings import ObsSettings, SettingsError


def test_nothing_is_enabled_by_default() -> None:
    settings = ObsSettings.from_env({})

    assert settings == ObsSettings()
    assert not settings.enabled
    assert settings.export_seconds == 5.0
    assert settings.timeout_seconds == 2.0


def test_each_endpoint_enables_telemetry() -> None:
    traces = ObsSettings.from_env({"RADAR_OTLP_TRACES_ENDPOINT": "http://jaeger:4318/v1/traces"})
    metrics = ObsSettings.from_env({"RADAR_OTLP_METRICS_ENDPOINT": "https://prometheus/otlp"})

    assert traces.enabled and traces.metrics_endpoint is None
    assert metrics.enabled and metrics.traces_endpoint is None


def test_blank_values_count_as_unset() -> None:
    assert not ObsSettings.from_env({"RADAR_OTLP_TRACES_ENDPOINT": "  "}).enabled


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("RADAR_OTLP_TRACES_ENDPOINT", "jaeger:4318"),
        ("RADAR_OTLP_METRICS_ENDPOINT", "ftp://x"),
        ("RADAR_OTLP_EXPORT_SECONDS", "0"),
        ("RADAR_OTLP_TIMEOUT_SECONDS", "soon"),
    ],
)
def test_bad_values_are_refused(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=name):
        ObsSettings.from_env({name: value})
