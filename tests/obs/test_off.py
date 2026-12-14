"""With no endpoint setting nothing is installed and nothing costs anything."""

import os
import subprocess
import sys
import threading

import pytest

from job_radar.obs import api
from tests.conftest import ROOT

ENDPOINT_VARIABLES = (
    "RADAR_OTLP_TRACES_ENDPOINT",
    "RADAR_OTLP_METRICS_ENDPOINT",
)


@pytest.fixture(autouse=True)
def _no_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ENDPOINT_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def test_setup_without_an_endpoint_starts_nothing() -> None:
    threads = threading.active_count()

    api.setup("test")

    assert api._backend is None
    assert threading.active_count() == threads


def test_every_function_is_a_cheap_no_op() -> None:
    first = api.span("a", board_id=1)
    second = api.span_from("00-" + "1" * 32 + "-" + "2" * 16 + "-01", "b")

    assert first is second  # one shared object, nothing is allocated per span
    with first as span:
        span.set("outcome", "ok")
    assert api.current_traceparent() is None
    assert not api.enabled()
    api.poll_finished("lever", "ok", 0.1, new=1)
    api.events_published("posting.discovered", 3)
    api.events_handled("classifier-v1", "processed")
    api.prime_consumer("classifier-v1")
    api.classified(0.01, "fit")
    api.watch_lag(list)
    api.unwatch_lag(list)
    api.shutdown()


def test_an_exception_passes_through_a_no_op_span() -> None:
    with pytest.raises(ValueError, match="boom"), api.span("a"):
        raise ValueError("boom")


def test_importing_and_setting_up_loads_neither_the_sdk_nor_the_exporters() -> None:
    code = (
        "import sys\n"
        "import job_radar.cli, job_radar.events.api, job_radar.poller.api\n"
        "import job_radar.classify.consumer, job_radar.api.app\n"
        "from job_radar.obs import api\n"
        "api.setup('x')\n"
        "heavy = ('opentelemetry.sdk', 'opentelemetry.exporter', 'opentelemetry.instrumentation')\n"
        "loaded = [m for m in sys.modules if m.startswith(heavy) or m == 'job_radar.obs._otel']\n"
        "print(sorted(loaded))\n"
    )
    env = {k: v for k, v in os.environ.items() if k not in ENDPOINT_VARIABLES}
    done = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        timeout=120,
        check=True,
    )
    assert done.stdout.strip() == "[]"


def test_a_bad_endpoint_setting_turns_telemetry_off_and_does_not_raise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RADAR_OTLP_TRACES_ENDPOINT", "not a url")

    api.setup("test")

    assert api._backend is None
