"""The live event stream (server-sent events). The only async endpoint."""

import asyncio
import gc
import logging
import time
from collections.abc import AsyncIterator
from typing import Any, Final

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from job_radar.api.stream import EventHub, format_event

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

TICK_SECONDS: Final = 0.1
_HEADERS: Final = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _find_server(app: object) -> Any:
    """The uvicorn server running ``app``, if any.

    uvicorn waits for open streams before it stops, and an event stream never ends by itself,
    so the stream watches the server's exit flag. Without uvicorn (or a match) there is nothing
    to watch.
    """
    try:
        import uvicorn
    except ImportError:  # pragma: no cover - uvicorn is a dependency
        return None
    for obj in gc.get_objects():
        if isinstance(obj, uvicorn.Server) and obj.config.app is app:
            return obj
    return None


async def _messages(hub: EventHub, ping_seconds: float, server: Any) -> AsyncIterator[bytes]:
    # Subscribing here, not in the endpoint, means a client that leaves before the first read
    # never registers, so nothing is left behind.
    queue = hub.subscribe()
    try:
        yield b"retry: 3000\n\n"
        announced = False
        last_sent = time.monotonic()
        while server is None or not server.should_exit:
            if not announced and hub.ready:
                announced = True
                last_sent = time.monotonic()
                yield b": ready\n\n"
            try:
                event = await asyncio.wait_for(queue.get(), TICK_SECONDS)
            except TimeoutError:
                if time.monotonic() - last_sent >= ping_seconds:
                    last_sent = time.monotonic()
                    yield b": ping\n\n"
                continue
            last_sent = time.monotonic()
            yield format_event(event)
    finally:
        hub.unsubscribe(queue)


@router.get("/events", response_class=StreamingResponse)
async def stream_events(request: Request) -> StreamingResponse:
    """Server-sent events: ``event: <topic>`` with the event's ids as data, and idle pings.

    A ``: ready`` comment follows ``retry`` once the stream is positioned: events written
    after it are delivered. Events from a replay are left out. Nothing here is a source of
    truth: after a reconnect the browser refetches what it shows.
    """
    hub: EventHub = request.app.state.hub
    state = request.app.state
    if not hasattr(state, "uvicorn_server"):
        state.uvicorn_server = _find_server(request.app)
    return StreamingResponse(
        _messages(hub, state.ping_seconds, state.uvicorn_server),
        media_type="text/event-stream",
        headers=_HEADERS,
    )
