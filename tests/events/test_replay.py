"""REAL replay test: `classifier` offset reset to earliest + `bypass_idempotency=True`.

Spec: docs/03-architecture.md §3.11 "Replay" + §5.7; docs/adr/0003-kafka-outbox.md;
acceptance item 10 + 5b-15. Replay is specified only for `classifier`. Reset
consumer-group offset to start (earliest) AND `handle_event(...,
bypass_idempotency=True)`. With bypass, an event already in `processed_event`
is processed AGAIN (not skipped) — effect re-applied. Without bypass, duplicate
is skipped. Old verdicts kept as history (NOT asserting the `classification`
table; not present in this scope). `replay-classifier` Makefile target existence is
NOT tested. This test is real (non-empty) and asserts BOTH bypass behavior AND
offset reset (re-consume from earliest), not just a flag.

Exact `handle_event` signature is not pinned in spec; observable effects asserted.
"""

from __future__ import annotations

import json
import time

from confluent_kafka import Consumer, KafkaException, TopicPartition
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.conftest import MigratedDb
from tests.events._events_api import handle_event
from tests.events.conftest import CONSUMER_GROUP_CLASSIFIER, make_consumer, make_producer

TOPIC_POSTING_DISCOVERED = "posting.discovered"
N_EVENTS = 5

OUTBOX_INSERT = text(
    "INSERT INTO ops.outbox (topic, key, payload) "
    "VALUES (:topic, :key, CAST(:payload AS jsonb)) RETURNING id"
)


def _apply(
    session: Session, consumer: str, event_id: int, name: str, *, bypass_idempotency: bool
) -> None:
    def own_write() -> None:
        session.execute(text("INSERT INTO core.company (name) VALUES (:n)"), {"n": name})

    handle_event()(
        session=session,
        consumer=consumer,
        event_id=event_id,
        own_write=own_write,
        handler=own_write,
        apply=own_write,
        bypass_idempotency=bypass_idempotency,
    )


def _processed_count(engine: Engine, consumer: str) -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(
                text("SELECT count(*) FROM ops.processed_event WHERE consumer = :c"),
                {"c": consumer},
            ).scalar_one()
        )


def _effect_count(engine: Engine, name: str) -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(
                text("SELECT count(*) FROM core.company WHERE name = :n"), {"n": name}
            ).scalar_one()
        )


def _consume_n(consumer: Consumer, count: int, timeout_s: float = 20.0) -> list[dict[str, object]]:
    received: list[dict[str, object]] = []
    deadline = time.monotonic() + timeout_s
    while len(received) < count and time.monotonic() < deadline:
        message = consumer.poll(1.0)
        if message is None:
            continue
        error = message.error()
        if error is not None:
            raise KafkaException(error)
        value = message.value()
        assert value is not None
        event = json.loads(value.decode())
        assert isinstance(event, dict)
        received.append(event)
    assert len(received) == count, f"expected {count} events, got {len(received)}"
    return received


def _event_id(event: dict[str, object]) -> int:
    raw = event["event_id"]
    assert isinstance(raw, int)
    return raw


def test_replay_classifier_offset_reset_earliest_and_bypass_idempotency(
    migrated_db: MigratedDb, kafka_bootstrap_servers: str
) -> None:
    engine = migrated_db.owner
    consumer_name = CONSUMER_GROUP_CLASSIFIER  # replay only `classifier`
    topic = TOPIC_POSTING_DISCOVERED
    partition = TopicPartition(topic, 0)

    # 1) seed N real events (event_id == ops.outbox.id) and produce them to Kafka.
    event_ids: list[int] = []
    producer = make_producer(kafka_bootstrap_servers)
    with engine.begin() as conn:
        for i in range(N_EVENTS):
            event_id = int(
                conn.execute(
                    OUTBOX_INSERT,
                    {
                        "topic": topic,
                        "key": f"posting:{i}",
                        "payload": json.dumps({"posting_id": f"posting:{i}"}),
                    },
                ).scalar_one()
            )
            event_ids.append(event_id)
    assert len(set(event_ids)) == N_EVENTS  # real events, not empty
    for i, event_id in enumerate(event_ids):
        producer.produce(
            topic,
            key=f"posting:{i}".encode(),
            value=json.dumps({"event_id": event_id, "posting_id": f"posting:{i}"}).encode(),
        )
    producer.flush(10.0)

    consumer = make_consumer(
        kafka_bootstrap_servers, group_id=consumer_name, auto_offset_reset="earliest"
    )
    consumer.subscribe([topic])
    try:
        # 2) first pass from earliest; process each once (no bypass); commit offset.
        first = _consume_n(consumer, N_EVENTS)
        assert [_event_id(e) for e in first] == event_ids  # re-consumed real events
        for event in first:
            with Session(engine) as session, session.begin():
                _apply(
                    session,
                    consumer_name,
                    _event_id(event),
                    "replay-effect",
                    bypass_idempotency=False,
                )
        consumer.commit(asynchronous=False)
        assert _processed_count(engine, consumer_name) == N_EVENTS
        assert _effect_count(engine, "replay-effect") == N_EVENTS  # applied once
        committed_after_first = {
            tp.partition: tp.offset for tp in consumer.committed([partition], timeout=10.0)
        }
        assert committed_after_first[0] == N_EVENTS

        # 3) WITHOUT bypass, a duplicate (already processed) is skipped...
        duplicate_event_id = event_ids[0]
        with Session(engine) as session, session.begin():
            _apply(
                session,
                consumer_name,
                duplicate_event_id,
                "replay-effect",
                bypass_idempotency=False,
            )
        assert _effect_count(engine, "replay-effect") == N_EVENTS  # unchanged; duplicate skipped

        # 4) RESET consumer-group offset to start (earliest).
        consumer.commit(offsets=[TopicPartition(topic, 0, 0)], asynchronous=False)
        committed_after_reset = {
            tp.partition: tp.offset for tp in consumer.committed([partition], timeout=10.0)
        }
        assert committed_after_reset[0] == 0  # reset to earliest, not just a flag
        consumer.seek(TopicPartition(topic, 0, 0))

        # 5) re-consume from earliest; with bypass_idempotency=True re-process already-processed.
        replayed = _consume_n(consumer, N_EVENTS)
        assert [_event_id(e) for e in replayed] == event_ids  # re-consumed from beginning
        for event in replayed:
            with Session(engine) as session, session.begin():
                _apply(
                    session,
                    consumer_name,
                    _event_id(event),
                    "replay-effect",
                    bypass_idempotency=True,
                )
        consumer.commit(asynchronous=False)

        # already in processed_event, but processed AGAIN (not skipped); effect re-applied.
        assert _effect_count(engine, "replay-effect") == 2 * N_EVENTS
        # processed_event rows not duplicated (ON CONFLICT DO NOTHING); no retention; history kept.
        assert _processed_count(engine, consumer_name) == N_EVENTS
    finally:
        consumer.close()


def test_replay_bypass_flag_changes_skip_behavior(migrated_db: MigratedDb) -> None:
    engine = migrated_db.owner
    consumer_name = CONSUMER_GROUP_CLASSIFIER
    with engine.begin() as conn:
        event_id = int(
            conn.execute(
                OUTBOX_INSERT,
                {"topic": TOPIC_POSTING_DISCOVERED, "key": "posting:x", "payload": "{}"},
            ).scalar_one()
        )
    # process once
    with Session(engine) as session, session.begin():
        _apply(session, consumer_name, event_id, "bypass-check", bypass_idempotency=False)
    assert _effect_count(engine, "bypass-check") == 1
    # without bypass -> skipped
    with Session(engine) as session, session.begin():
        _apply(session, consumer_name, event_id, "bypass-check", bypass_idempotency=False)
    assert _effect_count(engine, "bypass-check") == 1
    # with bypass -> processed again, effect re-applied
    with Session(engine) as session, session.begin():
        _apply(session, consumer_name, event_id, "bypass-check", bypass_idempotency=True)
    assert _effect_count(engine, "bypass-check") == 2


# Replay scope is `classifier`; no claim about `embedder`/`scorer` replay (spec gap).
