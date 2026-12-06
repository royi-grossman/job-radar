"""Relay: publishes unsent ``ops.outbox`` rows to Kafka."""

from __future__ import annotations

from confluent_kafka import KafkaException, Producer
from sqlalchemy import text
from sqlalchemy.engine import Engine

FLUSH_TIMEOUT_SECONDS = 5.0
MESSAGE_TIMEOUT_MS = 30000

_MARK_PUBLISHED_SQL = text("UPDATE ops.outbox SET published_at = now() WHERE id = :id")

__all__ = ["make_producer", "relay_once"]


def make_producer(bootstrap_servers: str) -> Producer:
    """Kafka producer with a bounded message timeout."""
    return Producer(
        {
            "bootstrap.servers": bootstrap_servers,
            "message.timeout.ms": MESSAGE_TIMEOUT_MS,
            "socket.timeout.ms": MESSAGE_TIMEOUT_MS,
        }
    )


def _produce(producer: Producer, topic: str, key: bytes, value: bytes, event_id: int) -> None:
    """Produce one message with an ``event_id`` header and wait for the flush."""
    headers: list[tuple[str, str | bytes | None]] = [("event_id", str(event_id).encode("ascii"))]
    try:
        producer.produce(topic, key=key, value=value, headers=headers)
    except (KafkaException, BufferError) as exc:
        raise KafkaException(f"produce failed for topic {topic}: {exc}") from exc
    undelivered = producer.flush(timeout=FLUSH_TIMEOUT_SECONDS)
    if undelivered != 0:
        raise KafkaException(f"{undelivered} message(s) not delivered to {topic}")


def relay_once(engine: Engine, producer: Producer, *, limit: int | None = None) -> int:
    """One relay pass over unsent rows in id order; returns the number published."""
    sql = (
        "SELECT id, topic, key, payload::text AS payload_json "
        "FROM ops.outbox WHERE published_at IS NULL ORDER BY id"
    )
    params: dict[str, int] = {}
    if limit is not None:
        sql += " LIMIT :limit"
        params["limit"] = limit
    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).all()
    published = 0
    for outbox_id, topic, key, payload_json in rows:
        try:
            _produce(producer, topic, key.encode("utf-8"), payload_json.encode("utf-8"), outbox_id)
        except KafkaException:
            continue
        with engine.begin() as conn:
            conn.execute(_MARK_PUBLISHED_SQL, {"id": outbox_id})
        published += 1
    return published
