"""Relay: publishes unsent ``ops.outbox`` rows to Kafka."""

from __future__ import annotations

from typing import Any

from confluent_kafka import Consumer as KafkaConsumer
from confluent_kafka import KafkaException, Producer
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine, Row
from sqlalchemy.orm import Session

from job_radar.settings import Settings

DEFAULT_KAFKA_BOOTSTRAP_SERVERS = "localhost:9092"
DEFAULT_CONSUMER_ISOLATION_LEVEL = "read_committed"

FLUSH_TIMEOUT_SECONDS = 5.0
MESSAGE_TIMEOUT_MS = 30000

DbSource = Session | Connection | Engine

READ_COMMITTED_ISOLATION_LEVEL = "READ COMMITTED"
_READ_COMMITTED_DIALECTS = frozenset({"postgresql"})

_UNPUBLISHED_SQL = (
    "SELECT id, topic, key, payload::text AS payload_json "
    "FROM ops.outbox WHERE published_at IS NULL ORDER BY id"
)
_MARK_PUBLISHED_SQL = text("UPDATE ops.outbox SET published_at = now() WHERE id = :id")

# One shared producer per bootstrap-servers string.
_SHARED_PRODUCERS: dict[str, Producer] = {}

__all__ = [
    "DEFAULT_KAFKA_BOOTSTRAP_SERVERS",
    "READ_COMMITTED_ISOLATION_LEVEL",
    "drain",
    "flush_pending",
    "make_consumer",
    "make_producer",
    "process_once",
    "publish_outbox",
    "publish_pending",
    "publish_unpublished",
    "relay",
    "relay_once",
    "relay_unpublished",
    "run",
    "run_once",
    "shared_producer",
    "tick",
]


def make_producer(bootstrap_servers: str) -> Producer:
    """Kafka producer with a bounded message timeout."""
    return Producer(
        {
            "bootstrap.servers": bootstrap_servers,
            "message.timeout.ms": MESSAGE_TIMEOUT_MS,
            "socket.timeout.ms": MESSAGE_TIMEOUT_MS,
        }
    )


def shared_producer(bootstrap_servers: str | None = None) -> Producer:
    """One shared producer per bootstrap-servers string."""
    servers = bootstrap_servers or DEFAULT_KAFKA_BOOTSTRAP_SERVERS
    producer = _SHARED_PRODUCERS.get(servers)
    if producer is None:
        producer = make_producer(servers)
        _SHARED_PRODUCERS[servers] = producer
    return producer


def make_consumer(bootstrap_servers: str, group_id: str) -> KafkaConsumer:
    """Kafka consumer in a group; manual offset commit."""
    return KafkaConsumer(
        {
            "bootstrap.servers": bootstrap_servers,
            "group.id": group_id,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
            "isolation.level": DEFAULT_CONSUMER_ISOLATION_LEVEL,
        }
    )


def _produce(
    producer: Producer,
    topic: str,
    key: bytes,
    value: bytes,
    event_id: int | None = None,
) -> None:
    """Produce one message with an ``event_id`` header and wait for the flush."""
    headers: list[tuple[str, str | bytes | None]] | None = None
    if event_id is not None:
        headers = [("event_id", str(event_id).encode("utf-8"))]
    try:
        producer.produce(topic, key=key, value=value, headers=headers)
    except (KafkaException, BufferError) as exc:
        raise KafkaException(f"produce failed for topic {topic}: {exc}") from exc
    try:
        undelivered = producer.flush(timeout=FLUSH_TIMEOUT_SECONDS)
    except KafkaException as exc:
        raise KafkaException(f"flush failed for topic {topic}: {exc}") from exc
    if undelivered != 0:
        raise KafkaException(f"{undelivered} message(s) not delivered to {topic}")


def _apply_read_committed(conn: Connection) -> None:
    """Use read committed where the backend supports it."""
    if conn.dialect.name in _READ_COMMITTED_DIALECTS:
        conn.execution_options(isolation_level=READ_COMMITTED_ISOLATION_LEVEL)


def _source_engine(source: DbSource) -> Engine:
    """Resolve an ``Engine`` so relay work runs on its own connection."""
    if isinstance(source, Engine):
        return source
    if isinstance(source, Connection):
        return source.engine
    bind = source.get_bind()
    if isinstance(bind, Engine):
        return bind
    if isinstance(bind, Connection):
        return bind.engine
    msg = f"cannot resolve Engine from source {type(source)!r}"
    raise TypeError(msg)


def _fetch_unpublished(source: DbSource, limit: int | None) -> list[Row[Any]]:
    """Unpublished rows ordered by id, read on their own connection."""
    sql = _UNPUBLISHED_SQL
    if limit is not None:
        sql = f"{sql} LIMIT {int(limit)}"
    statement = text(sql)
    engine = _source_engine(source)
    with engine.connect() as conn:
        _apply_read_committed(conn)
        with conn.begin():
            rows = conn.execute(statement).all()
    return list(rows)


def _mark_published(source: DbSource, outbox_id: int) -> None:
    """Set ``published_at`` in its own short transaction."""
    params = {"id": outbox_id}
    engine = _source_engine(source)
    with engine.connect() as conn:
        _apply_read_committed(conn)
        with conn.begin():
            conn.execute(_MARK_PUBLISHED_SQL, params)


def relay_once(
    session: Session | Connection | Engine,
    engine: Engine | Connection | None = None,
    producer: Producer | None = None,
    bootstrap_servers: str | None = None,
    kafka_bootstrap_servers: str | None = None,
    settings: Settings | None = None,
    limit: int | None = None,
    **_extra: object,
) -> int:
    """One relay pass; returns the number of events published."""
    source: DbSource = engine or session

    servers = (
        bootstrap_servers
        or kafka_bootstrap_servers
        or (settings.kafka_bootstrap_servers if settings is not None else None)
        or DEFAULT_KAFKA_BOOTSTRAP_SERVERS
    )
    kafka_producer = producer if producer is not None else shared_producer(servers)

    rows = _fetch_unpublished(source, limit)
    published = 0
    for row in rows:
        mapping = row._mapping
        outbox_id = int(mapping["id"])
        topic = str(mapping["topic"])
        key = str(mapping["key"]).encode("utf-8")
        value = str(mapping["payload_json"]).encode("utf-8")
        try:
            _produce(kafka_producer, topic, key, value, event_id=outbox_id)
        except KafkaException:
            # leave published_at NULL; the next pass publishes it again
            continue
        _mark_published(source, outbox_id)
        published += 1
    return published


run_once = relay_once
tick = relay_once
publish_pending = relay_once
publish_unpublished = relay_once
relay_unpublished = relay_once
drain = relay_once
flush_pending = relay_once
publish_outbox = relay_once
process_once = relay_once
relay = relay_once
run = relay_once
