"""A telemetry backend that is not there must not slow down or break the application."""

import logging
import time
from collections.abc import Sequence

import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

from job_radar.obs import _otel
from job_radar.obs import api as obs

DEAD_ENDPOINTS = [
    "http://127.0.0.1:1",  # nothing listens: refused at once
    "http://backend.invalid:4318",  # a name that does not resolve
]


@pytest.fixture(autouse=True)
def _clean() -> None:
    obs.shutdown(1.0)


@pytest.mark.parametrize("base", DEAD_ENDPOINTS)
def test_a_dead_backend_does_not_slow_the_work_or_the_shutdown(
    monkeypatch: pytest.MonkeyPatch, base: str
) -> None:
    monkeypatch.setenv("RADAR_OTLP_TRACES_ENDPOINT", f"{base}/v1/traces")
    monkeypatch.setenv("RADAR_OTLP_METRICS_ENDPOINT", f"{base}/v1/metrics")
    monkeypatch.setenv("RADAR_OTLP_EXPORT_SECONDS", "0.2")
    monkeypatch.setenv("RADAR_OTLP_TIMEOUT_SECONDS", "1")

    obs.setup("test")
    assert obs._backend is not None

    started = time.monotonic()
    for index in range(2000):
        with obs.span("poll", board_id=index, hiring_system="lever") as span:
            span.set("outcome", "ok")
            obs.poll_finished("lever", "ok", 0.01, new=1)
    assert time.monotonic() - started < 3.0  # the work never waits for an export

    time.sleep(0.8)  # let a few exports fail
    before = time.monotonic()
    obs.shutdown()
    assert time.monotonic() - before < 6.0
    assert obs._backend is None


def test_a_failing_export_rests_instead_of_trying_again_at_once() -> None:
    rest = _otel._Rest()
    assert not rest.resting()

    rest.failed()

    assert rest.resting()


def test_the_span_exporter_swallows_an_error_and_then_rests() -> None:
    class Broken(SpanExporter):
        calls = 0

        def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
            self.calls += 1
            raise RuntimeError("backend is gone")

    inner = Broken()
    exporter = _otel._SafeSpanExporter(inner)

    assert exporter.export([]) is SpanExportResult.FAILURE
    assert exporter.export([]) is SpanExportResult.FAILURE
    assert inner.calls == 1


def test_the_library_log_lines_are_rate_limited() -> None:
    throttle = _otel._Throttle()
    record = logging.LogRecord("opentelemetry.exporter", logging.WARNING, "f", 1, "m", None, None)
    info = logging.LogRecord("opentelemetry.exporter", logging.INFO, "f", 1, "m", None, None)

    assert throttle.filter(record)
    assert not any(throttle.filter(record) for _ in range(100))
    assert throttle.filter(info)
