"""A profile change is announced to the open event streams."""

import asyncio
import threading
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from job_radar.api.stream import QUEUE_SIZE, EventHub, StreamEvent
from job_radar.settings import EventSettings
from tests.api.support import Api
from tests.api.test_sse import Live, _ready, live
from tests.events.acceptance.conftest import kafka_broker

__all__ = ["kafka_broker", "live"]

SENIOR_ONLY = {
    "target_families": ["backend"],
    "seniority": ["senior"],
    "min_years": 0,
    "max_years": None,
}


def _hub() -> EventHub:
    hub = EventHub(EventSettings())
    hub.close()  # no consumer thread: only the local path is under test
    return hub


def test_a_local_event_reaches_a_subscriber() -> None:
    async def run() -> StreamEvent:
        hub = _hub()
        queue = hub.subscribe()
        hub.publish_local("profile.changed", {})
        return await asyncio.wait_for(queue.get(), 5)

    assert asyncio.run(run()) == StreamEvent("profile.changed", {})


def test_a_local_event_from_another_thread_reaches_every_subscriber() -> None:
    async def run() -> list[StreamEvent]:
        hub = _hub()
        first, second = hub.subscribe(), hub.subscribe()
        thread = threading.Thread(target=hub.publish_local, args=("profile.changed", {}))
        thread.start()
        thread.join()
        return [await asyncio.wait_for(q.get(), 5) for q in (first, second)]

    assert asyncio.run(run()) == [StreamEvent("profile.changed", {})] * 2


def test_an_unsubscribed_queue_hears_nothing_and_publishing_without_subscribers_is_fine() -> None:
    async def run() -> int:
        hub = _hub()
        hub.publish_local("profile.changed", {})
        queue = hub.subscribe()
        hub.unsubscribe(queue)
        hub.publish_local("profile.changed", {})
        await asyncio.sleep(0.05)
        return queue.qsize()

    assert asyncio.run(run()) == 0


def test_a_full_queue_loses_its_oldest_local_event() -> None:
    async def run() -> list[int]:
        hub = _hub()
        queue = hub.subscribe()
        for number in range(QUEUE_SIZE + 5):
            hub.publish_local("profile.changed", {"n": number})
        await asyncio.sleep(0.1)
        return [queue.get_nowait().data["n"] for _ in range(queue.qsize())]

    numbers = asyncio.run(run())
    assert len(numbers) == QUEUE_SIZE
    assert numbers[0] == 5
    assert numbers[-1] == QUEUE_SIZE + 4


@pytest.fixture
def published(api: Api) -> Iterator[list[tuple[str, dict[str, Any]]]]:
    """Every local event the app's hub is asked to publish during the test."""
    app = api.client.app
    assert isinstance(app, FastAPI)
    hub: EventHub = app.state.hub
    seen: list[tuple[str, dict[str, Any]]] = []
    original = hub.publish_local

    def spy(topic: str, data: dict[str, Any]) -> None:
        seen.append((topic, data))
        original(topic, data)

    hub.publish_local = spy  # type: ignore[method-assign]
    try:
        yield seen
    finally:
        hub.publish_local = original  # type: ignore[method-assign]


@pytest.mark.integration
def test_put_publishes_one_profile_changed_event(
    api: Api, published: list[tuple[str, dict[str, Any]]]
) -> None:
    assert api.put("/profile", SENIOR_ONLY).status_code == 200
    assert published == [("profile.changed", {})]


@pytest.mark.integration
def test_delete_publishes_one_profile_changed_event(
    api: Api, published: list[tuple[str, dict[str, Any]]]
) -> None:
    api.put("/profile", SENIOR_ONLY)
    published.clear()
    response = api.client.delete("/api/v1/profile", headers={"Content-Type": "application/json"})
    assert response.status_code == 200
    assert published == [("profile.changed", {})]


@pytest.mark.integration
def test_a_rejected_put_publishes_nothing(
    api: Api, published: list[tuple[str, dict[str, Any]]]
) -> None:
    response = api.put("/profile", {"min_years": -1})
    assert response.status_code == 422
    assert published == []


@pytest.mark.integration
def test_reading_the_profile_publishes_nothing(
    api: Api, published: list[tuple[str, dict[str, Any]]]
) -> None:
    api.get("/profile")
    assert published == []


@pytest.mark.integration
def test_the_stream_forwards_a_profile_change(live: Live) -> None:
    reader = live.stream()
    try:
        _ready(reader)
        response = httpx.put(
            f"{live.base}/api/v1/profile", json=SENIOR_ONLY, headers={"Host": "localhost"}
        )
        assert response.status_code == 200, response.text
        reader.wait(lambda: ("profile.changed", {}) in reader.events, "the profile event")
        assert "event: profile.changed" in reader.lines
        assert reader.events.count(("profile.changed", {})) == 1
    finally:
        reader.close()
