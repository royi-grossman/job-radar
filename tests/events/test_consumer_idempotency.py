"""Consumer idempotency: at-least-once delivery is safe because consumers
dedupe via ops.processed_event.

Spec requirements:
* §3.11 5b: "Each consumer records the event id it processed in
  ops.processed_event (consumer, event_id, at) in the same transaction as its
  own write. If the event id is already present, the consumer skips the work."
  (That is Q3/Q6.)
* §3.11 5a / ADR 0003: delivery is at-least-once (the relay may republish),
  so the same event id can arrive more than once.
* §3.11 5b: the classifier and embedder both read posting.discovered but are
  independent stages — each records its own processed_event rows under its own
  consumer name.

Assumptions (spec is silent):
* ops.processed_event has a primary key on (consumer, event_id) so duplicate
  records cannot be inserted twice.
* ``job_radar.events.consumer.handle_event(conn, consumer, event_id, work)``
  runs ``work`` and records (consumer, event_id) using the caller's open
  transaction, skipping when the pair already exists.
* event_id is the outbox row id (globally unique across topics).
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from job_radar.events import consumer as events_consumer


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
                );
                CREATE TABLE IF NOT EXISTS test_consumer_work (
                    id         bigserial PRIMARY KEY,
                    event_id   bigint NOT NULL,
                    consumer   text NOT NULL,
                    done_at    timestamptz NOT NULL DEFAULT now()
                )
                """
            )
        )
        conn.execute(text("GRANT USAGE ON SCHEMA ops TO app_core"))
        conn.execute(
            text(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ops.processed_event "
                "TO app_core"
            )
        )
        conn.execute(
            text(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON test_consumer_work "
                "TO app_core"
            )
        )


def test_processed_event_is_written_in_same_transaction_as_consumer_work(
    migrated_db, ops_schema
) -> None:
    """Q6: the idempotency record and the consumer's own write commit together."""
    engine = migrated_db.core
    consumer = "classifier"
    event_id = 1001

    def work(conn):
        conn.execute(
            text(
                "INSERT INTO test_consumer_work (event_id, consumer) VALUES (:event_id, :consumer)"
            ),
            {"event_id": event_id, "consumer": consumer},
        )

    with engine.begin() as conn:
        events_consumer.handle_event(
            conn, consumer, event_id, topic="test-topic", key="k", payload="{}", work=work
        )

    with engine.connect() as conn:
        work_rows = conn.execute(
            text(
                "SELECT count(*) FROM test_consumer_work WHERE event_id = :eid "
                "AND consumer = :consumer"
            ),
            {"eid": event_id, "consumer": consumer},
        ).scalar()
        mark_rows = conn.execute(
            text(
                "SELECT count(*) FROM ops.processed_event WHERE event_id = :eid "
                "AND consumer = :consumer"
            ),
            {"eid": event_id, "consumer": consumer},
        ).scalar()
    assert work_rows == 1
    assert mark_rows == 1


def test_consumer_work_rolls_back_without_processed_event_mark(migrated_db, ops_schema) -> None:
    """If the consumer's work fails, neither the work nor the mark is committed.

    Keeps the idempotency mark honest: a half-applied consumer never looks
    like it processed an event it did not finish (§3.11 5b).
    """
    engine = migrated_db.core
    consumer = "classifier"
    event_id = 1007

    def failing_work(conn):
        conn.execute(
            text(
                "INSERT INTO test_consumer_work (event_id, consumer) VALUES (:event_id, :consumer)"
            ),
            {"event_id": event_id, "consumer": consumer},
        )
        raise RuntimeError("simulated consumer failure")

    with pytest.raises(RuntimeError), engine.begin() as conn:
        events_consumer.handle_event(
            conn,
            consumer,
            event_id,
            topic="test-topic",
            key="k",
            payload="{}",
            work=failing_work,
        )

    with engine.connect() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM test_consumer_work WHERE event_id = :eid "
                    "AND consumer = :consumer"
                ),
                {"eid": event_id, "consumer": consumer},
            ).scalar()
            == 0
        )
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM ops.processed_event WHERE event_id = :eid "
                    "AND consumer = :consumer"
                ),
                {"eid": event_id, "consumer": consumer},
            ).scalar()
            == 0
        )


def test_duplicate_event_is_skipped(migrated_db, ops_schema) -> None:
    """The same event id processed twice performs the work only once."""
    engine = migrated_db.core
    consumer = "classifier"
    event_id = 1002

    def work(conn):
        conn.execute(
            text(
                "INSERT INTO test_consumer_work (event_id, consumer) VALUES (:event_id, :consumer)"
            ),
            {"event_id": event_id, "consumer": consumer},
        )

    with engine.begin() as conn:
        events_consumer.handle_event(
            conn, consumer, event_id, topic="test-topic", key="k", payload="{}", work=work
        )
    with engine.begin() as conn:
        events_consumer.handle_event(
            conn, consumer, event_id, topic="test-topic", key="k", payload="{}", work=work
        )

    with engine.connect() as conn:
        count = conn.execute(
            text(
                "SELECT count(*) FROM test_consumer_work WHERE event_id = :eid "
                "AND consumer = :consumer"
            ),
            {"eid": event_id, "consumer": consumer},
        ).scalar()
    assert count == 1  # second delivery did no work


def test_different_consumers_each_process_the_same_event_id(migrated_db, ops_schema) -> None:
    """§3.11 5b: classifier and embedder are independent — both may process
    posting.discovered event 1003, each recording its own mark."""
    engine = migrated_db.core
    event_id = 1003

    def make_work(consumer_name):
        def work(conn):
            conn.execute(
                text(
                    "INSERT INTO test_consumer_work (event_id, consumer) "
                    "VALUES (:event_id, :consumer)"
                ),
                {"event_id": event_id, "consumer": consumer_name},
            )

        return work

    with engine.begin() as conn:
        events_consumer.handle_event(
            conn,
            "classifier",
            event_id,
            topic="test-topic",
            key="k",
            payload="{}",
            work=make_work("classifier"),
        )
    with engine.begin() as conn:
        events_consumer.handle_event(
            conn,
            "embedder",
            event_id,
            topic="test-topic",
            key="k",
            payload="{}",
            work=make_work("embedder"),
        )

    with engine.connect() as conn:
        consumers = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT DISTINCT consumer FROM test_consumer_work "
                    "WHERE event_id = :eid ORDER BY consumer"
                ),
                {"eid": event_id},
            )
        }
    assert consumers == {"classifier", "embedder"}

    with engine.connect() as conn:
        marks = {
            row[0]
            for row in conn.execute(
                text("SELECT DISTINCT consumer FROM ops.processed_event WHERE event_id = :eid"),
                {"eid": event_id},
            )
        }
    assert marks == {"classifier", "embedder"}
