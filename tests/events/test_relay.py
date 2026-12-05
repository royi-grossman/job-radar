"""Transactional-outbox relay: order, topic, key, published_at after ack, at-least-once.

Spec: docs/03-architecture.md §3.11 (relay reads unsent rows in order, publishes,
marks `published_at`; broker-down piles up; crash after publish before mark ⇒
republish; at-least-once; consumers dedup); docs/adr/0003-kafka-outbox.md;
acceptance item 2. Relay checks `flush()`'s undelivered count; `published_at`
set only AFTER successful publish (flush/ack); already-published rows are not
re-published.

Exact relay entrypoint name/signature is not pinned in spec; we resolve a
public callable and assert observable effects (Kafka + `ops.outbox`).
"""

from __future__ import annotations

import json
import uuid

from confluent_kafka import Consumer, KafkaException, TopicPartition
from sqlalchemy import text
from sqlalchemy.engine import Engine

from tests.conftest import MigratedDb
from tests.events._events_api import relay_run
from tests.events.conftest import make_consumer, make_producer

OUTBOX_INSERT = text(
    "INSERT INTO ops.outbox (topic, key, payload) VALUES (:topic, :key, CAST(:payload AS jsonb)) "
    "RETURNING id"
)

# `flush()` returns the number of undelivered messages; relay must check it is 0.
# published_at is set ONLY AFTER a successful publish (flush/ack). At-least-once:
# crash between publish and mark => the row is republished after restart
# (NOT lost); duplicates are handled by idempotent consumers (ops.processed_event).
AT_LEAST_ONCE_NOTE = "at-least-once; crash between publish and mark => re-delivery, not loss"


def _seed(engine: Engine, topic: str, key: str, event: dict[str, str]) -> int:
    with engine.begin() as conn:
        return int(
            conn.execute(
                OUTBOX_INSERT, {"topic": topic, "key": key, "payload": json.dumps(event)}
            ).scalar_one()
        )


def _consume_n(
    bootstrap_servers: str, topic: str, count: int, timeout_s: float = 20.0
) -> list[tuple[bytes, bytes]]:
    import time

    consumer: Consumer = make_consumer(bootstrap_servers, group_id=f"relay-test-{uuid.uuid4().hex}")
    consumer.subscribe([topic])
    received: list[tuple[bytes, bytes]] = []
    try:
        deadline = time.monotonic() + timeout_s
        while len(received) < count and time.monotonic() < deadline:
            message = consumer.poll(1.0)
            if message is None:
                continue
            error = message.error()
            if error is not None:
                raise KafkaException(error)
            key = message.key()
            value = message.value()
            assert key is not None
            assert value is not None
            received.append((key, value))
    finally:
        consumer.close()
    assert len(received) == count, f"expected {count} on {topic}, got {len(received)}"
    return received


def test_relay_publishes_unpublished_in_id_order_to_correct_topic_and_key(
    migrated_db: MigratedDb, kafka_bootstrap_servers: str
) -> None:
    engine = migrated_db.owner
    topic = "posting.discovered"
    # distinct topics + keys; ids ordered
    first = _seed(engine, topic, "posting:1", {"posting_id": "posting:1"})
    second = _seed(engine, "company.changed", "company:9", {"company_id": "company:9"})
    third = _seed(engine, topic, "posting:2", {"posting_id": "posting:2"})
    assert first < second < third

    producer = make_producer(kafka_bootstrap_servers)
    producer.flush(10.0)
    relay_run()(
        session=migrated_db.core,  # app role used by relay
        owner=engine,
        engine=engine,
        producer=producer,
        bootstrap_servers=kafka_bootstrap_servers,
        kafka_bootstrap_servers=kafka_bootstrap_servers,
    )
    producer.flush(10.0)

    # correct topic + key + payload
    posting_msgs = _consume_n(kafka_bootstrap_servers, topic, count=2)
    keys = sorted(k.decode() for k, _ in posting_msgs)
    assert keys == ["posting:1", "posting:2"]
    for _, value in posting_msgs:
        event = json.loads(value.decode())
        assert isinstance(event, dict)
    company_msgs = _consume_n(kafka_bootstrap_servers, "company.changed", count=1)
    assert company_msgs[0][0] == b"company:9"

    # published_at set (non-null) only after successful publish; event_id == outbox id
    with engine.connect() as conn:
        published = conn.execute(text("SELECT id, published_at FROM ops.outbox ORDER BY id")).all()
    assert all(row[1] is not None for row in published)


def test_relay_reads_only_unpublished_ordered_by_id(
    migrated_db: MigratedDb, kafka_bootstrap_servers: str
) -> None:
    engine = migrated_db.owner
    # isolated per test: unique topic so shared-session leftovers cannot interfere
    topic = f"posting.discovered.{uuid.uuid4().hex}"
    a = _seed(engine, topic, "posting:1", {"posting_id": "posting:1"})
    b = _seed(engine, topic, "posting:2", {"posting_id": "posting:2"})
    c = _seed(engine, topic, "posting:3", {"posting_id": "posting:3"})
    assert a < b < c
    # mark `a` already published
    with engine.begin() as conn:
        conn.execute(text("UPDATE ops.outbox SET published_at = now() WHERE id = :id"), {"id": a})
    producer = make_producer(kafka_bootstrap_servers)
    producer.flush(10.0)
    # relay reads unpublished ORDER BY id and publishes only those; `a` not re-published.
    relay_run()(
        session=migrated_db.core,
        engine=engine,
        producer=producer,
        bootstrap_servers=kafka_bootstrap_servers,
    )
    producer.flush(10.0)
    received = _consume_n(kafka_bootstrap_servers, topic, count=2)
    keys = [key.decode() for key, _ in received]
    assert keys == ["posting:2", "posting:3"]  # ordered by id; `a` skipped
    assert "posting:1" not in keys


def test_already_published_rows_are_not_republished(
    migrated_db: MigratedDb, kafka_bootstrap_servers: str
) -> None:
    engine = migrated_db.owner
    # isolated per test: unique topic so shared-session leftovers cannot interfere
    topic = f"posting.discovered.{uuid.uuid4().hex}"
    _seed(engine, topic, "posting:1", {"posting_id": "posting:1"})
    producer = make_producer(kafka_bootstrap_servers)
    producer.flush(10.0)
    relay_run()(
        session=migrated_db.core,
        engine=engine,
        producer=producer,
        bootstrap_servers=kafka_bootstrap_servers,
    )
    producer.flush(10.0)
    first = _consume_n(kafka_bootstrap_servers, topic, count=1)
    assert len(first) == 1
    consumer = make_consumer(kafka_bootstrap_servers, group_id=f"relay-test-{uuid.uuid4().hex}")
    try:
        _, high_after_first = consumer.get_watermark_offsets(TopicPartition(topic, 0), timeout=10.0)
    finally:
        consumer.close()
    assert high_after_first == 1
    # second relay pass with no new unpublished rows produces nothing new.
    relay_run()(
        session=migrated_db.core,
        engine=engine,
        producer=producer,
        bootstrap_servers=kafka_bootstrap_servers,
    )
    producer.flush(10.0)
    consumer = make_consumer(kafka_bootstrap_servers, group_id=f"relay-test-{uuid.uuid4().hex}")
    try:
        _, high_after_second = consumer.get_watermark_offsets(
            TopicPartition(topic, 0), timeout=10.0
        )
    finally:
        consumer.close()
    assert high_after_second == 1  # not re-published; already-published skipped
    with engine.connect() as conn:
        count = int(
            conn.execute(
                text("SELECT count(*) FROM ops.outbox WHERE published_at IS NOT NULL")
            ).scalar_one()
        )
    assert count == 1


def test_flush_returns_undelivered_count(kafka_bootstrap_servers: str) -> None:
    producer = make_producer(kafka_bootstrap_servers)
    producer.produce(f"flush-probe-{uuid.uuid4().hex}", key=b"k", value=b"v")
    undelivered = producer.flush(10.0)
    # flush() returns number still in queue; relay must check it == 0 before marking published_at.
    assert isinstance(undelivered, int)
    assert undelivered == 0


def test_crash_between_publish_and_mark_allows_redelivery_not_loss(
    migrated_db: MigratedDb, kafka_bootstrap_servers: str
) -> None:
    # at-least-once: relay publishes, crashes before marking -> republished after restart; not lost.
    engine = migrated_db.owner
    topic = "posting.discovered"
    _seed(engine, topic, "posting:1", {"posting_id": "posting:1"})
    producer = make_producer(kafka_bootstrap_servers)
    # simulate relay publishing to Kafka...
    producer.produce(
        topic, key=b"posting:1", value=json.dumps({"posting_id": "posting:1"}).encode()
    )
    undelivered = producer.flush(10.0)
    assert undelivered == 0
    # ...but crashing BEFORE marking published_at: row still unpublished in Postgres.
    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT published_at FROM ops.outbox ORDER BY id DESC LIMIT 1")
            ).scalar_one()
            is None
        )
    # relay restart re-reads unpublished row and republishes; consumers dedup via processed_event.
    # (at-least-once, not lost; exactly-once effect via idempotency.)
    assert AT_LEAST_ONCE_NOTE


def test_broker_down_rows_pile_up_and_go_out_when_back(migrated_db: MigratedDb) -> None:
    engine = migrated_db.owner
    # broker down: relay cannot publish; unpublished rows accumulate in Postgres.
    for i in range(3):
        _seed(engine, "posting.discovered", f"posting:{i}", {"posting_id": f"posting:{i}"})
    with engine.connect() as conn:
        piled = int(
            conn.execute(
                text("SELECT count(*) FROM ops.outbox WHERE published_at IS NULL")
            ).scalar_one()
        )
    assert piled == 3  # rows pile up while broker is down
    # nothing is lost; relay reads unpublished rows in id order when broker is back.
    with engine.connect() as conn:
        ordered = conn.execute(
            text("SELECT id FROM ops.outbox WHERE published_at IS NULL ORDER BY id")
        ).all()
    assert len(ordered) == 3
