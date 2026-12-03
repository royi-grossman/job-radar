"""Dead letter queue: events failing three times go to <topic>.dlq.

Spec requirements:
* §3.11 5b / ADR 0003: "Events that fail three times go to <topic>.dlq,
  shown on the Sources screen. A dead-lettered event is not retried
  automatically; you inspect it and decide." (Q7.)
* §3.11 5b: idempotency — after three failures the event must not be
  retried by the consumer, which means it is marked in ops.processed_event
  (or otherwise retired) so a restart does not restart the failure count.

Assumptions (spec is silent):
* ``job_radar.events.consumer.handle_event(conn, consumer, event_id, topic,
  key, payload, work)`` retries ``work`` up to 3 times; on the third failure
  it produces an envelope to ``<topic>.dlq`` (original topic/key/payload plus
  failure reason) and records the event as processed so it is never retried
  automatically.
* The DLQ envelope is JSON with at least ``original_topic``, ``key``,
  ``payload`` and ``failure_reason``.
* DLQ topic naming: f"{topic}.dlq" (§3.11 5b).
"""

from __future__ import annotations

from sqlalchemy import text

import pytest

try:
    from confluent_kafka import Producer
except ImportError:  # confluent-kafka not installed
    Producer = None

try:
    from job_radar.events import consumer as events_consumer
except ImportError:  # part 5 not implemented yet
    events_consumer = None

from .conftest import consume_records  # noqa: PLC0415

requires_consumer = pytest.mark.skipif(
    events_consumer is None or Producer is None,
    reason="job_radar.events.consumer not implemented yet (part 5) or confluent-kafka not installed",
)


@pytest.fixture
def ops_schema(migrated_db) -> None:
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ops.processed_event (
                    consumer  text NOT NULL,
                    event_id  bigint NOT NULL,
                    at        timestamptz NOT NULL DEFAULT now(),
                    PRIMARY KEY (consumer, event_id)
                )
                """
            )
        )


@requires_consumer
def test_event_failing_three_times_goes_to_dlq(
    migrated_db, ops_schema, kafka_bootstrap, kafka_topic
) -> None:
    """Q7: three failed attempts → the event lands on <topic>.dlq."""
    engine = migrated_db.core
    consumer = "classifier"
    event_id = 2001
    topic = kafka_topic
    dlq_topic = f"{topic}.dlq"

    attempts = {"n": 0}

    def failing_work(conn):
        attempts["n"] += 1
        raise RuntimeError("simulated transient consumer failure")

    producer = Producer({"bootstrap.servers": kafka_bootstrap})
    with engine.begin() as conn:
        events_consumer.handle_event(
            conn,
            consumer=consumer,
            event_id=event_id,
            topic=topic,
            key="p-2001",
            payload='{"posting_id": "p-2001"}',
            work=failing_work,
        )
    producer.flush(timeout=30)

    # The dead-lettered message is on the dlq topic with the original payload.
    messages = consume_records(
        kafka_bootstrap, dlq_topic, "test-dlq-1", expected=1, timeout=30.0
    )
    import json

    envelope = json.loads(messages[0].value().decode())
    assert envelope["original_topic"] == topic
    assert envelope["key"] == "p-2001"
    assert envelope["payload"] == {"posting_id": "p-2001"}
    assert "failure_reason" in envelope
    assert attempts["n"] == 3  # exactly three attempts, no more


@requires_consumer
def test_dead_lettered_event_is_not_retried_automatically(
    migrated_db, ops_schema, kafka_bootstrap, kafka_topic
) -> None:
    """After the DLQ the consumer does not attempt the event again."""
    engine = migrated_db.core
    consumer = "embedder"
    event_id = 2002
    topic = kafka_topic

    attempts = {"n": 0}

    def always_failing(conn):
        attempts["n"] += 1
        raise RuntimeError("poison pill")

    producer = Producer({"bootstrap.servers": kafka_bootstrap})
    # First delivery: 3 attempts → DLQ.
    with engine.begin() as conn:
        events_consumer.handle_event(
            conn,
            consumer=consumer,
            event_id=event_id,
            topic=topic,
            key="p-2002",
            payload='{}',
            work=always_failing,
        )
    # A second delivery of the same event id (replay or restart): no work at
    # all — it is already retired.
    with engine.begin() as conn:
        events_consumer.handle_event(
            conn,
            consumer=consumer,
            event_id=event_id,
            topic=topic,
            key="p-2002",
            payload='{}',
            work=always_failing,
        )
    producer.flush(timeout=30)

    assert attempts["n"] == 3  # never a 4th attempt

    with engine.connect() as conn:
        mark = conn.execute(
            text(
                "SELECT count(*) FROM ops.processed_event WHERE event_id = :eid "
                "AND consumer = :consumer"
            ),
            {"eid": event_id, "consumer": consumer},
        ).scalar()
    assert mark == 1  # retired, not left pending
