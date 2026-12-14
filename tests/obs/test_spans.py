"""Spans keep to a short list of attributes; nothing else reaches the exporter."""

import pytest
from opentelemetry import trace
from opentelemetry.trace import SpanKind

from job_radar.obs import _labels
from job_radar.obs import api as obs
from tests.telemetry import Telemetry

SECRET_TEXT = "Senior Engineer at Acme; apply at https://acme.example/jobs/1?token=abc123"


def test_only_the_allowed_attributes_are_kept(telemetry: Telemetry) -> None:
    with obs.span(
        "poll",
        board_id=7,
        hiring_system="lever",
        title=SECRET_TEXT,
        url="https://x.example/?token=abc",
        database_url="postgresql://u:pw@host/db",
        sql="SELECT * FROM x WHERE id = 5",
    ) as span:
        span.set("outcome", "ok")
        span.set("body", SECRET_TEXT)

    (finished,) = telemetry.spans("poll")
    assert dict(finished.attributes or {}) == {
        "radar.board_id": 7,
        "radar.hiring_system": "lever",
        "radar.outcome": "ok",
    }


def test_long_values_are_cut(telemetry: Telemetry) -> None:
    with obs.span("poll", outcome="x" * 500):
        pass

    (finished,) = telemetry.spans("poll")
    assert finished.attributes is not None
    assert len(str(finished.attributes["radar.outcome"])) == _labels.MAX_VALUE_LENGTH


def test_an_exception_leaves_no_message_on_the_span(telemetry: Telemetry) -> None:
    with pytest.raises(ValueError, match="password=secret"), obs.span("save"):
        raise ValueError("INSERT ... VALUES ('password=secret')")

    (finished,) = telemetry.spans("save")
    assert finished.events == ()
    assert finished.status.description is None


def test_a_library_span_loses_its_url_and_raw_path(telemetry: Telemetry) -> None:
    tracer = trace.get_tracer_provider()  # the global one is not ours; use the backend's own
    assert tracer is not None
    own = telemetry.backend._tracer
    assert own is not None
    span = own.start_span(
        "GET /api/jobs/12345",
        kind=SpanKind.SERVER,
        attributes={
            "http.request.method": "GET",
            "http.route": "/api/jobs/{job_id}",
            "http.response.status_code": 200,
            "url.full": "http://127.0.0.1:8000/api/jobs/12345?q=secret",
            "url.query": "q=secret",
            "url.path": "/api/jobs/12345",
            "user_agent.original": "agent",
            "client.address": "127.0.0.1",
        },
    )
    span.record_exception(RuntimeError("SELECT 1 WHERE x = 'secret'"))
    span.end()

    (finished,) = telemetry.spans()
    assert finished.name == "GET /api/jobs/{job_id}"
    assert dict(finished.attributes or {}) == {
        "http.request.method": "GET",
        "http.route": "/api/jobs/{job_id}",
        "http.response.status_code": 200,
    }
    assert finished.events == ()


def test_the_traceparent_names_the_current_span(telemetry: Telemetry) -> None:
    assert obs.current_traceparent() is None
    with obs.span("poll"):
        header = obs.current_traceparent()
    (finished,) = telemetry.spans("poll")

    assert header is not None
    version, trace_id, span_id, _flags = header.split("-")
    assert version == "00"
    assert int(trace_id, 16) == finished.context.trace_id
    assert int(span_id, 16) == finished.context.span_id


def test_a_remote_span_continues_the_trace(telemetry: Telemetry) -> None:
    header = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
    with obs.span_from(header, "consume"):
        pass

    (finished,) = telemetry.spans("consume")
    assert finished.context.trace_id == 0x0AF7651916CD43DD8448EB211C80319C
    assert finished.parent is not None and finished.parent.span_id == 0xB7AD6B7169203331


@pytest.mark.parametrize(
    "header", [None, "", "garbage", "00-xx-yy-01", "00-" + "0" * 32 + "-" + "0" * 16 + "-01"]
)
def test_a_missing_or_malformed_traceparent_starts_a_new_trace(
    telemetry: Telemetry, header: str | None
) -> None:
    with obs.span("poll"), obs.span_from(header, "consume"):
        pass

    (poll,) = telemetry.spans("poll")
    (consume,) = telemetry.spans("consume")
    assert consume.parent is None
    assert consume.context.trace_id != poll.context.trace_id
