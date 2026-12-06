"""Consumer runner: reads topics under a versioned identity and handles each event once."""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

from confluent_kafka import Consumer, KafkaError, Message
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from job_radar.events.topics import TOPIC_SPECS, Topic, kafka_topic, retry_topic
from job_radar.settings import EventSettings

__all__ = [
    "ConsumerRunner",
    "ConsumerSpec",
    "Event",
    "Handler",
    "Outcome",
    "TemporaryError",
    "TemporaryKind",
]

log = logging.getLogger("job_radar.events")

_NAME: Final = re.compile(r"^[a-z][a-z0-9_]*-v[0-9]+$")
_CLAIM = text(
    "INSERT INTO ops.processed_event (consumer, event_id) VALUES (:consumer, :event_id) "
    "ON CONFLICT DO NOTHING RETURNING event_id"
)


@dataclass(slots=True, frozen=True)
class Event:
    """One event as the handler sees it."""

    event_id: int
    topic: Topic
    key: str
    payload: Mapping[str, Any]
    timestamp_ms: int
    replay: bool


class TemporaryKind(StrEnum):
    """Why a temporary error happened: ``QUOTA`` is HTTP 429, ``OTHER`` is a timeout or 5xx."""

    QUOTA = "quota"
    OTHER = "other"


class TemporaryError(Exception):
    """A handler raises this for errors that are expected to pass (429, timeout, 5xx)."""

    def __init__(self, message: str, kind: TemporaryKind = TemporaryKind.OTHER) -> None:
        super().__init__(message)
        self.kind = kind


Handler = Callable[[Session, Event], None]


@dataclass(slots=True, frozen=True)
class ConsumerSpec:
    """A consumer version: ``name`` is its identity (for example ``classifier-v4``)."""

    name: str
    topics: tuple[Topic, ...]
    handler: Handler

    def __post_init__(self) -> None:
        if _NAME.fullmatch(self.name) is None:
            raise ValueError(f"consumer name {self.name!r} must look like 'classifier-v4'")


class Outcome(StrEnum):
    """What one ``step`` did."""

    IDLE = "idle"
    PROCESSED = "processed"
    DUPLICATE = "duplicate"
    PARKED = "parked"
    DEAD_LETTERED = "dead_lettered"
    PAUSED = "paused"


def _header(msg: Message, name: str) -> bytes | None:
    raw = msg.headers() or []
    items = raw.items() if isinstance(raw, dict) else raw
    for key, value in items:
        if key == name:
            return value.encode() if isinstance(value, str) else value
    return None


class ConsumerRunner:
    """Reads one consumer version's topics, one message per ``step``."""

    def __init__(
        self,
        spec: ConsumerSpec,
        engine: Engine,
        settings: EventSettings,
        *,
        retry: bool = False,
        health_check: Callable[[], bool] | None = None,
    ) -> None:
        self._spec = spec
        self._engine = engine
        self._settings = settings
        self._retry = retry
        self._health_check = health_check
        self._origins: dict[str, Topic] = {}
        for topic in spec.topics:
            if not retry:
                self._origins[kafka_topic(topic, settings)] = topic
            elif TOPIC_SPECS[topic].one_event_per_key:
                self._origins[retry_topic(topic, settings)] = topic
        if not self._origins:
            raise ValueError("none of the topics has a retry topic")
        self._consumer = Consumer(
            {
                "bootstrap.servers": settings.kafka_bootstrap_servers,
                "group.id": spec.name + ".retry" if retry else spec.name,
                "enable.auto.commit": False,
                "auto.offset.reset": "earliest",
            }
        )
        self._consumer.subscribe(list(self._origins))

    def step(self, timeout: float = 1.0) -> Outcome:
        """Poll once and handle at most one message."""
        msg = self._consumer.poll(timeout)
        if msg is None:
            return Outcome.IDLE
        error = msg.error()
        if error is not None:
            if error.code() == KafkaError._PARTITION_EOF:
                return Outcome.IDLE
            raise RuntimeError(str(error))
        return self._process(msg)

    def run(self, stop: threading.Event) -> None:
        """Call ``step`` until ``stop`` is set."""
        while not stop.is_set():
            self.step()

    def close(self) -> None:
        self._consumer.close()

    def _event(self, msg: Message) -> Event:
        raw_id = _header(msg, "event_id")
        payload = json.loads(msg.value() or b"")
        key = msg.key()
        return Event(
            event_id=int(raw_id or b""),
            topic=self._origins[msg.topic() or ""],
            key=key.decode("utf-8", "replace") if key else "",
            payload=payload,
            timestamp_ms=msg.timestamp()[1],
            replay=False,
        )

    def _process(self, msg: Message) -> Outcome:
        event = self._event(msg)
        handled = self._transaction(event)
        self._consumer.commit(message=msg, asynchronous=False)
        return Outcome.PROCESSED if handled else Outcome.DUPLICATE

    def _transaction(self, event: Event) -> bool:
        """Claim the event and run the handler in one transaction. False for a duplicate."""
        with Session(self._engine) as session, session.begin():
            claimed = session.execute(
                _CLAIM, {"consumer": self._spec.name, "event_id": event.event_id}
            ).first()
            if claimed is None:
                return False
            self._spec.handler(session, event)
        return True
