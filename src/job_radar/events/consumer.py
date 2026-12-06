"""Idempotent consumer helpers: ``handle_event`` and ``work`` (retry, then dead-letter)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from confluent_kafka import KafkaException, Producer
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.topics import Topic, dlq_topic
from job_radar.settings import EventSettings

Callback = Callable[[], object]

DEFAULT_MAX_ATTEMPTS = 3
FLUSH_TIMEOUT_SECONDS = 5.0

_IS_PROCESSED = text(
    "SELECT 1 FROM ops.processed_event WHERE consumer = :consumer AND event_id = :event_id"
)
_INSERT_PROCESSED = text(
    "INSERT INTO ops.processed_event (consumer, event_id) "
    "VALUES (:consumer, :event_id) ON CONFLICT DO NOTHING"
)

__all__ = ["Callback", "handle_event", "work"]


def _is_processed(session: Session, consumer: str, event_id: int) -> bool:
    row = session.execute(_IS_PROCESSED, {"consumer": consumer, "event_id": event_id}).scalar()
    return row is not None


def handle_event(session: Session, consumer: str, event_id: int, apply: Callback) -> None:
    """Apply an event once per consumer in the caller's transaction; never commits."""
    if _is_processed(session, consumer, event_id):
        return
    apply()
    session.execute(_INSERT_PROCESSED, {"consumer": consumer, "event_id": event_id})


def _dlq_message(
    *, payload: Any, error: BaseException, attempts: int, topic: str, consumer: str, event_id: int
) -> dict[str, Any]:
    """Original payload plus error and attempt info."""
    return {
        "payload": payload,
        "error": f"{type(error).__name__}: {error}",
        "error_type": type(error).__name__,
        "attempts": attempts,
        "topic": topic,
        "consumer": consumer,
        "event_id": event_id,
    }


def _produce_dlq(producer: Producer, topic: str, key: bytes, value: bytes) -> None:
    """Produce to the dead-letter topic and wait for the flush."""
    try:
        producer.produce(topic, key=key, value=value)
    except (KafkaException, BufferError) as exc:
        raise KafkaException(f"failed to produce DLQ message to {topic}: {exc}") from exc
    undelivered = producer.flush(timeout=FLUSH_TIMEOUT_SECONDS)
    if undelivered != 0:
        raise KafkaException(f"{undelivered} DLQ message(s) not delivered to {topic}")


def work(
    session: Session,
    consumer: str,
    event_id: int,
    topic: Topic,
    key: str,
    payload: Any,
    apply: Callback,
    producer: Producer,
    settings: EventSettings,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> None:
    """Try up to ``max_attempts`` times, then dead-letter and mark the event processed."""
    if _is_processed(session, consumer, event_id):
        return
    last_error: BaseException | None = None
    for _ in range(max(1, max_attempts)):
        try:
            with session.begin_nested():
                apply()
                session.execute(_INSERT_PROCESSED, {"consumer": consumer, "event_id": event_id})
        except Exception as exc:
            last_error = exc
            continue
        session.commit()
        return

    session.rollback()
    error = last_error if last_error is not None else RuntimeError("handler failed")
    value = json.dumps(
        _dlq_message(
            payload=payload,
            error=error,
            attempts=max(1, max_attempts),
            topic=topic.value,
            consumer=consumer,
            event_id=event_id,
        ),
        default=str,
    ).encode("utf-8")
    _produce_dlq(producer, dlq_topic(topic, settings), key.encode("utf-8"), value)
    session.execute(_INSERT_PROCESSED, {"consumer": consumer, "event_id": event_id})
    session.commit()
