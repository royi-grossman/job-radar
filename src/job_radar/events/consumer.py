"""Idempotent event consumer: run work, mark it processed, dead-letter after 3 failures.

``handle_event`` runs ``work(conn)`` inside the caller's open transaction and
records ``(consumer, event_id)`` in ``ops.processed_event`` in the same
transaction, so the consumer's own work and its idempotency mark commit
together. If ``work`` fails three times, the event is dead-lettered to
``<topic>.dlq`` and recorded as processed so it is never retried automatically.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

from confluent_kafka import Producer
from sqlalchemy import text

_DEFAULT_BOOTSTRAP = "localhost:9092"


def _bootstrap_servers() -> str:
    """Kafka bootstrap address: ``RADAR_KAFKA_BOOTSTRAP`` env or ``localhost:9092``."""
    return os.environ.get("RADAR_KAFKA_BOOTSTRAP", _DEFAULT_BOOTSTRAP)


def _produce_dlq(
    topic: str,
    key: str,
    payload: str | dict[str, Any],
    failure_reason: str,
    producer: Producer | None = None,
) -> None:
    """Produce a dead-letter envelope to ``<topic>.dlq`` and flush synchronously.

    If ``producer`` is None a short-lived ``Producer`` is created internally;
    otherwise the passed producer is used (and flushed) so callers can inject
    a mock or reuse a producer for batching.
    """
    from job_radar.events.topics import dlq

    payload_value: object = json.loads(payload) if isinstance(payload, str) else payload
    envelope = {
        "original_topic": topic,
        "key": key,
        "payload": payload_value,
        "failure_reason": failure_reason,
    }
    if producer is None:
        producer = Producer({"bootstrap.servers": _bootstrap_servers()})
    producer.produce(
        dlq(topic),
        key=key,
        value=json.dumps(envelope),
    )
    producer.flush(timeout=30)


def handle_event(
    conn: Any,
    consumer: str,
    event_id: int,
    topic: str,
    key: str,
    payload: str | dict[str, Any],
    work: Callable[[Any], None],
    bypass_idempotency: bool = False,
    producer: Producer | None = None,
) -> None:
    """Run ``work(conn)`` and record ``(consumer, event_id)`` as processed.

    If ``(consumer, event_id)`` is already in ``ops.processed_event``, the work
    is skipped entirely. Otherwise ``work`` is attempted up to three times:

    * On success: the work and the processed_event mark commit together in the
      caller's transaction.
    * On three failures: a DLQ envelope is produced to ``<topic>.dlq`` and the
      event is recorded as processed (retired), so it is never auto-retried.

    When ``bypass_idempotency`` is ``True`` (replaying consumer group) the
    ``ops.processed_event`` existence check is skipped; the work still runs and
    the event is recorded as processed afterward, all in the same transaction.

    All database operations happen inside ``conn``'s open transaction. If
    ``work`` raises and is not retried to success, the exception propagates and
    the caller's transaction rolls back everything.
    """
    if not bypass_idempotency:
        existing = conn.execute(
            text(
                "SELECT 1 FROM ops.processed_event "
                "WHERE consumer = :consumer AND event_id = :event_id"
            ),
            {"consumer": consumer, "event_id": event_id},
        ).scalar()
        if existing:
            return

    last_error: Exception | None = None
    for _attempt in range(3):
        try:
            with conn.begin_nested():
                work(conn)
            break
        except Exception as exc:
            last_error = exc
    else:
        # All three attempts failed: dead-letter and retire.
        reason = str(last_error) if last_error else "unknown failure"
        _produce_dlq(topic, key, payload, reason, producer)
        conn.execute(
            text(
                "INSERT INTO ops.processed_event (consumer, event_id, at) "
                "VALUES (:consumer, :event_id, now())"
            ),
            {"consumer": consumer, "event_id": event_id},
        )
        return

    # Work succeeded: record as processed in the same transaction.
    conn.execute(
        text(
            "INSERT INTO ops.processed_event (consumer, event_id, at) "
            "VALUES (:consumer, :event_id, now())"
        ),
        {"consumer": consumer, "event_id": event_id},
    )
