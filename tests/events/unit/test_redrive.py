"""redrive: dead letters go back to their topic and are handled again (real Kafka and Postgres)."""

import os
import subprocess
import sys
import time
from collections.abc import Iterator

import pytest
from confluent_kafka import Consumer, Producer, TopicPartition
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
    kafka_topic,
    make_producer,
    redrive,
)
from tests.conftest import MigratedDb
from tests.events.unit.kafka_util import read_topic
from tests.events.unit.pipeline import (
    company_count,
    consumer_name,
    processed,
    publish,
    step_until,
    write_row_handler,
)

TOPIC = Topic.POSTING_DISCOVERED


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


def test_dead_letters_are_republished_and_handled_by_the_fixed_consumer(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    ids = publish(migrated_db, event_settings, producer, TOPIC, ["k", "k"])
    broken = True

    def fragile(session: Session, event: Event) -> None:
        if broken and event.payload["posting_id"] == 0:
            raise ValueError("bug in the handler")
        write_row_handler()(session, event)

    spec_a = ConsumerSpec(consumer_name(), (TOPIC,), fragile)
    spec_b = ConsumerSpec(consumer_name(), (TOPIC,), write_row_handler())
    a = ConsumerRunner(spec_a, migrated_db.core, event_settings)
    b = ConsumerRunner(spec_b, migrated_db.core, event_settings)
    runners.extend([a, b])
    assert step_until(a) is Outcome.DEAD_LETTERED
    assert step_until(a) is Outcome.PROCESSED
    assert step_until(b) is Outcome.PROCESSED
    assert step_until(b) is Outcome.PROCESSED
    (dead,) = read_topic(event_settings, dlq_topic(TOPIC, event_settings))

    broken = False
    assert redrive(event_settings, TOPIC) == 1

    main_topic = read_topic(event_settings, kafka_topic(TOPIC, event_settings))
    assert len(main_topic) == 3
    copies = [m for m in main_topic if int(m.headers["event_id"]) == ids[0]]
    assert len(copies) == 2
    redriven = max(copies, key=lambda m: m.offset)
    assert redriven.key == dead.key
    assert redriven.value == dead.value
    assert set(redriven.headers) == {"event_id"}
    assert redriven.timestamp_ms == dead.timestamp_ms

    assert step_until(a) is Outcome.PROCESSED  # a handles it now
    assert step_until(b) is Outcome.DUPLICATE  # b had already handled it
    assert processed(migrated_db, spec_a.name) == sorted(ids)
    assert company_count(migrated_db) == 4  # a: 2 events, b: 2 events

    assert redrive(event_settings, TOPIC) == 0
    assert redrive(event_settings, TOPIC, all_messages=True) == 1
    assert step_until(a) is Outcome.DUPLICATE


def test_redrive_with_no_dead_letters_returns_zero(
    migrated_db: MigratedDb, event_settings: EventSettings, producer: Producer
) -> None:
    assert redrive(event_settings, TOPIC) == 0


def _run_cli(settings: EventSettings, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "RADAR_KAFKA_BOOTSTRAP_SERVERS": settings.kafka_bootstrap_servers,
        "RADAR_TOPIC_PREFIX": settings.topic_prefix,
    }
    return subprocess.run(
        [sys.executable, "-m", "job_radar.events.redrive", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_command_line_prints_the_count_and_rejects_unknown_topics(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    publish(migrated_db, event_settings, producer, TOPIC, ["k"])

    def always_fails(session: Session, event: Event) -> None:
        raise ValueError("poison")

    spec = ConsumerSpec(consumer_name(), (TOPIC,), always_fails)
    runner = ConsumerRunner(spec, migrated_db.core, event_settings)
    runners.append(runner)
    assert step_until(runner) is Outcome.DEAD_LETTERED

    done = _run_cli(event_settings, TOPIC.value)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "1"
    assert _run_cli(event_settings, TOPIC.value).stdout.strip() == "0"

    unknown = _run_cli(event_settings, "no.such.topic")
    assert unknown.returncode == 2
    assert unknown.stdout.strip() == ""


def test_a_dead_letter_without_a_value_is_redriven_without_a_value(
    event_settings: EventSettings, producer: Producer
) -> None:
    producer.produce(
        dlq_topic(TOPIC, event_settings), key=b"k", value=None, headers=[("event_id", b"7")]
    )
    assert producer.flush(10) == 0

    assert redrive(event_settings, TOPIC) == 1

    target = kafka_topic(TOPIC, event_settings)
    reader = Consumer(
        {
            "bootstrap.servers": event_settings.kafka_bootstrap_servers,
            "group.id": f"reader-{target}",
            "enable.auto.commit": False,
        }
    )
    try:
        partitions = reader.list_topics(target, timeout=10).topics[target].partitions
        reader.assign([TopicPartition(target, p, 0) for p in partitions])
        deadline = time.monotonic() + 20
        found = None
        while found is None and time.monotonic() < deadline:
            found = reader.poll(1.0)
            if found is not None and found.error() is not None:
                found = None
    finally:
        reader.close()
    assert found is not None
    assert found.key() == b"k"
    assert found.value() is None
