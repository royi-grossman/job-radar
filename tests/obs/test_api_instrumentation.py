"""API requests are traced and timed by route template; the event stream and files are not."""

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from tests.telemetry import Telemetry


def _app(telemetry: Telemetry) -> FastAPI:
    app = FastAPI()

    @app.get("/api/v1/jobs/{job_id}")
    def job(job_id: int) -> dict[str, int]:
        return {"id": job_id}

    @app.get("/api/events")
    def stream() -> PlainTextResponse:
        return PlainTextResponse("data: ping\n\n")

    @app.get("/{path:path}")
    def web_file(path: str) -> PlainTextResponse:
        return PlainTextResponse(path)

    telemetry.backend.instrument_fastapi(app)
    return app


def test_a_request_gets_a_span_and_a_duration_named_by_its_route(telemetry: Telemetry) -> None:
    client = TestClient(_app(telemetry), base_url="http://127.0.0.1:8000")

    assert client.get("/api/v1/jobs/42?q=secret-search&token=abc").status_code == 200
    assert client.get("/api/v1/jobs/7").status_code == 200

    spans = telemetry.spans()
    assert [s.name for s in spans] == ["GET /api/v1/jobs/{job_id}"] * 2
    for span in spans:
        attributes = dict(span.attributes or {})
        assert attributes["http.route"] == "/api/v1/jobs/{job_id}"
        assert attributes["http.response.status_code"] == 200
        assert "secret-search" not in repr(attributes) + span.name
        assert "token" not in repr(attributes)
        assert not {"url.full", "url.query", "url.path", "http.target"} & attributes.keys()
    durations = telemetry.points("http.server.request.duration")
    assert len(durations) == 1
    attributes, _total = durations[0]
    assert attributes["http.route"] == "/api/v1/jobs/{job_id}"
    assert not {"url.full", "http.target", "url.path"} & attributes.keys()


def test_the_event_stream_and_the_web_files_are_left_out(telemetry: Telemetry) -> None:
    client = TestClient(_app(telemetry), base_url="http://127.0.0.1:8000")

    assert client.get("/api/events").status_code == 200
    assert client.get("/assets/index-abc123.js").status_code == 200
    assert client.get("/jobs/42").status_code == 200

    assert telemetry.spans() == []
    assert telemetry.points("http.server.request.duration") == []
