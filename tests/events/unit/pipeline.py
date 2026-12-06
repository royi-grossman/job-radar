"""Helpers that drive the real chain: enqueue, relay, consumer runner."""

import time
import uuid
from collections.abc import Callable

from confluent_kafka import Producer
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.api import (
    ConsumerRunner,
    Event,
    EventSettings,
    Outcome,
    Topic,
    enqueue,
    kafka_topic,
    relay_once,
)
from tests.conftest import MigratedDb


def consumer_name(version: int = 1) -> str:
    """A consumer name that no other test uses."""
    return f"t{uuid.uuid4().hex[:8]}-v{version}"


def publish(
    db: MigratedDb,
    settings: EventSettings,
    producer: Producer,
    topic: Topic,
    keys: list[str],
    *,
    replay: bool = False,
) -> list[int]:
    """Enqueue one event per key and relay them to Kafka; returns the event ids."""
    with Session(db.core) as session:
        ids = [
            enqueue(session, topic, key, {"posting_id": i}, replay=replay)
            for i, key in enumerate(keys)
        ]
        session.commit()
    result = relay_once(db.core, producer, settings)
    assert result.failed_id is None, result
    return ids


def write_row_handler(calls: list[Event] | None = None) -> Callable[[Session, Event], None]:
    """A handler that writes one ``core.company`` row per event."""

    def handler(session: Session, event: Event) -> None:
        if calls is not None:
            calls.append(event)
        session.execute(
            text("INSERT INTO core.company (name) VALUES (:n)"), {"n": f"event-{event.event_id}"}
        )

    return handler


def step_until(
    runner: ConsumerRunner, wanted: Outcome | None = None, deadline: float = 30.0
) -> Outcome:
    """Step until something other than IDLE happens (or the wanted outcome); returns it."""
    end = time.monotonic() + deadline
    while time.monotonic() < end:
        outcome = runner.step(timeout=1.0)
        if outcome is Outcome.IDLE:
            continue
        if wanted is None or outcome is wanted:
            return outcome
    raise AssertionError(f"no {wanted or 'non-idle outcome'} within {deadline} s")


def company_count(db: MigratedDb) -> int:
    with db.owner.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM core.company")).scalar_one())


def processed(db: MigratedDb, consumer: str) -> list[int]:
    with db.owner.connect() as conn:
        rows = conn.execute(
            text("SELECT event_id FROM ops.processed_event WHERE consumer = :c ORDER BY event_id"),
            {"c": consumer},
        )
        return [int(r[0]) for r in rows]


def topic_name(topic: Topic, settings: EventSettings) -> str:
    return kafka_topic(topic, settings)
