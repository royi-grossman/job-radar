"""Retry / DLQ: `work`, 3 attempts (savepoint per attempt), `<topic>.dlq`, retire.

Spec: docs/03-architecture.md §3.11 "Events that fail three times go to
`<topic>.dlq`... not retried automatically; you inspect it and decide";
docs/adr/0003-kafka-outbox.md; acceptance items 8,9. `work` attempts a failing
handler up to 3 times (savepoint per attempt); on 3rd failure produce
`<topic>.dlq`, then mark `processed_event` (retired) so it's not reprocessed;
consumer rolls back own write then commits DLQ-retire; no infinite loop; no
auto-retry after DLQ; consumer continues. DLQ produced NOT inside the DB
transaction that gets rolled back. DLQ message carries original payload +
error/attempt info (no PII added); `<topic>.dlq` naming. Spec is silent on
savepoint+retry details (see acceptance §2.3 + blind spots).

Exact `work` signature is not pinned in spec; observable effects are asserted.
"""

from __future__ import annotations

import json
import time
import uuid

from confluent_kafka import KafkaException, Producer
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.conftest import MigratedDb
from tests.events._events_api import work
from tests.events.conftest import make_consumer, make_producer
from tests.events.test_topics import dlq_topic

CONSUMER = "classifier"
TOPIC = "posting.discovered"

OUTBOX_INSERT = text(
    "INSERT INTO ops.outbox (topic, key, payload) "
    "VALUES (:topic, :key, CAST(:payload AS jsonb)) RETURNING id"
)

PII_KEYS: frozenset[str] = frozenset(
    {"name", "email", "phone", "person", "person_ref", "name_enc", "body_text", "raw"}
)


def _seed_event(engine: Engine, event: dict[str, str]) -> int:
    with engine.begin() as conn:
        return int(
            conn.execute(
                OUTBOX_INSERT, {"topic": TOPIC, "key": "posting:1", "payload": json.dumps(event)}
            ).scalar_one()
        )


def _count(engine: Engine, sql: str, params: dict[str, object]) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(sql), params).scalar_one())


def _work_call(
    session: Session,
    event_id: int,
    handler: object,
    producer: Producer,
    payload: dict[str, str],
    key: str = "posting:1",
) -> None:
    work()(
        session=session,
        consumer=CONSUMER,
        event_id=event_id,
        topic=TOPIC,
        key=key,
        payload=payload,
        handler=handler,
        apply=handler,
        own_write=handler,
        producer=producer,
        max_attempts=3,
    )


def _consume_one(
    bootstrap_servers: str, topic: str, timeout_s: float = 20.0
) -> tuple[bytes, bytes]:
    consumer = make_consumer(bootstrap_servers, group_id=f"dlq-test-{uuid.uuid4().hex}")
    consumer.subscribe([topic])
    try:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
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
            return key, value
    finally:
        consumer.close()
    raise AssertionError(f"no message on {topic} within {timeout_s}s")


def test_work_three_attempts_then_dlq_and_retire(
    migrated_db: MigratedDb, kafka_bootstrap_servers: str
) -> None:
    engine = migrated_db.owner
    event = {"posting_id": "posting:1"}
    event_id = _seed_event(engine, event)
    attempts = {"n": 0}
    producer = make_producer(kafka_bootstrap_servers)
    with Session(engine) as session:

        def failing_handler() -> None:
            attempts["n"] += 1
            # consumer's own write inside attempt -> must be rolled back (savepoint per attempt)
            session.execute(text("INSERT INTO core.company (name) VALUES ('x')"))
            raise RuntimeError("handler boom")

        _work_call(session, event_id, failing_handler, producer, event)
    undelivered = producer.flush(10.0)
    assert undelivered == 0

    # attempted up to 3 times; no infinite loop
    assert attempts["n"] == 3
    # consumer own write rolled back
    assert _count(engine, "SELECT count(*) FROM core.company", {}) == 0
    # DLQ-retire committed: processed_event marked retired so it's not reprocessed
    assert (
        _count(
            engine,
            "SELECT count(*) FROM ops.processed_event WHERE consumer=:c AND event_id=:e",
            {"c": CONSUMER, "e": event_id},
        )
        == 1
    )

    # <topic>.dlq message exists (produced NOT inside the rolled-back DB transaction)
    dlq_key, dlq_value = _consume_one(kafka_bootstrap_servers, dlq_topic(TOPIC))
    assert dlq_key == b"posting:1"
    dead = json.loads(dlq_value.decode())
    assert isinstance(dead, dict)
    # original payload + error/attempt info; no PII added
    rendered = dlq_value.decode().lower()
    original = json.dumps(event).lower()
    assert original in rendered or all(v.lower() in rendered for v in event.values())
    assert "boom" in rendered or "error" in rendered
    assert "attempt" in rendered or "attempts" in rendered or "3" in rendered
    for pii in PII_KEYS:
        assert pii not in rendered


def test_no_auto_retry_after_dlq_and_consumer_continues(
    migrated_db: MigratedDb, kafka_bootstrap_servers: str
) -> None:
    engine = migrated_db.owner
    event_id = _seed_event(engine, {"posting_id": "posting:1"})
    attempts = {"n": 0}

    def failing_handler() -> None:
        attempts["n"] += 1
        raise RuntimeError("boom")

    producer = make_producer(kafka_bootstrap_servers)
    with Session(engine) as session:
        _work_call(session, event_id, failing_handler, producer, {"posting_id": "posting:1"})
    producer.flush(10.0)
    after_first = attempts["n"]
    assert after_first == 3

    # consumer continues; reprocessing the dead-lettered event does NOT retry automatically.
    with Session(engine) as session:
        _work_call(session, event_id, failing_handler, producer, {"posting_id": "posting:1"})
    producer.flush(10.0)
    assert attempts["n"] == after_first  # no auto-retry after DLQ; already-retired event skipped
    assert (
        _count(
            engine,
            "SELECT count(*) FROM ops.processed_event WHERE consumer=:c AND event_id=:e",
            {"c": CONSUMER, "e": event_id},
        )
        == 1
    )


def test_dlq_produced_outside_db_transaction(
    migrated_db: MigratedDb, kafka_bootstrap_servers: str
) -> None:
    engine = migrated_db.owner
    event_id = _seed_event(engine, {"posting_id": "posting:1"})

    def failing_handler() -> None:
        raise RuntimeError("boom")

    producer = make_producer(kafka_bootstrap_servers)
    with Session(engine) as session:
        _work_call(session, event_id, failing_handler, producer, {"posting_id": "posting:1"})
    producer.flush(10.0)
    # Even though own-write DB transaction is rolled back, DLQ message is on Kafka.
    _consume_one(kafka_bootstrap_servers, dlq_topic(TOPIC))
    assert _count(engine, "SELECT count(*) FROM core.company", {}) == 0
