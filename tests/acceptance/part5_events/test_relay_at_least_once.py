"""Relay: publish unsent outbox rows to Kafka, then mark them published_at.

Spec requirements:
* §3.11 5a: "A small relay process reads unsent outbox rows in order, publishes
  them to Kafka, and marks them published_at."
* §3.11 5a: "If the broker is down, rows pile up in the outbox and go out when
  it is back."
* §3.11 5a: "If the relay crashes after publishing but before marking a row
  sent, it publishes that row again after the restart. Events are delivered
  at least once, so consumers must handle duplicates."
* ADR 0003 (Why): dual-write safety — outbox row in the same Postgres
  transaction as the business data; the broker is the second, non-atomic hop.

Assumptions (spec is silent):
* The relay selects rows WHERE published_at IS NULL, ordered by id
  (insertion order).
* ``job_radar.events.relay.publish_pending(bind, producer)`` publishes each
  pending row to the row's topic with the row's key, using a confluent-kafka
  Producer, and marks published_at only after a successful produce. ``bind``
  is a SQLAlchemy engine or connection the relay opens its own transaction on.
* One relay instance is assumed; concurrent relays need row-level locking
  (see issues list, blind spot 19).
"""

from __future__ import annotations

from sqlalchemy import text

import pytest

try:
    from confluent_kafka import Producer
except ImportError:  # confluent-kafka not installed
    Producer = None

try:
    from job_radar.events import relay as events_relay
except ImportError:  # part 5 not implemented yet
    events_relay = None

from .conftest import consume_records  # noqa: PLC0415

requires_relay = pytest.mark.skipif(
    events_relay is None or Producer is None,
    reason="job_radar.events.relay not implemented yet (part 5) or confluent-kafka not installed",
)


@pytest.fixture
def ops_schema(migrated_db) -> None:
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ops.outbox (
                    id            bigserial PRIMARY KEY,
                    topic         text NOT NULL,
                    key           text NOT NULL,
                    payload       jsonb NOT NULL,
                    created_at    timestamptz NOT NULL DEFAULT now(),
                    published_at  timestamptz
                )
                """
            )
        )


@requires_relay
def test_relay_publishes_pending_rows_in_insertion_order(
    migrated_db, ops_schema, kafka_bootstrap, kafka_topic
) -> None:
    """Rows are published to Kafka in order and marked published_at."""
    engine = migrated_db.core
    keys = ["p-1", "p-2", "p-3"]
    with engine.begin() as conn:
        for position, key in enumerate(keys, start=1):
            conn.execute(
                text(
                    "INSERT INTO ops.outbox (topic, key, payload) "
                    "VALUES (:topic, :key, :payload)"
                ),
                {
                    "topic": kafka_topic,
                    "key": key,
                    "payload": f'{{"position": {position}}}',
                },
            )

    producer = Producer({"bootstrap.servers": kafka_bootstrap})
    events_relay.publish_pending(migrated_db.owner, producer)
    producer.flush(timeout=30)

    # All rows are now marked published.
    with migrated_db.owner.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT key, published_at FROM ops.outbox "
                "WHERE topic = :topic ORDER BY id"
            ),
            {"topic": kafka_topic},
        ).all()
    assert [row[0] for row in rows] == keys
    assert all(row[1] is not None for row in rows)

    # The messages arrived on the topic, in insertion order, with the same keys.
    messages = consume_records(
        kafka_bootstrap, kafka_topic, "test-relay-order", expected=3
    )
    assert [m.key().decode() for m in messages] == keys


@requires_relay
def test_broker_down_leaves_rows_unpublished(migrated_db, ops_schema) -> None:
    """§3.11 5a: when the broker is down, rows pile up and are not marked."""
    engine = migrated_db.core
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.outbox (topic, key, payload) "
                "VALUES (:topic, :key, :payload)"
            ),
            {
                "topic": "posting.discovered",
                "key": "p-while-down",
                "payload": '{}',
            },
        )

    dead_producer = Producer({"bootstrap.servers": "127.0.0.1:9"})
    # The relay must not mark rows it could not publish.
    events_relay.publish_pending(migrated_db.owner, dead_producer)

    with migrated_db.owner.connect() as conn:
        marked = conn.execute(
            text("SELECT count(*) FROM ops.outbox WHERE published_at IS NOT NULL")
        ).scalar()
    assert marked == 0

    with migrated_db.owner.connect() as conn:
        pending = conn.execute(
            text(
                "SELECT count(*) FROM ops.outbox WHERE published_at IS NULL"
            )
        ).scalar()
    assert pending == 1


@requires_relay
def test_unmarked_row_is_republished_after_restart(
    migrated_db, ops_schema, kafka_bootstrap, kafka_topic
) -> None:
    """§3.11 5a: at-least-once — republish rows published but never marked.

    Simulates a relay crash between the Kafka produce and the published_at
    update: an outbox row whose message is already on the topic but whose
    published_at is still NULL. After restart the relay republishes it, so the
    topic may contain a duplicate; consumers dedupe via ops.processed_event.
    """
    engine = migrated_db.core
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.outbox (topic, key, payload) "
                "VALUES (:topic, :key, :payload)"
            ),
            {
                "topic": kafka_topic,
                "key": "p-dup",
                "payload": '{"n": 1}',
            },
        )

    # Simulate the pre-crash publish: message is on Kafka, row is unmarked.
    producer = Producer({"bootstrap.servers": kafka_bootstrap})
    producer.produce(kafka_topic, key="p-dup", value='{"n": 1}')
    producer.flush(timeout=10)

    # Restart: the pending row is published again.
    events_relay.publish_pending(migrated_db.owner, producer)
    producer.flush(timeout=30)

    with migrated_db.owner.connect() as conn:
        marked = conn.execute(
            text(
                "SELECT count(*) FROM ops.outbox "
                "WHERE key = :key AND published_at IS NOT NULL"
            ),
            {"key": "p-dup"},
        ).scalar()
    assert marked == 1

    messages = consume_records(
        kafka_bootstrap, kafka_topic, "test-relay-dup", expected=2
    )
    assert len(messages) == 2  # same event delivered twice (at-least-once)
