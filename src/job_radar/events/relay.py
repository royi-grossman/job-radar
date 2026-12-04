"""Outbox relay: publish unsent rows to Kafka, then mark them published_at (§3.11 5a).

The relay reads ``ops.outbox`` rows where ``published_at IS NULL``, in
insertion order, publishes each to Kafka, and marks ``published_at`` only after
a successful produce. If the broker is down, ``flush()`` raises and the
transaction rolls back — no rows are marked, so they are retried on the next
run (at-least-once delivery).

Payloads stored as JSONB may come back from psycopg as ``dict``; they are
serialized to JSON before being handed to the Kafka producer.
"""

from __future__ import annotations

import json
from typing import Any

from confluent_kafka import Producer
from sqlalchemy import text


def publish_pending(bind: Any, producer: Producer) -> None:
    """Publish all unpublished outbox rows to Kafka and mark them published_at.

    ``bind`` is a SQLAlchemy engine or connection. All produces happen inside a
    single transaction: if Kafka is unreachable, ``flush()`` raises and the
    transaction rolls back, leaving all rows unpublished for the next run.
    """
    with bind.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT id, topic, key, payload FROM ops.outbox "
                "WHERE published_at IS NULL ORDER BY id"
            )
        ).all()

        for row in rows:
            value: str = (
                json.dumps(row.payload) if isinstance(row.payload, dict) else str(row.payload)
            )
            producer.produce(row.topic, key=row.key, value=value)

        undelivered = producer.flush(timeout=30)
        if undelivered > 0:
            raise RuntimeError(
                f"{undelivered} outbox message(s) could not be delivered to Kafka"
            )

        for row in rows:
            conn.execute(
                text("UPDATE ops.outbox SET published_at = now() WHERE id = :id"),
                {"id": row.id},
            )
