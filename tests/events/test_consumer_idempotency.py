"""Idempotent consumer: `ops.processed_event`, same transaction, effectively-once.

Spec: docs/03-architecture.md §3.11 "Duplicates and idempotency" + §4.1
`ops.processed_event`; docs/adr/0003-kafka-outbox.md; acceptance item 6.
`handle_event` records `event_id` in `ops.processed_event(consumer, event_id,
at)` PK `(consumer,event_id)`, `at` timestamptz default now(), `event_id` =
`ops.outbox.id`, insert `ON CONFLICT DO NOTHING`, in the SAME transaction as
the consumer's own write; already-processed `(consumer,event_id)` => no-op;
consumer rollback => `processed_event` insert rolls back; at-least-once +
idempotent => effectively-once; `consumer` group name used; no retention.

Exact `handle_event` signature is not pinned in spec; we drive it by keyword
and assert observable effects (see blind-spot report).
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.conftest import MigratedDb
from tests.events._events_api import handle_event

CONSUMER = "classifier"
TOPIC_POSTING_DISCOVERED = "posting.discovered"

OUTBOX_INSERT = text(
    "INSERT INTO ops.outbox (topic, key, payload) VALUES (:topic, :key, '{}'::jsonb) RETURNING id"
)


def _seed_event(engine: Engine) -> int:
    """Insert an outbox row; return its id (== event_id)."""
    with engine.begin() as conn:
        return int(
            conn.execute(
                OUTBOX_INSERT, {"topic": TOPIC_POSTING_DISCOVERED, "key": "posting:1"}
            ).scalar_one()
        )


def _processed_count(engine: Engine, consumer: str, event_id: int) -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(
                text(
                    "SELECT count(*) FROM ops.processed_event WHERE consumer = :c AND event_id = :e"
                ),
                {"c": consumer, "e": event_id},
            ).scalar_one()
        )


def _own_write_count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM core.company")).scalar_one())


def _apply(
    session: Session,
    consumer: str,
    event_id: int,
    own_write: Callable[[], object],
    *,
    bypass_idempotency: bool = False,
) -> None:
    """Drive `handle_event`; own write + processed_event in the caller's transaction."""
    handle_event()(
        session=session,
        consumer=consumer,
        event_id=event_id,
        own_write=own_write,
        handler=own_write,
        apply=own_write,
        bypass_idempotency=bypass_idempotency,
    )


def test_duplicate_event_is_noop_for_already_processed_consumer_event(
    migrated_db: MigratedDb,
) -> None:
    engine = migrated_db.owner
    event_id = _seed_event(engine)
    calls = {"n": 0}

    with Session(engine) as session, session.begin():

        def first_write() -> None:
            calls["n"] += 1
            session.execute(text("INSERT INTO core.company (name) VALUES ('dup')"))

        _apply(session, CONSUMER, event_id, first_write)
    assert _processed_count(engine, CONSUMER, event_id) == 1
    assert _own_write_count(engine) == 1
    first_calls = calls["n"]

    # Duplicate event: re-processing is a no-op for already-processed (consumer, event_id).
    with Session(engine) as session, session.begin():

        def second_write() -> None:
            calls["n"] += 1
            session.execute(text("INSERT INTO core.company (name) VALUES ('dup')"))

        _apply(session, CONSUMER, event_id, second_write)
    assert _processed_count(engine, CONSUMER, event_id) == 1  # PK + ON CONFLICT DO NOTHING
    assert _own_write_count(engine) == 1  # own write NOT re-applied
    assert calls["n"] == first_calls  # handler skipped when already processed


def test_processed_event_recorded_in_same_transaction_as_own_write(migrated_db: MigratedDb) -> None:
    engine = migrated_db.owner
    event_id = _seed_event(engine)
    with Session(engine) as session, session.begin():
        session.execute(text("INSERT INTO core.company (name) VALUES ('in-txn')"))
        _apply(session, CONSUMER, event_id, lambda: None)
        # processed_event insert + own write are visible in the same transaction before commit
        in_txn = session.execute(
            text("SELECT count(*) FROM ops.processed_event WHERE consumer=:c AND event_id=:e"),
            {"c": CONSUMER, "e": event_id},
        ).scalar_one()
        own_in_txn = session.execute(
            text("SELECT count(*) FROM core.company WHERE name='in-txn'")
        ).scalar_one()
        assert int(in_txn) == 1
        assert int(own_in_txn) == 1
    assert _processed_count(engine, CONSUMER, event_id) == 1
    assert _own_write_count(engine) == 1


def test_consumer_rollback_rolls_back_processed_event_insert(migrated_db: MigratedDb) -> None:
    engine = migrated_db.owner
    event_id = _seed_event(engine)
    before = _own_write_count(engine)

    session = Session(engine)
    try:
        session.begin()
        _apply(
            session,
            CONSUMER,
            event_id,
            lambda: session.execute(text("INSERT INTO core.company (name) VALUES ('x')")),
        )
        assert (
            int(
                session.execute(
                    text(
                        "SELECT count(*) FROM ops.processed_event WHERE consumer=:c AND event_id=:e"
                    ),
                    {"c": CONSUMER, "e": event_id},
                ).scalar_one()
            )
            == 1
        )
        session.rollback()  # consumer rollback
    finally:
        session.close()
    # processed_event insert rolled back too; nothing committed.
    assert _processed_count(engine, CONSUMER, event_id) == 0
    assert _own_write_count(engine) == before


def test_at_least_once_plus_idempotent_is_effectively_once(migrated_db: MigratedDb) -> None:
    engine = migrated_db.owner
    event_id = _seed_event(engine)
    # Redelivery (relay can republish; at-least-once) applied repeatedly...
    for _ in range(3):
        with Session(engine) as session, session.begin():

            def own_write() -> None:
                session.execute(text("INSERT INTO core.company (name) VALUES ('effect')"))

            _apply(session, CONSUMER, event_id, own_write)
    # ...but only one processed_event row and effectively-once effect.
    assert _processed_count(engine, CONSUMER, event_id) == 1
    with engine.connect() as conn:
        effects = int(
            conn.execute(text("SELECT count(*) FROM core.company WHERE name='effect'")).scalar_one()
        )
    assert effects == 1


def test_consumer_name_is_used_and_processed_event_pk_is_consumer_event_id(
    migrated_db: MigratedDb,
) -> None:
    engine = migrated_db.owner
    event_id = _seed_event(engine)
    with Session(engine) as session, session.begin():
        _apply(session, "classifier", event_id, lambda: None)
    with Session(engine) as session, session.begin():
        _apply(session, "embedder", event_id, lambda: None)
    # same event_id, different consumer => separate rows (PK (consumer, event_id)); no retention.
    assert _processed_count(engine, "classifier", event_id) == 1
    assert _processed_count(engine, "embedder", event_id) == 1
    with engine.connect() as conn:
        total = int(
            conn.execute(
                text("SELECT count(*) FROM ops.processed_event WHERE event_id=:e"), {"e": event_id}
            ).scalar_one()
        )
    assert total == 2


def test_on_conflict_do_nothing_db_invariant(migrated_db: MigratedDb) -> None:
    # Pure DB invariant, independent of `handle_event` call shape.
    engine = migrated_db.owner
    event_id = _seed_event(engine)
    insert = text(
        "INSERT INTO ops.processed_event (consumer, event_id) "
        "VALUES (:c, :e) ON CONFLICT DO NOTHING"
    )
    with engine.begin() as conn:
        conn.execute(insert, {"c": CONSUMER, "e": event_id})
    with engine.begin() as conn:  # second insert on PK -> no error, no duplicate
        conn.execute(insert, {"c": CONSUMER, "e": event_id})
    assert _processed_count(engine, CONSUMER, event_id) == 1
    # no retention: nothing purges processed_event rows
    with engine.connect() as conn:
        assert int(conn.execute(text("SELECT count(*) FROM ops.processed_event")).scalar_one()) == 1
