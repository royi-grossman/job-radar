"""Poison events, malformed messages, the dead-letter streak and a missing dead-letter topic."""

import logging
from collections.abc import Iterator
from dataclasses import replace

import pytest
from confluent_kafka import Producer
from sqlalchemy.orm import Session

from job_radar.events.api import (
    ConsumerRunner,
    ConsumerSpec,
    Event,
    EventSettings,
    Handler,
    Outcome,
    Topic,
    dlq_topic,
    ensure_topics,
    kafka_topic,
    make_producer,
)
from tests.conftest import MigratedDb
from tests.events.unit.kafka_util import committed_offset, create_topics, read_topic
from tests.events.unit.pipeline import (
    company_count,
    consumer_name,
    processed,
    publish,
    step_until,
    write_row_handler,
)

TOPIC = Topic.POSTING_CLASSIFIED


@pytest.fixture
def producer(event_settings: EventSettings) -> Producer:
    ensure_topics(event_settings)
    return make_producer(event_settings)


@pytest.fixture
def runners() -> Iterator[list[ConsumerRunner]]:
    opened: list[ConsumerRunner] = []
    yield opened
    for runner in opened:
        runner.close()


def _open(
    runners: list[ConsumerRunner],
    db: MigratedDb,
    settings: EventSettings,
    handler: Handler,
    *,
    healthy: list[bool] | None = None,
) -> tuple[ConsumerRunner, str]:
    spec = ConsumerSpec(consumer_name(), (TOPIC,), handler)
    check = None if healthy is None else (lambda: healthy[0])
    runner = ConsumerRunner(spec, db.core, settings, health_check=check)
    runners.append(runner)
    return runner, spec.name


def test_poison_event_is_tried_max_attempts_times_then_dead_lettered(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    ids = publish(migrated_db, event_settings, producer, TOPIC, ["k", "k"])  # one partition
    calls: list[int] = []

    def handler(session: Session, event: Event) -> None:
        calls.append(event.event_id)
        if event.payload["posting_id"] == 0:
            raise ValueError("cannot read this posting")
        write_row_handler()(session, event)

    runner, name = _open(runners, migrated_db, event_settings, handler)
    name = name

    assert step_until(runner) is Outcome.DEAD_LETTERED
    assert calls == [ids[0]] * event_settings.max_attempts

    (dead,) = read_topic(event_settings, dlq_topic(TOPIC, event_settings))
    original = min(
        read_topic(event_settings, kafka_topic(TOPIC, event_settings)), key=lambda m: m.offset
    )
    assert dead.key == "k"
    assert dead.value == original.value
    assert int(dead.headers["event_id"]) == ids[0]
    assert b"cannot read this posting" in dead.headers["error"]
    assert dead.headers["error_type"] == b"ValueError"
    assert dead.headers["consumer"] == name.encode()
    assert dead.headers["attempts"] == str(event_settings.max_attempts).encode()
    assert processed(migrated_db, name) == []
    topic = kafka_topic(TOPIC, event_settings)
    assert committed_offset(event_settings, name, topic, original.partition) == original.offset + 1

    assert step_until(runner) is Outcome.PROCESSED
    assert processed(migrated_db, name) == [ids[1]]


def test_a_handler_that_fails_once_and_then_works_is_processed(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    publish(migrated_db, event_settings, producer, TOPIC, ["k"])
    calls: list[int] = []

    def handler(session: Session, event: Event) -> None:
        calls.append(event.event_id)
        if len(calls) == 1:
            write_row_handler()(session, event)
            raise ValueError("first attempt fails")
        write_row_handler()(session, event)

    runner, _ = _open(runners, migrated_db, event_settings, handler)
    assert step_until(runner) is Outcome.PROCESSED
    assert len(calls) == 2
    assert company_count(migrated_db) == 1  # the failed attempt's write was rolled back
    assert read_topic(event_settings, dlq_topic(TOPIC, event_settings)) == []


def test_events_without_a_valid_id_header_or_json_value_are_dead_lettered_unhandled(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    topic = kafka_topic(TOPIC, event_settings)
    calls: list[Event] = []
    runner, name = _open(runners, migrated_db, event_settings, write_row_handler(calls))
    raw = Producer({"bootstrap.servers": event_settings.kafka_bootstrap_servers})
    raw.produce(topic, key=b"k", value=b'{"v":1}')  # no event_id header
    raw.produce(topic, key=b"k", value=b"not json", headers=[("event_id", b"7")])
    raw.produce(topic, key=b"k", value=b"[1,2]", headers=[("event_id", b"8")])
    raw.produce(topic, key=b"k", value=b'{"v":1}', headers=[("event_id", b"seven")])
    assert raw.flush(15) == 0

    outcomes = [step_until(runner) for _ in range(4)]

    assert outcomes == [Outcome.DEAD_LETTERED] * 4
    assert calls == []
    dead = read_topic(event_settings, dlq_topic(TOPIC, event_settings))
    assert len(dead) == 4
    assert all(b"malformed" in m.headers["error"] for m in dead)
    messages = read_topic(event_settings, topic)
    last = max(messages, key=lambda m: (m.partition, m.offset))
    assert committed_offset(event_settings, name, topic, last.partition) > 0


def test_too_many_dead_letters_in_a_row_pause_the_runner(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = replace(event_settings, dead_letter_streak_limit=3, max_attempts=1)
    calls: list[int] = []
    poison: set[int] = set()

    def handler(session: Session, event: Event) -> None:
        calls.append(event.event_id)
        if event.event_id in poison:
            raise ValueError("poison")
        write_row_handler()(session, event)

    runner, name = _open(runners, migrated_db, settings, handler)
    poison = set(publish(migrated_db, settings, producer, TOPIC, ["k", "k", "k"]))
    with caplog.at_level(logging.ERROR, logger="job_radar.events"):
        outcomes = [step_until(runner) for _ in range(3)]
    assert outcomes == [Outcome.DEAD_LETTERED] * 3
    assert "ALERT" in caplog.text
    assert name in caplog.text

    first_three = list(calls)
    publish(migrated_db, settings, producer, TOPIC, ["k", "k"])
    assert [runner.step(timeout=0.3) for _ in range(5)] == [Outcome.PAUSED] * 5
    assert calls == first_three == sorted(poison)
    assert len(read_topic(settings, dlq_topic(TOPIC, settings))) == 3


def test_a_good_event_between_dead_letters_resets_the_count(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    settings = replace(event_settings, dead_letter_streak_limit=2, max_attempts=1)

    def handler(session: Session, event: Event) -> None:
        if event.payload["posting_id"] % 2 == 0:
            raise ValueError("poison")
        write_row_handler()(session, event)

    runner, _ = _open(runners, migrated_db, settings, handler)
    publish(migrated_db, settings, producer, TOPIC, ["k"] * 5)  # one partition, in order
    outcomes = [step_until(runner) for _ in range(5)]
    assert outcomes == [
        Outcome.DEAD_LETTERED,
        Outcome.PROCESSED,
        Outcome.DEAD_LETTERED,
        Outcome.PROCESSED,
        Outcome.DEAD_LETTERED,
    ]
    assert runner.step(timeout=0.3) is Outcome.IDLE


def test_a_missing_dead_letter_topic_pauses_and_the_event_is_dead_lettered_once_it_exists(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    runners: list[ConsumerRunner],
) -> None:
    topic = kafka_topic(TOPIC, event_settings)
    create_topics(event_settings, {topic: 1})
    producer = make_producer(event_settings)
    ids = publish(migrated_db, event_settings, producer, TOPIC, ["k", "k"])
    healthy = [False]

    def handler(session: Session, event: Event) -> None:
        if event.payload["posting_id"] == 0:
            raise ValueError("poison")
        write_row_handler()(session, event)

    runner, name = _open(runners, migrated_db, event_settings, handler, healthy=healthy)
    name = name

    assert step_until(runner) is Outcome.PAUSED
    assert committed_offset(event_settings, name, topic, 0) < 0

    create_topics(event_settings, {dlq_topic(TOPIC, event_settings): 1})
    healthy[0] = True
    assert step_until(runner, Outcome.DEAD_LETTERED) is Outcome.DEAD_LETTERED
    assert step_until(runner) is Outcome.PROCESSED
    (dead,) = read_topic(event_settings, dlq_topic(TOPIC, event_settings))
    assert int(dead.headers["event_id"]) == ids[0]
    assert committed_offset(event_settings, name, topic, 0) == 2
