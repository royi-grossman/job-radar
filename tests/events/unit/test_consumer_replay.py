"""The replay flag: events older than a consumer version's first run are being caught up."""

from collections.abc import Iterator

import pytest
from confluent_kafka import Producer
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.api import (
    ConsumerRunner,
    ConsumerSpec,
    Event,
    EventSettings,
    Outcome,
    Topic,
    enqueue,
    ensure_topics,
    make_producer,
    relay_once,
)
from tests.conftest import MigratedDb
from tests.events.unit.pipeline import consumer_name, step_until

TOPIC = Topic.POSTING_CLASSIFIED


@pytest.fixture
def producer(event_settings: EventSettings) -> Producer:
    ensure_topics(event_settings, [TOPIC, Topic.LEAD_RANKED])
    return make_producer(event_settings)


@pytest.fixture
def runners() -> Iterator[list[ConsumerRunner]]:
    opened: list[ConsumerRunner] = []
    yield opened
    for runner in opened:
        runner.close()


def _enqueue_at(db: MigratedDb, offset_sql: str, *, replay: bool = False) -> int:
    """One event whose created_at is ``now() + offset_sql`` (set before it is relayed)."""
    with Session(db.core) as session:
        event_id = enqueue(session, TOPIC, "k", {"posting_id": 1}, replay=replay)
        session.commit()
    with db.owner.begin() as conn:
        conn.execute(
            text(
                f"UPDATE ops.outbox SET created_at = now() + interval '{offset_sql}' WHERE id = :i"
            ),
            {"i": event_id},
        )
    return event_id


def _run(
    runners: list[ConsumerRunner],
    db: MigratedDb,
    settings: EventSettings,
    name: str,
    seen: dict[int, Event],
) -> ConsumerRunner:
    def handler(session: Session, event: Event) -> None:
        seen[event.event_id] = event

    runner = ConsumerRunner(ConsumerSpec(name, (TOPIC,), handler), db.core, settings)
    runners.append(runner)
    return runner


def test_events_older_than_the_first_run_of_the_version_are_replay(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    with migrated_db.owner.begin() as conn:  # the version first ran one hour ago
        conn.execute(
            text(
                "INSERT INTO ops.processed_event (consumer, event_id, at) "
                "VALUES (:c, 900, now() - interval '1 hour'), (:c, 901, now())"
            ),
            {"c": name},
        )
    old = _enqueue_at(migrated_db, "-2 hours")
    new = _enqueue_at(migrated_db, "-10 minutes")
    flagged = _enqueue_at(migrated_db, "-10 minutes", replay=True)
    assert relay_once(migrated_db.core, producer, event_settings).failed_id is None
    seen: dict[int, Event] = {}
    runner = _run(runners, migrated_db, event_settings, name, seen)

    for _ in range(3):
        assert step_until(runner) is Outcome.PROCESSED

    assert seen[old].replay is True
    assert seen[new].replay is False
    assert seen[flagged].replay is True  # the payload already said so


def test_a_version_that_never_ran_treats_older_events_as_replay(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    before = _enqueue_at(migrated_db, "-1 minute")
    after = _enqueue_at(migrated_db, "+1 hour")
    assert relay_once(migrated_db.core, producer, event_settings).failed_id is None
    seen: dict[int, Event] = {}
    runner = _run(runners, migrated_db, event_settings, consumer_name(), seen)

    for _ in range(2):
        assert step_until(runner) is Outcome.PROCESSED

    assert seen[before].replay is True
    assert seen[after].replay is False


def test_a_handler_passes_the_flag_on_to_the_events_it_emits(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    _enqueue_at(migrated_db, "-1 hour")
    assert relay_once(migrated_db.core, producer, event_settings).failed_id is None

    def handler(session: Session, event: Event) -> None:
        enqueue(session, Topic.LEAD_RANKED, event.key, {"posting_id": 1}, replay=event.replay)

    runner = ConsumerRunner(
        ConsumerSpec(consumer_name(), (TOPIC,), handler), migrated_db.core, event_settings
    )
    runners.append(runner)
    assert step_until(runner) is Outcome.PROCESSED

    with migrated_db.owner.connect() as conn:
        emitted = conn.execute(
            text("SELECT payload FROM ops.outbox WHERE topic = 'lead.ranked'")
        ).scalar_one()
    assert emitted == {"v": 1, "replay": True, "posting_id": 1}
