"""Idempotent consumer helpers: ``handle_event`` and ``work`` (retry, then dead-letter)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from confluent_kafka import KafkaException, Producer
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.topics import Consumer, Topic, consumers, dlq_topic
from job_radar.settings import Settings

Callback = Callable[[], object]

bypass_idempotency = False

DEFAULT_MAX_ATTEMPTS = 3

FLUSH_TIMEOUT_SECONDS = 5.0

_IS_PROCESSED = text(
    "SELECT 1 FROM ops.processed_event WHERE consumer = :consumer AND event_id = :event_id"
)
_INSERT_PROCESSED = text(
    "INSERT INTO ops.processed_event (consumer, event_id) "
    "VALUES (:consumer, :event_id) ON CONFLICT DO NOTHING"
)

__all__ = ["Callback", "Consumer", "bypass_idempotency", "consumers", "handle_event", "work"]


def _consumer_name(consumer: str | Consumer) -> str:
    """Consumer group name as plain text."""
    return consumer.value if isinstance(consumer, Consumer) else str(consumer)


def _resolve_callback(
    own_write: Callback | None, handler: Callback | None, apply: Callback | None
) -> Callback | None:
    """callback = own_write or handler or apply."""
    return own_write or handler or apply


def _is_processed(session: Session, consumer: str, event_id: int) -> bool:
    row = session.execute(_IS_PROCESSED, {"consumer": consumer, "event_id": event_id}).scalar()
    return row is not None


def handle_event(
    session: Session,
    consumer: str,
    event_id: int,
    *,
    own_write: Callback | None = None,
    handler: Callback | None = None,
    apply: Callback | None = None,
    bypass_idempotency: bool = False,
) -> None:
    """Apply an event once per consumer in the caller's transaction; never commits."""
    consumer_name = _consumer_name(consumer)
    callback = _resolve_callback(own_write, handler, apply)

    if not bypass_idempotency and _is_processed(session, consumer_name, event_id):
        return  # already processed -> no-op

    if callback is not None:
        callback()

    session.execute(_INSERT_PROCESSED, {"consumer": consumer_name, "event_id": event_id})


def _key_bytes(key: str | bytes) -> bytes:
    return key if isinstance(key, bytes) else str(key).encode("utf-8")


def _jsonable(value: Any) -> Any:
    """JSON-safe copy of the payload."""
    try:
        return json.loads(json.dumps(value))
    except (TypeError, ValueError):
        return json.loads(json.dumps(str(value)))


def _dlq_message(
    *,
    payload: Any,
    error: BaseException,
    attempts: int,
    max_attempts: int,
    topic: str,
    consumer: str,
    event_id: int,
    key: bytes,
) -> dict[str, Any]:
    """Original payload plus error and attempt info."""
    return {
        "payload": _jsonable(payload),
        "error": f"{type(error).__name__}: {error}",
        "error_type": type(error).__name__,
        "attempts": attempts,
        "max_attempts": max_attempts,
        "attempt": attempts,
        "topic": topic,
        "consumer": consumer,
        "event_id": event_id,
        "key": key.decode("utf-8", "replace"),
    }


def _produce_dlq(producer: Producer, topic: str, key: bytes, value: bytes) -> None:
    """Produce to the dead-letter topic and wait for the flush."""
    try:
        producer.produce(topic, key=key, value=value)
    except (KafkaException, BufferError) as exc:
        raise KafkaException(f"failed to produce DLQ message to {topic}: {exc}") from exc
    try:
        undelivered = producer.flush(timeout=FLUSH_TIMEOUT_SECONDS)
    except KafkaException as exc:
        raise KafkaException(f"failed to flush DLQ message to {topic}: {exc}") from exc
    if undelivered != 0:
        raise KafkaException(f"{undelivered} DLQ message(s) not delivered to {topic}")


def _shared_producer(
    producer: Producer | None,
    bootstrap_servers: str | None = None,
    settings: Settings | None = None,
) -> Producer:
    """The given producer, else the shared one."""
    if producer is not None:
        return producer
    from job_radar.events.relay import shared_producer

    servers = (
        bootstrap_servers
        or (settings.kafka_bootstrap_servers if settings is not None else None)
        or Settings.from_env().kafka_bootstrap_servers
    )
    return shared_producer(servers)


def work(
    session: Session,
    consumer: str,
    event_id: int,
    topic: Topic | str,
    key: str | bytes,
    payload: Any,
    handler: Callback | None = None,
    apply: Callback | None = None,
    own_write: Callback | None = None,
    producer: Producer | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    bootstrap_servers: str | None = None,
    settings: Settings | None = None,
) -> None:
    """Try up to ``max_attempts`` times, then dead-letter and mark the event processed."""
    consumer_name = _consumer_name(consumer)
    callback = _resolve_callback(own_write, handler, apply)
    topic_str = topic.value if isinstance(topic, Topic) else str(topic)
    key_bytes = _key_bytes(key)
    attempts_allowed = max(1, int(max_attempts))

    if _is_processed(session, consumer_name, event_id):
        return  # already processed/retired -> skip; no auto-retry

    last_error: BaseException | None = None
    for _ in range(1, attempts_allowed + 1):
        try:
            # Savepoint per attempt; rollback own-write to savepoint on failure.
            with session.begin_nested():
                if callback is not None:
                    callback()
                session.execute(
                    _INSERT_PROCESSED, {"consumer": consumer_name, "event_id": event_id}
                )
        except Exception as exc:  # retry any handler failure
            last_error = exc
            continue
        # Success: release savepoint; commit own write + processed_event.
        session.commit()
        return

    # Final failure: rollback own write (and clear txn); nothing of own write persisted.
    session.rollback()
    error = last_error if last_error is not None else RuntimeError("handler failed")

    dlq_value = json.dumps(
        _dlq_message(
            payload=payload,
            error=error,
            attempts=attempts_allowed,
            max_attempts=attempts_allowed,
            topic=topic_str,
            consumer=consumer_name,
            event_id=event_id,
            key=key_bytes,
        ),
        default=str,
    ).encode("utf-8")

    # Produce DLQ NOT inside the DB transaction that gets rolled back; must
    # actually deliver BEFORE retiring. KafkaException propagates; nothing
    # retired/committed; event not dropped; DB left clean.
    try:
        _produce_dlq(
            _shared_producer(producer, bootstrap_servers, settings),
            dlq_topic(topic_str),
            key_bytes,
            dlq_value,
        )
    except KafkaException:
        session.rollback()  # leave DB clean; NOT marked processed; not retired
        raise

    # Only after DLQ delivered: mark retired so it is not reprocessed; commit.
    # If commit fails after DLQ, event may remain unretired; duplicate DLQ on
    # retry possible; cannot eliminate cross-system atomicity.
    session.execute(_INSERT_PROCESSED, {"consumer": consumer_name, "event_id": event_id})
    session.commit()
