"""One Kafka consumer per API process, fanned out to every open event stream.

The stream is a nudge: it carries ids only and the browser refetches what it shows. The
consumer starts at the end of each topic, never commits an offset and has a group id of its
own, so it cannot hold back or disturb any other consumer.
"""

import asyncio
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Final

from confluent_kafka import Consumer, KafkaError, Message, TopicPartition

from job_radar.events.api import Topic, kafka_topic
from job_radar.settings import EventSettings

__all__ = ["STREAM_TOPICS", "EventHub", "StreamEvent", "format_event"]

log = logging.getLogger(__name__)

STREAM_TOPICS: Final = (
    Topic.POSTING_DISCOVERED,
    Topic.POSTING_CLASSIFIED,
    Topic.SOURCE_RUN,
    Topic.COMPANY_CHANGED,
)
QUEUE_SIZE: Final = 100
POLL_SECONDS: Final = 0.5
METADATA_TIMEOUT_SECONDS: Final = 3.0
RETRY_ASSIGN_SECONDS: Final = 5.0
_DROPPED_FIELDS: Final = frozenset({"v", "replay"})


@dataclass(slots=True, frozen=True)
class StreamEvent:
    """One event for the browser: its topic and its id fields."""

    topic: str
    data: dict[str, Any]


def format_event(event: StreamEvent) -> bytes:
    """The event as a server-sent event message."""
    body = json.dumps(event.data, separators=(",", ":"))
    return f"event: {event.topic}\ndata: {body}\n\n".encode()


def _put_dropping_oldest(queue: "asyncio.Queue[StreamEvent]", event: StreamEvent) -> None:
    """Runs in the subscriber's loop: a full queue loses its oldest event (the UI refetches)."""
    while True:
        try:
            queue.put_nowait(event)
            return
        except asyncio.QueueFull:
            queue.get_nowait()


class EventHub:
    """Reads the fact topics in a background thread and hands events to the subscribers."""

    def __init__(self, settings: EventSettings) -> None:
        self._settings = settings
        self._subscribers: dict[asyncio.Queue[StreamEvent], asyncio.AbstractEventLoop] = {}
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()

    def subscribe(self) -> "asyncio.Queue[StreamEvent]":
        """Open a bounded queue for the calling event loop; starts the consumer if needed."""
        queue: asyncio.Queue[StreamEvent] = asyncio.Queue(QUEUE_SIZE)
        with self._lock:
            self._subscribers[queue] = asyncio.get_running_loop()
            if self._thread is None and not self._stop.is_set():
                self._thread = threading.Thread(target=self._run, name="api-sse", daemon=True)
                self._thread.start()
        return queue

    def unsubscribe(self, queue: "asyncio.Queue[StreamEvent]") -> None:
        with self._lock:
            self._subscribers.pop(queue, None)

    @property
    def ready(self) -> bool:
        """True once the consumer has a fixed start offset on every partition it reads."""
        return self._ready.is_set()

    def close(self) -> None:
        """Stop the consumer thread (at shutdown)."""
        self._stop.set()
        with self._lock:
            thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=10)

    def _dispatch(self, event: StreamEvent) -> None:
        with self._lock:
            targets = list(self._subscribers.items())
        for queue, loop in targets:
            try:
                loop.call_soon_threadsafe(_put_dropping_oldest, queue, event)
            except RuntimeError:  # that loop is already closed
                self.unsubscribe(queue)

    def publish_local(self, topic: str, data: dict[str, Any]) -> None:
        """Send an event to this process's open streams only; it does not go through Kafka.

        Safe to call from any thread.
        """
        self._dispatch(StreamEvent(topic, data))

    def _handle(self, msg: Message, names: dict[str, str]) -> None:
        try:
            payload = json.loads(msg.value() or b"")
        except ValueError:
            return
        if not isinstance(payload, dict) or payload.get("replay") is True:
            return
        topic = names.get(msg.topic() or "")
        if topic is None:
            return
        data = {k: v for k, v in payload.items() if k not in _DROPPED_FIELDS}
        self._dispatch(StreamEvent(topic, data))

    def _run(self) -> None:
        names = {kafka_topic(t, self._settings): t.value for t in STREAM_TOPICS}
        consumer = Consumer(
            {
                "bootstrap.servers": self._settings.kafka_bootstrap_servers,
                "group.id": f"api-sse-{uuid.uuid4().hex}",
                "enable.auto.commit": False,
                "auto.offset.reset": "latest",
            }
        )
        warned = False
        pending = set(names)
        last_try = float("-inf")
        try:
            while not self._stop.is_set():
                if pending and time.monotonic() - last_try >= RETRY_ASSIGN_SECONDS:
                    last_try = time.monotonic()
                    pending = self._assign(consumer, pending)
                    if len(pending) < len(names):
                        self._ready.set()
                    elif not warned:
                        warned = True
                        log.warning("event stream cannot reach Kafka yet")
                msg = consumer.poll(POLL_SECONDS)
                if msg is None:
                    continue
                error = msg.error()
                if error is not None:
                    if error.code() != KafkaError._PARTITION_EOF:
                        log.debug("event stream consumer error: %s", error)
                    continue
                self._handle(msg, names)
        finally:
            consumer.close()

    def _assign(self, consumer: Consumer, wanted: set[str]) -> set[str]:
        """Start reading the topics that exist at their end; return those still missing."""
        try:
            known = consumer.list_topics(timeout=METADATA_TIMEOUT_SECONDS).topics
        except Exception:
            return wanted
        found = {
            name: meta for name, meta in known.items() if name in wanted and meta.error is None
        }
        # Fix each start at the current end now, so an event written after this point is read.
        positions = []
        try:
            for name, meta in found.items():
                for partition in meta.partitions:
                    _, high = consumer.get_watermark_offsets(
                        TopicPartition(name, partition), timeout=METADATA_TIMEOUT_SECONDS
                    )
                    positions.append(TopicPartition(name, partition, high))
        except Exception:
            return wanted
        consumer.incremental_assign(positions)
        return wanted - set(found)
