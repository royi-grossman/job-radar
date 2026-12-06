"""A paused runner must not lose events when the group rebalances under it."""

import time
from collections.abc import Iterator

import pytest
from confluent_kafka import Producer
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from job_radar.events.api import (
    ConsumerRunner,
    ConsumerSpec,
    Event,
    EventSettings,
    Outcome,
    Topic,
    ensure_topics,
    make_producer,
)
from tests.conftest import MigratedDb
from tests.events.unit.pipeline import (
    consumer_name,
    processed,
    publish,
    write_row_handler,
)

TOPIC = Topic.POSTING_CLASSIFIED  # three partitions
EVENTS = 15
DEADLINE_SECONDS = 60.0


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


def _assigned(runner: ConsumerRunner, others: list[ConsumerRunner], end: float) -> None:
    """Step ``runner`` (and the others, which must keep polling) until it owns a partition."""
    while not runner._consumer.assignment():
        assert time.monotonic() < end, "no partition was assigned"
        runner.step(timeout=0.2)
        for other in others:
            other.step(timeout=0.2)


def test_a_paused_runner_loses_no_event_when_it_gets_partitions_from_a_leaving_runner(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    name = consumer_name()
    healthy = False
    broken = True

    def failing(session: Session, event: Event) -> None:
        if broken:
            raise OperationalError("SELECT 1", {}, Exception("database is down"))
        write_row_handler()(session, event)

    leaver = ConsumerRunner(
        ConsumerSpec(name, (TOPIC,), write_row_handler()), migrated_db.core, event_settings
    )
    runners.append(leaver)
    end = time.monotonic() + DEADLINE_SECONDS
    _assigned(leaver, [], end)
    stayer = ConsumerRunner(
        ConsumerSpec(name, (TOPIC,), failing),
        migrated_db.core,
        event_settings,
        health_check=lambda: healthy,
    )
    runners.append(stayer)
    _assigned(stayer, [leaver], end)
    # Both own partitions now. The stayer goes down on its first event.
    ids = publish(migrated_db, event_settings, producer, TOPIC, [f"key-{i}" for i in range(EVENTS)])
    while stayer.step(timeout=0.2) is not Outcome.PAUSED:
        assert time.monotonic() < end, "the stayer never went down"
    while not processed(migrated_db, name):
        assert time.monotonic() < end, "the leaver handled nothing"
        leaver.step(timeout=0.2)
    assert len(processed(migrated_db, name)) < len(ids)

    # The leaver goes away; its partitions move to the paused runner.
    leaver.close()
    runners.remove(leaver)
    for _ in range(25):  # time to fetch what it must not consume
        assert stayer.step(timeout=0.2) is Outcome.PAUSED

    healthy = True
    broken = False
    end = time.monotonic() + DEADLINE_SECONDS
    while len(processed(migrated_db, name)) < len(ids):
        assert time.monotonic() < end, (
            f"lost events: {set(ids) - set(processed(migrated_db, name))}"
        )
        stayer.step(timeout=0.2)
    assert processed(migrated_db, name) == sorted(ids)
