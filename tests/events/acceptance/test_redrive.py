"""Acceptance criteria 35-36: redrive of dead letters."""

import re

import pytest

from job_radar.events.api import Event, Outcome, Topic, redrive
from tests.events.acceptance.support import (
    EventsEnv,
    Msg,
    Probe,
    Switch,
    drain,
    event_ids,
    payload_bytes,
    processed_ids,
    produce_raw,
    read_topic,
    run_module,
    send_event,
)

pytestmark = pytest.mark.integration

DISCOVERED = Topic.POSTING_DISCOVERED
ERROR_HEADERS = {"error", "error_type", "consumer", "attempts"}


def _copies(before: list[Msg], after: list[Msg]) -> list[Msg]:
    known = {(m.partition, m.offset) for m in before}
    return [m for m in after if (m.partition, m.offset) not in known]


def test_ac35_redrive_republishes_dead_letters_and_the_runners_process_them(
    ev: EventsEnv,
) -> None:
    ev.ensure(DISCOVERED)
    topic = ev.name(DISCOVERED)
    poison = {301, 303}
    fixed = Switch()
    name_a = ev.consumer_name("a")
    name_b = ev.consumer_name("b")

    def broken_until_fixed(_call: int, event: Event) -> None:
        if event.event_id in poison and not fixed.on:
            raise ValueError(f"cannot handle {event.event_id}")

    probe_a = Probe(f"{ev.stem}a", broken_until_fixed)
    probe_b = Probe(f"{ev.stem}b")
    for event_id in (301, 302, 303):
        send_event(
            ev.bootstrap,
            topic,
            event_id=event_id,
            key=str(event_id),
            fields={"posting_id": event_id},
        )
    runner_b = ev.runner(name_b, (DISCOVERED,), probe_b)
    assert drain(runner_b, 3) == [Outcome.PROCESSED] * 3
    runner_a = ev.runner(name_a, (DISCOVERED,), probe_a)
    outcomes = drain(runner_a, 3)
    assert sorted(outcomes) == sorted(
        [Outcome.DEAD_LETTERED, Outcome.DEAD_LETTERED, Outcome.PROCESSED]
    )
    dead = read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED))
    assert sorted(event_ids(dead)) == [301, 303]
    originals = read_topic(ev.bootstrap, topic)
    assert len(originals) == 3

    fixed.on = True
    count = redrive(ev.settings, DISCOVERED)

    assert count == 2
    copies = _copies(originals, read_topic(ev.bootstrap, topic))
    assert len(copies) == 2
    by_id = {m.number("event_id"): m for m in copies}
    for dead_letter in dead:
        copy = by_id[dead_letter.number("event_id")]
        assert copy.key == dead_letter.key
        assert copy.value == dead_letter.value
        assert not ERROR_HEADERS & set(copy.headers)
    assert drain(runner_a, 2) == [Outcome.PROCESSED] * 2
    assert processed_ids(ev.core, name_a) == [301, 302, 303]
    assert probe_a.effects(ev.core, 301) == 1
    assert probe_a.effects(ev.core, 303) == 1
    # Consumer b already handled these events: the redriven copies are duplicates.
    assert drain(runner_b, 2) == [Outcome.DUPLICATE] * 2
    assert sorted(probe_b.called_ids()) == [301, 302, 303]

    assert redrive(ev.settings, DISCOVERED) == 0
    assert len(read_topic(ev.bootstrap, topic)) == 5

    assert redrive(ev.settings, DISCOVERED, all_messages=True) == 2
    assert len(read_topic(ev.bootstrap, topic)) == 7
    assert drain(runner_a, 2) == [Outcome.DUPLICATE] * 2
    assert probe_a.called_ids().count(301) == 4  # 3 failed attempts + 1 success, no more


def test_ac35_redrive_of_an_empty_dead_letter_topic_returns_zero(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    assert redrive(ev.settings, DISCOVERED) == 0
    assert read_topic(ev.bootstrap, ev.name(DISCOVERED)) == []


def test_ac35_redrive_only_touches_the_requested_topic(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED, Topic.POSTING_CLASSIFIED)
    send_event(ev.bootstrap, ev.dlq_name(Topic.POSTING_CLASSIFIED), event_id=1, key="1")
    send_event(ev.bootstrap, ev.dlq_name(DISCOVERED), event_id=2, key="2")

    assert redrive(ev.settings, DISCOVERED) == 1

    assert event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED))) == [2]
    assert read_topic(ev.bootstrap, ev.name(Topic.POSTING_CLASSIFIED)) == []


def test_ac36_cli_prints_the_count_and_exits_zero(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    for event_id in (401, 402):
        produce_raw(
            ev.bootstrap,
            ev.dlq_name(DISCOVERED),
            key=str(event_id),
            value=payload_bytes({"posting_id": event_id}),
            event_id=event_id,
            headers={"error": b"boom", "consumer": b"x-v1", "attempts": b"3"},
        )
    env = {
        "RADAR_KAFKA_BOOTSTRAP_SERVERS": ev.bootstrap,
        "RADAR_TOPIC_PREFIX": ev.prefix,
        "RADAR_DELIVERY_TIMEOUT_SECONDS": "5",
    }

    done = run_module("job_radar.events.redrive", "posting.discovered", env=env)

    assert done.returncode == 0, done.stderr
    assert re.search(r"(?<!\d)2(?!\d)", done.stdout), done.stdout
    assert sorted(event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED)))) == [401, 402]


def test_ac36_cli_rejects_an_unknown_topic_with_exit_code_two(ev: EventsEnv) -> None:
    env = {
        "RADAR_KAFKA_BOOTSTRAP_SERVERS": ev.bootstrap,
        "RADAR_TOPIC_PREFIX": ev.prefix,
    }

    done = run_module("job_radar.events.redrive", "no.such.topic", env=env)

    assert done.returncode == 2
