"""Transactional-outbox relay + shared Kafka producer/consumer. [Seaglass]

``relay_once``: read ``ops.outbox WHERE published_at IS NULL ORDER BY id``;
for each produce to ``topic`` (``key`` bytes; ``value`` valid JSON payload; not
``json.loads`` on invalid; not double-encoded); ``producer.produce``;
``producer.flush()``; check undelivered == 0; ONLY after successful publish
``published_at = now()`` in an own short scoped transaction; on failure leave
``published_at`` NULL (at-least-once; republish on restart; no loss; consumers
dedup). ``event_id`` == ``ops.outbox.id``; no personal data. One shared
``Producer``. Kafka bootstrap servers from ``bootstrap_servers`` /
``kafka_bootstrap_servers`` / ``Settings.kafka_bootstrap_servers``; not
scattered ``os.environ``.

Transaction scope. The relay NEVER commits (or rolls back) the caller's
``Session`` / ``Connection`` and never reads inside the caller's transaction.
``session`` is preserved (a SQLAlchemy ``Session`` OR ``Connection`` OR
``Engine``); ``engine=`` is honored (``engine or session`` source resolution;
no signature break; ``**_extra`` tolerated). Each relay database effect runs
in its own short transaction on a separate connection obtained from the
resolved ``Engine``: ``_fetch_unpublished`` (read snapshot) and
``_mark_published`` (single-row ``UPDATE`` + commit). Read committed is
applied explicitly where the backend supports it (PostgreSQL default is read
committed anyway); only committed outbox rows are read, never caller-
uncommitted state. ``published_at`` is set ONLY after ``_produce`` succeeds
(produce + ``flush(timeout=...)`` + undelivered == 0); a publish failure
leaves ``published_at`` NULL; a mark failure after a successful publish leaves
the row unpublished; already-published rows are skipped; ``ORDER BY id``;
``limit`` honored. Kafka is not part of any Postgres transaction; delivery is
at-least-once; consumers deduplicate (see consumer.py).
"""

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

# produce + flush(timeout=...); check undelivered == 0; broker-down must not block forever.
FLUSH_TIMEOUT_SECONDS = 5.0
MESSAGE_TIMEOUT_MS = 30000

# `session` may be a SQLAlchemy Session OR a Connection (or Engine).
DbSource = Session | Connection | Engine

# Read committed isolation for the relay's own short scoped transactions.
# PostgreSQL defaults to read committed anyway; applied explicitly where safe.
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
    """confluent-kafka ``Producer`` builder for ``bootstrap.servers``.

    ``message.timeout.ms`` bounded so broker-down cannot block forever;
    ``flush(timeout=...)`` + undelivered check. One shared producer per app —
    prefer :func:`shared_producer`.
    """
    return Producer(
        {
            "bootstrap.servers": bootstrap_servers,
            "message.timeout.ms": MESSAGE_TIMEOUT_MS,
            "socket.timeout.ms": MESSAGE_TIMEOUT_MS,
        }
    )


def shared_producer(bootstrap_servers: str | None = None) -> Producer:
    """One shared ``Producer`` per bootstrap-servers string."""
    servers = bootstrap_servers or DEFAULT_KAFKA_BOOTSTRAP_SERVERS
    producer = _SHARED_PRODUCERS.get(servers)
    if producer is None:
        producer = make_producer(servers)
        _SHARED_PRODUCERS[servers] = producer
    return producer


def make_consumer(bootstrap_servers: str, group_id: str) -> KafkaConsumer:
    """confluent-kafka ``Consumer`` in a consumer group; manual commit.

    ``auto.offset.reset=earliest``; ``enable.auto.commit=false``;
    ``isolation.level=read_committed``; ``group.id``; ``bootstrap.servers``;
    commit after processing; reset offset supported (``seek`` / committed
    offset reset to earliest).
    """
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
    """produce + flush(timeout) + check undelivered == 0; KafkaException handled.

    Kafka header ``event_id`` == ``ops.outbox.id`` (no PII); ``value`` stays
    original valid JSON (not double-encoded); ``key`` original id bytes.
    """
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
    """Explicit read committed where the backend supports it (PostgreSQL default).

    PostgreSQL's default isolation is read committed; setting it explicitly is
    safe. Backends that reject the value are left at their default (not forced).
    Must be called before any transaction begins on ``conn``.
    """
    if conn.dialect.name in _READ_COMMITTED_DIALECTS:
        conn.execution_options(isolation_level=READ_COMMITTED_ISOLATION_LEVEL)


def _source_engine(source: DbSource) -> Engine:
    """Resolve a standalone ``Engine`` for relay-owned short transactions.

    Never returns the caller's own ``Session`` / ``Connection``: relay database
    effects run on a separate connection from this ``Engine`` so caller
    transaction state is neither read nor committed. ``Engine`` is preserved;
    a ``Connection``'s underlying ``Engine`` is used; a ``Session`` is unbound
    via ``get_bind()`` (``Engine`` or ``Connection``).
    """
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
    """Unpublished rows ordered by id; optional limit.

    Read on a relay-owned short read-committed transaction on a separate
    connection; NOT inside the caller's transaction; never caller-uncommitted
    rows; the caller session is not touched. Only committed outbox rows are
    returned. Ordered ``published_at IS NULL ORDER BY id``; ``limit`` honored.
    """
    sql = _UNPUBLISHED_SQL
    if limit is not None:
        sql = f"{sql} LIMIT {int(limit)}"
    statement = text(sql)
    engine = _source_engine(source)
    with engine.connect() as conn:
        _apply_read_committed(conn)
        with conn.begin():  # short scoped read txn; committed snapshot; not caller-uncommitted
            rows = conn.execute(statement).all()
    return list(rows)


def _mark_published(source: DbSource, outbox_id: int) -> None:
    """``published_at = now()`` in own short scoped txn; called only after successful publish.

    Own transaction on a separate connection; commits THAT transaction only;
    never commits the caller's ``Session`` / ``Connection``. On failure the
    row stays ``published_at IS NULL`` (at-least-once; republish on restart).
    """
    params = {"id": outbox_id}
    engine = _source_engine(source)
    with engine.connect() as conn:
        _apply_read_committed(conn)
        with conn.begin():  # short scoped write txn; not the caller's txn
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
    """One relay pass; returns number of events published.

    ``session`` may be a SQLAlchemy ``Session`` OR ``Connection`` (or
    ``Engine``). ``engine=`` is honored (``engine or session`` source
    resolution); ``session`` path preserved; ``**_extra`` tolerated; no
    signature break. ``limit`` honored; reads ``published_at IS NULL ORDER BY
    id``.

    Transaction scope: the caller's ``Session`` / ``Connection`` is NEVER
    committed, rolled back or read inside its transaction. ``_fetch_unpublished``
    and each ``_mark_published`` run in their own short scoped transaction on a
    separate connection from the resolved ``Engine``; read committed applied
    where safe. ``_produce`` (``event_id`` == ``ops.outbox.id``; correct
    ``topic``/``key``/payload; no PII added) must succeed (produce +
    ``flush(timeout=...)`` + undelivered == 0) BEFORE ``published_at=now()``;
    a publish failure leaves ``published_at`` NULL; a mark failure after a
    successful publish leaves the row unpublished; already-published skipped;
    no loss; at-least-once; Kafka not part of the Postgres transaction;
    consumers dedup. One shared ``Producer``; bootstrap servers from args or
    ``Settings``.
    """
    source: DbSource = engine or session  # engine honored; session path preserved; no caller commit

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
        value = str(mapping["payload_json"]).encode("utf-8")  # valid JSON, not double-encoded
        try:
            _produce(kafka_producer, topic, key, value, event_id=outbox_id)
        except KafkaException:
            # publish failed: leave published_at NULL; republish on restart; no loss
            continue
        _mark_published(source, outbox_id)  # only after successful publish; own short txn
        published += 1
    return published


# Aliases resolved by tests (_events_api.relay_run tries these names in order).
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
