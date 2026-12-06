"""Acceptance criteria 18-25: the consumer runner's normal path and identity rules."""

from typing import Any

import pytest

from job_radar.events.api import (
    ConsumerRunner,
    ConsumerSpec,
    Event,
    Outcome,
    Topic,
)
from tests.events.acceptance.support import (
    EventsEnv,
    Probe,
    committed_offset,
    drain,
    enqueue_commit,
    processed_ids,
    processed_rows,
    produce_raw,
    read_topic,
    rewind_group,
    scalar,
    send_event,
    step_until,
)

pytestmark = pytest.mark.integration

DISCOVERED = Topic.POSTING_DISCOVERED


def test_ac18_after_processed_row_write_and_offset_exist_and_offset_moves_after_the_db(
    ev: EventsEnv,
) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()
    topic = ev.name(DISCOVERED)
    event_id = enqueue_commit(ev.core, DISCOVERED, "9", {"posting_id": 9})
    assert ev.relay().published == 1
    (message,) = read_topic(ev.bootstrap, topic)
    seen_inside: list[int | None] = []

    def peek(_call: int, _event: Event) -> None:
        seen_inside.append(committed_offset(ev.bootstrap, name, topic, message.partition))

    probe = Probe(ev.stem, peek)
    runner = ev.runner(name, (DISCOVERED,), probe)

    step_until(runner, Outcome.PROCESSED)

    assert processed_ids(ev.core, name) == [event_id]
    assert probe.effects(ev.core, event_id) == 1
    assert committed_offset(ev.bootstrap, name, topic, message.partition) == message.offset + 1
    assert seen_inside == [None]


def test_ac19_handler_that_writes_then_raises_leaves_no_rows(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()

    def fail(_call: int, _event: Event) -> None:
        raise ValueError("boom")

    probe = Probe(ev.stem, fail)
    runner = ev.runner(name, (DISCOVERED,), probe)
    send_event(ev.bootstrap, ev.name(DISCOVERED), event_id=501, key="1", fields={"posting_id": 1})

    step_until(runner, Outcome.DEAD_LETTERED)

    assert probe.calls
    assert probe.effects(ev.core, 501) == 0
    assert processed_ids(ev.core, name) == []


def test_ac20_two_messages_with_the_same_event_id_run_the_handler_once(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()
    topic = ev.name(DISCOVERED)
    partition, first = send_event(ev.bootstrap, topic, event_id=77, key="1", partition=0)
    _, second = send_event(ev.bootstrap, topic, event_id=77, key="1", partition=0)
    probe = Probe(ev.stem)
    runner = ev.runner(name, (DISCOVERED,), probe)

    step_until(runner, Outcome.PROCESSED)
    step_until(runner, Outcome.DUPLICATE)

    assert probe.called_ids() == [77]
    assert probe.effects(ev.core, 77) == 1
    assert processed_ids(ev.core, name) == [77]
    assert committed_offset(ev.bootstrap, name, topic, partition) == second + 1
    assert second == first + 1


def test_ac21_messages_reach_the_handler_in_offset_order_with_a_full_event(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    topic = ev.name(DISCOVERED)
    ids = [105, 101, 103, 102]
    stamps = [1_700_000_000_000 + 1000 * i for i in range(4)]
    for event_id, stamp in zip(ids, stamps, strict=True):
        send_event(
            ev.bootstrap,
            topic,
            event_id=event_id,
            key="55",
            fields={"posting_id": event_id, "source_key": "src"},
            partition=0,
            timestamp_ms=stamp,
        )
    probe = Probe(ev.stem)
    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), probe)

    assert drain(runner, 4) == [Outcome.PROCESSED] * 4

    assert probe.called_ids() == ids
    first = probe.calls[0]
    assert first.event_id == 105
    assert first.topic is DISCOVERED
    assert first.key == "55"
    assert first.payload == {"v": 1, "replay": False, "posting_id": 105, "source_key": "src"}
    assert [event.timestamp_ms for event in probe.calls] == stamps


def test_ac22_consumer_crash_window_reread_event_is_a_duplicate(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()
    topic = ev.name(DISCOVERED)
    partition, offset = send_event(ev.bootstrap, topic, event_id=31, key="1", partition=0)
    probe = Probe(ev.stem)
    first = ev.runner(name, (DISCOVERED,), probe)
    step_until(first, Outcome.PROCESSED)
    first.close()
    # The offset commit "never happened": move the group back to before the message.
    rewind_group(ev.bootstrap, name, topic, partition, offset)
    assert committed_offset(ev.bootstrap, name, topic, partition) == offset

    second = ev.runner(name, (DISCOVERED,), probe)
    step_until(second, Outcome.DUPLICATE)

    assert probe.called_ids() == [31]
    assert probe.effects(ev.core, 31) == 1
    assert committed_offset(ev.bootstrap, name, topic, partition) == offset + 1


def test_ac23_a_new_consumer_version_reprocesses_everything_and_keeps_old_rows(
    ev: EventsEnv,
) -> None:
    ev.ensure(DISCOVERED)
    topic = ev.name(DISCOVERED)
    ids = [11, 12, 13, 14]
    placed = [send_event(ev.bootstrap, topic, event_id=i, key="1", partition=0) for i in ids]
    v1_name = ev.consumer_name("x", 1)
    v2_name = ev.consumer_name("x", 2)
    v1_probe = Probe(f"{ev.stem}a")
    v2_probe = Probe(f"{ev.stem}b")
    v1 = ev.runner(v1_name, (DISCOVERED,), v1_probe)
    assert drain(v1, 4) == [Outcome.PROCESSED] * 4
    v1_rows = processed_rows(ev.core, v1_name)
    assert [event_id for event_id, _ in v1_rows] == ids

    v2 = ev.runner(v2_name, (DISCOVERED,), v2_probe)
    assert drain(v2, 4) == [Outcome.PROCESSED] * 4

    assert processed_ids(ev.core, v1_name) == ids
    assert processed_ids(ev.core, v2_name) == ids
    assert processed_rows(ev.core, v1_name) == v1_rows
    assert v2_probe.called_ids() == ids
    assert all(v1_probe.effects(ev.core, i) == 1 and v2_probe.effects(ev.core, i) == 1 for i in ids)

    # Re-reading the last message in v2 is a duplicate, not a third run.
    partition, offset = placed[-1]
    v2.close()
    rewind_group(ev.bootstrap, v2_name, topic, partition, offset)
    v2_again = ev.runner(v2_name, (DISCOVERED,), v2_probe)
    step_until(v2_again, Outcome.DUPLICATE)
    assert v2_probe.called_ids() == ids


@pytest.mark.parametrize(
    "name",
    [
        "classifier",
        "Classifier-v4",
        "classifier-4",
        "classifier-v",
        "-v4",
        "4classifier-v4",
        "class ifier-v4",
        "classifier-v4\n",
        "classifier-v٤",
        "",
    ],
)
def test_ac24_invalid_consumer_names_raise_value_error(ev: EventsEnv, name: str) -> None:
    probe = Probe(ev.stem)
    with pytest.raises(ValueError):
        ConsumerRunner(
            ConsumerSpec(name=name, topics=(DISCOVERED,), handler=probe), ev.core, ev.settings
        )


def test_ac24_versioned_name_is_accepted(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    spec = ConsumerSpec(name="classifier-v4", topics=(DISCOVERED,), handler=Probe(ev.stem))
    runner = ConsumerRunner(spec, ev.core, ev.settings)
    runner.close()
    assert spec.name == "classifier-v4"


MALFORMED: list[Any] = [
    pytest.param(None, b'{"v":1,"replay":false}', id="no-event-id-header"),
    pytest.param(b"abc", b'{"v":1,"replay":false}', id="event-id-not-a-number"),
    pytest.param(
        b"99999999999999999999", b'{"v":1,"replay":false}', id="event-id-overflows-bigint"
    ),
    pytest.param(b"", b'{"v":1,"replay":false}', id="event-id-empty"),
    pytest.param(b"5", b"this is not json", id="value-not-json"),
    pytest.param(b"5", b"[1,2,3]", id="value-json-array"),
    pytest.param(b"5", b'"just a string"', id="value-json-string"),
    pytest.param(b"5", b"", id="value-empty"),
    pytest.param(b"5", None, id="value-null"),
    pytest.param(b"5", b"\xff\xfe\x00broken", id="value-invalid-utf8"),
]


@pytest.mark.parametrize(("event_id_header", "value"), MALFORMED)
def test_ac25_malformed_message_goes_straight_to_the_dead_letter_topic(
    ev: EventsEnv, event_id_header: bytes | None, value: bytes | None
) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()
    topic = ev.name(DISCOVERED)
    headers = {} if event_id_header is None else {"event_id": event_id_header}
    partition, offset = produce_raw(
        ev.bootstrap, topic, key="k1", value=value, event_id=None, headers=headers, partition=0
    )
    send_event(ev.bootstrap, topic, event_id=900, key="k2", partition=0)
    probe = Probe(ev.stem)
    runner = ev.runner(name, (DISCOVERED,), probe)

    step_until(runner, Outcome.DEAD_LETTERED)

    (dead,) = read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED))
    assert dead.key == b"k1"
    assert dead.value == value
    assert dead.text("consumer") == name
    assert dead.text("error")
    assert dead.headers.get("error_type")
    assert probe.calls == []
    assert committed_offset(ev.bootstrap, name, topic, partition) == offset + 1
    assert processed_ids(ev.core, name) == []
    assert scalar(ev.core, "SELECT count(*) FROM ops.source_run") == 0

    step_until(runner, Outcome.PROCESSED)
    assert probe.called_ids() == [900]
