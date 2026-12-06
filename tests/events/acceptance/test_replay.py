"""Acceptance criterion 37: the replay flag."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.api import Event, Outcome, Topic, enqueue
from tests.events.acceptance.support import EventsEnv, Probe, drain, now_ms, send_event

pytestmark = pytest.mark.integration

DISCOVERED = Topic.POSTING_DISCOVERED
MINUTE_MS = 60_000


def _flags(probe: Probe) -> dict[int, bool]:
    return {event.event_id: event.replay for event in probe.calls}


def test_ac37_events_before_the_first_run_of_this_version_are_catching_up(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()
    first_run = datetime.now(UTC) - timedelta(hours=1)
    with ev.core.begin() as conn:
        for event_id, at in ((900001, first_run), (900002, first_run + timedelta(minutes=10))):
            conn.execute(
                text(
                    "INSERT INTO ops.processed_event (consumer, event_id, at) VALUES (:c, :e, :a)"
                ),
                {"c": name, "e": event_id, "a": at},
            )
    first_run_ms = int(first_run.timestamp() * 1000)
    topic = ev.name(DISCOVERED)
    send_event(ev.bootstrap, topic, event_id=1, key="1", timestamp_ms=first_run_ms - 10 * MINUTE_MS)
    send_event(ev.bootstrap, topic, event_id=2, key="2", timestamp_ms=first_run_ms + 5 * MINUTE_MS)
    send_event(ev.bootstrap, topic, event_id=3, key="3", timestamp_ms=first_run_ms + 30 * MINUTE_MS)
    probe = Probe(ev.stem)
    runner = ev.runner(name, (DISCOVERED,), probe)

    assert drain(runner, 3) == [Outcome.PROCESSED] * 3

    # Event 2 is older than this runner's start, but newer than the version's first run.
    assert _flags(probe) == {1: True, 2: False, 3: False}


def test_ac37_with_no_earlier_rows_the_runner_start_is_the_first_run(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    topic = ev.name(DISCOVERED)
    now = now_ms()
    send_event(ev.bootstrap, topic, event_id=1, key="1", timestamp_ms=now - 10 * MINUTE_MS)
    send_event(ev.bootstrap, topic, event_id=2, key="2", timestamp_ms=now + 10 * MINUTE_MS)
    probe = Probe(ev.stem)
    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), probe)

    assert drain(runner, 2) == [Outcome.PROCESSED] * 2

    assert _flags(probe) == {1: True, 2: False}


def test_ac37_a_payload_that_already_says_replay_stays_replay(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    send_event(
        ev.bootstrap,
        ev.name(DISCOVERED),
        event_id=1,
        key="1",
        replay=True,
        timestamp_ms=now_ms() + 10 * MINUTE_MS,
    )
    probe = Probe(ev.stem)
    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), probe)

    assert drain(runner, 1) == [Outcome.PROCESSED]

    assert _flags(probe) == {1: True}


def test_ac37_events_emitted_while_catching_up_carry_replay_true(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    topic = ev.name(DISCOVERED)
    now = now_ms()
    send_event(ev.bootstrap, topic, event_id=11, key="11", timestamp_ms=now - 10 * MINUTE_MS)
    send_event(ev.bootstrap, topic, event_id=12, key="12", timestamp_ms=now + 10 * MINUTE_MS)
    send_event(
        ev.bootstrap, topic, event_id=13, key="13", replay=True, timestamp_ms=now + 10 * MINUTE_MS
    )

    def emit(session: Session, event: Event) -> None:
        enqueue(
            session,
            Topic.POSTING_CLASSIFIED,
            event.key,
            {"posting_id": int(event.key)},
            replay=event.replay,
        )

    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), emit)

    assert drain(runner, 3) == [Outcome.PROCESSED] * 3

    with ev.db.owner.connect() as conn:
        rows = conn.execute(text("SELECT key, payload FROM ops.outbox")).all()
    assert {row.key: row.payload["replay"] for row in rows} == {"11": True, "12": False, "13": True}
    assert {row.key: row.payload["posting_id"] for row in rows} == {"11": 11, "12": 12, "13": 13}
