"""The live event stream, against a real server and a real Kafka broker.

The app runs under uvicorn in a thread, because an endless stream cannot be read through
the in-process test client.
"""

import contextlib
import json
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import Any

import httpx
import pytest
import uvicorn

from job_radar.api.app import create_app
from job_radar.events.api import Topic, ensure_topics
from job_radar.settings import EventSettings
from tests.api.support import make_app_settings
from tests.conftest import MigratedDb
from tests.events.acceptance.conftest import kafka_broker
from tests.events.acceptance.support import free_port, send_event

pytestmark = pytest.mark.integration
__all__ = ["kafka_broker"]

WAIT = 45.0


@dataclass(slots=True)
class Reader:
    """Reads one SSE response in a thread and keeps the parsed events and raw lines."""

    url: str
    lines: list[str] = field(default_factory=list)
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    status: int = 0
    content_type: str = ""
    error: BaseException | None = None
    _response: httpx.Response | None = None
    _client: httpx.Client | None = None
    _thread: threading.Thread | None = None
    _opened: threading.Event = field(default_factory=threading.Event)

    def ready(self) -> bool:
        return any(line.startswith(": ready") for line in self.lines)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        assert self._opened.wait(30), "the stream did not open"

    def _run(self) -> None:
        name = ""
        data: list[str] = []
        try:
            with (
                httpx.Client(timeout=httpx.Timeout(60.0)) as client,
                client.stream("GET", self.url) as response,
            ):
                self._client, self._response = client, response
                self.status = response.status_code
                self.content_type = response.headers.get("content-type", "")
                self._opened.set()
                for line in response.iter_lines():
                    self.lines.append(line)
                    if line.startswith("event:"):
                        name = line.split(":", 1)[1].strip()
                    elif line.startswith("data:"):
                        data.append(line.split(":", 1)[1].strip())
                    elif line == "" and data:
                        self.events.append((name, json.loads("".join(data))))
                        name, data = "", []
        except BaseException as exc:
            self.error = exc
        finally:
            self._opened.set()

    def close(self) -> None:
        if self._response is not None:
            with contextlib.suppress(Exception):
                self._response.close()
        if self._thread is not None:
            self._thread.join(15)

    def wait(self, predicate: Callable[[], bool], what: str, timeout: float = WAIT) -> None:
        end = time.monotonic() + timeout
        while not predicate():
            assert time.monotonic() < end, f"timed out waiting for {what}; lines={self.lines[-8:]}"
            time.sleep(0.1)

    def ids(self, topic: str, key: str) -> list[int]:
        return [int(p[key]) for t, p in self.events if t == topic and key in p]


@dataclass(slots=True)
class Live:
    base: str
    bootstrap: str
    prefix: str
    server: uvicorn.Server
    thread: threading.Thread

    def stream(self) -> Reader:
        reader = Reader(f"{self.base}/api/events")
        reader.start()
        return reader

    def send(
        self, topic: Topic, key: str, fields: dict[str, int | str], *, replay: bool = False
    ) -> None:
        send_event(
            self.bootstrap,
            self.prefix + topic.value,
            event_id=int(time.time_ns() % 1_000_000_000),
            key=key,
            fields=fields,
            replay=replay,
        )

    def stop(self) -> bool:
        self.server.should_exit = True
        self.thread.join(30)
        return not self.thread.is_alive()


@contextmanager
def _serve(db: MigratedDb, bootstrap: str, prefix: str, ping: float = 15.0) -> Iterator[Live]:
    events = EventSettings(kafka_bootstrap_servers=bootstrap, topic_prefix=prefix)
    app = create_app(make_app_settings(db, events=events, sse_ping_seconds=ping))
    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    end = time.monotonic() + 30
    while not server.started:
        assert time.monotonic() < end, "server did not start"
        time.sleep(0.05)
    live = Live(f"http://127.0.0.1:{port}", bootstrap, prefix, server, thread)
    try:
        yield live
    finally:
        live.stop()


@pytest.fixture
def live(migrated_db: MigratedDb, kafka_broker: str) -> Iterator[Live]:
    prefix = f"sse{uuid.uuid4().hex[:8]}."
    ensure_topics(EventSettings(kafka_bootstrap_servers=kafka_broker, topic_prefix=prefix))
    with _serve(migrated_db, kafka_broker, prefix, ping=0.5) as server:
        yield server


def _ready(*readers: Reader) -> None:
    """Wait for the ``: ready`` comment: events sent after it are never skipped."""
    for reader in readers:
        reader.wait(reader.ready, "the ready comment")


def _saw(reader: Reader, company_id: int) -> bool:
    return company_id in reader.ids("company.changed", "company_id")


def test_the_stream_starts_with_retry_then_ready(live: Live) -> None:
    reader = live.stream()
    try:
        assert reader.status == 200
        assert reader.content_type.startswith("text/event-stream")
        _ready(reader)
        assert reader.lines.index("retry: 3000") < next(
            i for i, line in enumerate(reader.lines) if line.startswith(": ready")
        )
    finally:
        reader.close()


def test_the_stream_sends_events_with_ids_only(live: Live) -> None:
    reader = live.stream()
    try:
        _ready(reader)
        live.send(Topic.SOURCE_RUN, "7", {"run_id": 11, "board_id": 7, "source_key": "greenhouse"})
        reader.wait(lambda: bool(reader.ids("source.run", "run_id")), "the event")
        assert reader.events == [
            ("source.run", {"run_id": 11, "board_id": 7, "source_key": "greenhouse"})
        ]
        assert "event: source.run" in reader.lines
    finally:
        reader.close()


def test_replay_events_are_dropped(live: Live) -> None:
    reader = live.stream()
    try:
        _ready(reader)
        live.send(Topic.COMPANY_CHANGED, "2", {"company_id": 2}, replay=True)
        live.send(Topic.COMPANY_CHANGED, "3", {"company_id": 3})
        reader.wait(partial(_saw, reader, 3), "the marker event")
        assert reader.ids("company.changed", "company_id") == [3]
    finally:
        reader.close()


def test_two_subscribers_both_receive_an_event(live: Live) -> None:
    first, second = live.stream(), live.stream()
    try:
        _ready(first, second)
        live.send(Topic.COMPANY_CHANGED, "9", {"company_id": 9})
        for reader in (first, second):
            reader.wait(partial(_saw, reader, 9), "event 9")
    finally:
        first.close()
        second.close()


def test_an_idle_stream_gets_ping_comments_at_the_configured_interval(live: Live) -> None:
    reader = live.stream()
    try:
        reader.wait(lambda: any(line.startswith(": ping") for line in reader.lines), "a ping", 10)
    finally:
        reader.close()


def test_the_server_keeps_working_after_a_client_disconnects(live: Live) -> None:
    gone = live.stream()
    _ready(gone)
    gone.close()
    with httpx.Client() as client:
        assert client.get(f"{live.base}/api/v1/health").status_code == 200
    again = live.stream()
    try:
        _ready(again)
        live.send(Topic.COMPANY_CHANGED, "5", {"company_id": 5})
        again.wait(partial(_saw, again, 5), "event 5")
    finally:
        again.close()


def test_shutdown_ends_open_streams_and_stops_the_server(live: Live) -> None:
    reader = live.stream()
    try:
        _ready(reader)
        assert live.stop() is True
        reader.wait(lambda: not (reader._thread and reader._thread.is_alive()), "stream end", 20)
    finally:
        reader.close()


def test_with_kafka_unreachable_the_stream_opens_and_only_pings(
    migrated_db: MigratedDb, docker_ready: None
) -> None:
    with _serve(migrated_db, f"127.0.0.1:{free_port()}", "none.", ping=0.5) as live:
        reader = live.stream()
        try:
            assert reader.status == 200
            reader.wait(lambda: any(x.startswith(": ping") for x in reader.lines), "a ping", 20)
            assert not reader.ready()
            assert reader.events == []
        finally:
            reader.close()
