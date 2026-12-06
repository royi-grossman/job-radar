"""ConsumerRunner: dedup, commit after the database, versions (real Postgres and Kafka)."""

from collections.abc import Iterator

import pytest
from confluent_kafka import Producer
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from job_radar.events.api import (
    ConsumerRunner,
    ConsumerSpec,
    Event,
    EventSettings,
    Outcome,
    Topic,
    dlq_topic,
    ensure_topics,
    make_producer,
    relay_once,
)
from tests.conftest import MigratedDb
from tests.events.unit.kafka_util import committed_offset, move_committed_offset, read_topic
from tests.events.unit.pipeline import (
    company_count,
    consumer_name,
    processed,
    publish,
    step_until,
    topic_name,
    write_row_handler,
)

TOPIC = Topic.POSTING_CLASSIFIED


@pytest.fixture
def producer(event_settings: EventSettings) -> Producer:
    ensure_topics(event_settings, [TOPIC])
    return make_producer(event_settings)


@pytest.fixture
def runners() -> Iterator[list[ConsumerRunner]]:
    opened: list[ConsumerRunner] = []
    yield opened
    for runner in opened:
        runner.close()


def _runner(
    runners: list[ConsumerRunner],
    db: MigratedDb,
    settings: EventSettings,
    name: str,
    calls: list[Event] | None = None,
) -> ConsumerRunner:
    spec = ConsumerSpec(name, (TOPIC,), write_row_handler(calls))
    runner = ConsumerRunner(spec, db.core, settings)
    runners.append(runner)
    return runner


@pytest.mark.parametrize("name", ["classifier", "Classifier-v4", "classifier-4", "-v1", "a b-v1"])
def test_invalid_consumer_names_are_refused(name: str) -> None:
    with pytest.raises(ValueError, match="consumer name"):
        ConsumerSpec(name, (TOPIC,), write_row_handler())


def test_valid_consumer_name_is_accepted() -> None:
    assert ConsumerSpec("classifier-v4", (TOPIC,), write_row_handler()).name == "classifier-v4"


def test_processed_event_is_recorded_before_the_offset_moves(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    topic = topic_name(TOPIC, event_settings)
    (event_id,) = publish(migrated_db, event_settings, producer, TOPIC, ["k1"])
    seen: list[tuple[Event, int]] = []

    def handler(session: Session, event: Event) -> None:
        seen.append((event, committed_offset(event_settings, name, topic, 0)))

    spec = ConsumerSpec(name, (TOPIC,), handler)
    runner = ConsumerRunner(spec, migrated_db.core, event_settings)
    runners.append(runner)

    assert step_until(runner) is Outcome.PROCESSED

    message = next(m for m in read_topic(event_settings, topic))
    assert processed(migrated_db, name) == [event_id]
    (event, offset_inside_handler) = seen[0]
    assert offset_inside_handler < 0  # nothing committed yet
    assert (event.event_id, event.topic, event.key) == (event_id, TOPIC, "k1")
    assert event.payload["posting_id"] == 0
    assert event.timestamp_ms == message.timestamp_ms
    assert committed_offset(event_settings, name, topic, message.partition) == message.offset + 1


def test_handler_write_and_processed_row_commit_together(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    publish(migrated_db, event_settings, producer, TOPIC, ["a", "b", "c"])
    runner = _runner(runners, migrated_db, event_settings, name)
    outcomes = [step_until(runner) for _ in range(3)]
    assert outcomes == [Outcome.PROCESSED] * 3
    assert company_count(migrated_db) == 3
    assert len(processed(migrated_db, name)) == 3


def test_a_failing_handler_leaves_neither_its_write_nor_the_processed_row(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    publish(migrated_db, event_settings, producer, TOPIC, ["a"])

    def handler(session: Session, event: Event) -> None:
        write_row_handler()(session, event)
        raise RuntimeError("boom")

    runner = ConsumerRunner(ConsumerSpec(name, (TOPIC,), handler), migrated_db.core, event_settings)
    runners.append(runner)
    assert step_until(runner) is Outcome.DEAD_LETTERED
    assert company_count(migrated_db) == 0
    assert processed(migrated_db, name) == []


def test_a_repeated_event_id_is_handled_once_and_its_offset_is_committed(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    topic = topic_name(TOPIC, event_settings)
    publish(migrated_db, event_settings, producer, TOPIC, ["same"])
    with migrated_db.core.begin() as conn:
        conn.execute(text("UPDATE ops.outbox SET published_at = NULL"))
    relay_once(migrated_db.core, producer, event_settings)
    calls: list[Event] = []
    runner = _runner(runners, migrated_db, event_settings, name, calls)

    assert step_until(runner) is Outcome.PROCESSED
    assert step_until(runner) is Outcome.DUPLICATE

    assert len(calls) == 1
    assert company_count(migrated_db) == 1
    messages = read_topic(event_settings, topic)
    assert len(messages) == 2
    assert committed_offset(event_settings, name, topic, messages[0].partition) == 2


def test_messages_of_one_partition_reach_the_handler_in_offset_order(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    ids = publish(migrated_db, event_settings, producer, TOPIC, ["same"] * 6)
    calls: list[Event] = []
    runner = _runner(runners, migrated_db, event_settings, consumer_name(), calls)
    for _ in ids:
        step_until(runner)
    assert [c.event_id for c in calls] == ids
    assert [c.payload["posting_id"] for c in calls] == [0, 1, 2, 3, 4, 5]


def test_after_a_crash_the_reread_event_is_a_duplicate(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    topic = topic_name(TOPIC, event_settings)
    publish(migrated_db, event_settings, producer, TOPIC, ["k"])
    calls: list[Event] = []
    first = _runner(runners, migrated_db, event_settings, name, calls)
    assert step_until(first) is Outcome.PROCESSED
    first.close()
    (message,) = read_topic(event_settings, topic)
    move_committed_offset(event_settings, name, topic, message.partition, message.offset)

    second = _runner(runners, migrated_db, event_settings, name, calls)

    assert step_until(second) is Outcome.DUPLICATE
    assert len(calls) == 1
    assert company_count(migrated_db) == 1


def test_a_new_version_handles_every_event_again_and_keeps_the_old_rows(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    stem = consumer_name().removesuffix("-v1")
    ids = publish(migrated_db, event_settings, producer, TOPIC, ["a", "b", "c", "d"])
    v1 = _runner(runners, migrated_db, event_settings, f"{stem}-v1")
    for _ in ids:
        step_until(v1)
    before = processed(migrated_db, f"{stem}-v1")

    v2 = _runner(runners, migrated_db, event_settings, f"{stem}-v2")
    outcomes = [step_until(v2) for _ in ids]

    assert outcomes == [Outcome.PROCESSED] * 4
    assert processed(migrated_db, f"{stem}-v1") == before == sorted(ids)
    assert processed(migrated_db, f"{stem}-v2") == sorted(ids)
    assert company_count(migrated_db) == 8


def _down_error() -> OperationalError:
    return OperationalError(
        "SELECT 1", {}, Exception("database is down"), connection_invalidated=True
    )


def test_dependency_failure_pauses_without_commit_or_dead_letter_and_resumes(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    topic = topic_name(TOPIC, event_settings)
    (event_id,) = publish(migrated_db, event_settings, producer, TOPIC, ["k"])
    healthy = False
    broken = True
    calls: list[Event] = []

    def handler(session: Session, event: Event) -> None:
        calls.append(event)
        if broken:
            raise _down_error()
        write_row_handler()(session, event)

    runner = ConsumerRunner(
        ConsumerSpec(name, (TOPIC,), handler),
        migrated_db.core,
        event_settings,
        health_check=lambda: healthy,
    )
    runners.append(runner)

    assert step_until(runner) is Outcome.PAUSED
    assert [runner.step(timeout=0.2) for _ in range(3)] == [Outcome.PAUSED] * 3
    assert len(calls) == 1  # the handler is not called while paused
    assert processed(migrated_db, name) == []
    partition = read_topic(event_settings, topic)[0].partition
    assert committed_offset(event_settings, name, topic, partition) < 0
    assert read_topic(event_settings, dlq_topic(TOPIC, event_settings)) == []

    healthy = True
    broken = False
    assert step_until(runner) is Outcome.PROCESSED
    assert processed(migrated_db, name) == [event_id]
    assert company_count(migrated_db) == 1
    assert committed_offset(event_settings, name, topic, partition) == 1


def test_a_database_that_comes_back_lets_the_default_health_check_resume(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    publish(migrated_db, event_settings, producer, TOPIC, ["k"])
    broken = True

    def handler(session: Session, event: Event) -> None:
        if broken:
            raise _down_error()
        write_row_handler()(session, event)

    runner = ConsumerRunner(ConsumerSpec(name, (TOPIC,), handler), migrated_db.core, event_settings)
    runners.append(runner)
    assert step_until(runner) is Outcome.PAUSED
    broken = False
    assert step_until(runner, Outcome.PROCESSED) is Outcome.PROCESSED


def test_an_operational_error_on_a_healthy_database_counts_as_a_failed_attempt(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    (event_id,) = publish(migrated_db, event_settings, producer, TOPIC, ["k"])
    calls: list[Event] = []

    def handler(session: Session, event: Event) -> None:
        calls.append(event)
        raise OperationalError("SELECT 1", {}, Exception("value too wide for the column"))

    runner = ConsumerRunner(
        ConsumerSpec(name, (TOPIC,), handler),
        migrated_db.core,
        event_settings,
        health_check=lambda: True,
    )
    runners.append(runner)

    assert step_until(runner) is Outcome.DEAD_LETTERED
    assert len(calls) == event_settings.max_attempts
    (dead,) = read_topic(event_settings, dlq_topic(TOPIC, event_settings))
    assert int(dead.headers["event_id"]) == event_id
    assert dead.headers["error_type"] == b"OperationalError"
    assert processed(migrated_db, name) == []


def test_an_operational_error_while_the_health_check_fails_pauses_instead(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    publish(migrated_db, event_settings, producer, TOPIC, ["k"])
    calls: list[Event] = []

    def handler(session: Session, event: Event) -> None:
        calls.append(event)
        raise OperationalError("SELECT 1", {}, Exception("server closed the connection"))

    runner = ConsumerRunner(
        ConsumerSpec(name, (TOPIC,), handler),
        migrated_db.core,
        event_settings,
        health_check=lambda: False,
    )
    runners.append(runner)

    assert step_until(runner) is Outcome.PAUSED
    assert len(calls) == 1
    assert read_topic(event_settings, dlq_topic(TOPIC, event_settings)) == []
