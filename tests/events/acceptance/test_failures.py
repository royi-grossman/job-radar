"""Acceptance criteria 26-34, 28a: failure handling (D-025).

Retry-topic cases seed ``.retry`` messages directly with chosen headers, so
time-dependent rules are tested with timestamps instead of waiting. The header
values are assumed to be ASCII decimal numbers, like ``event_id``.
"""

import logging
from collections.abc import Callable

import pytest
from sqlalchemy.exc import InterfaceError, OperationalError

from job_radar.events.api import Event, Outcome, TemporaryError, TemporaryKind, Topic
from tests.events.acceptance.support import (
    EventsEnv,
    Health,
    Probe,
    committed_offset,
    create_topic_directly,
    drain,
    now_ms,
    payload_bytes,
    processed_ids,
    produce_raw,
    read_topic,
    retry_headers,
    send_event,
    step_until,
    step_while,
    topic_names,
)

pytestmark = pytest.mark.integration

DISCOVERED = Topic.POSTING_DISCOVERED
CLASSIFIED = Topic.POSTING_CLASSIFIED
PAUSED_OR_IDLE = {Outcome.PAUSED, Outcome.IDLE}
SLACK_MS = 3000
WAIT_FOR_RESUME = frozenset({Outcome.IDLE, Outcome.PAUSED})


def _operational() -> Exception:
    return OperationalError("SELECT 1", {}, Exception("database is down"))


def _interface() -> Exception:
    return InterfaceError("SELECT 1", {}, Exception("connection is closed"))


def _seed_retry_message(
    ev: EventsEnv,
    event_id: int,
    *,
    retries: int,
    first_failed_ms: int,
    not_before_ms: int | None = None,
    key: str = "1",
) -> tuple[int, int, bytes]:
    """Put a message straight into the retry topic; returns (partition, offset, value)."""
    value = payload_bytes({"posting_id": event_id})
    due = now_ms() - 1000 if not_before_ms is None else not_before_ms
    partition, offset = produce_raw(
        ev.bootstrap,
        ev.retry_name(DISCOVERED),
        key=key,
        value=value,
        event_id=event_id,
        partition=0,
        headers=retry_headers(retries, due, first_failed_ms),
    )
    return partition, offset, value


def _always_raise(make: Callable[[], Exception]) -> Callable[[int, Event], None]:
    def script(_call: int, _event: Event) -> None:
        raise make()

    return script


def _always_temporary(kind: TemporaryKind = TemporaryKind.OTHER) -> Callable[[int, Event], None]:
    def script(_call: int, _event: Event) -> None:
        raise TemporaryError("upstream not available", kind)

    return script


# ---------------------------------------------------------------- dependency down


@pytest.mark.parametrize("make_error", [_operational, _interface], ids=["operational", "interface"])
def test_ac26_dependency_down_pauses_without_loss_and_resumes_on_health(
    ev: EventsEnv, make_error: Callable[[], Exception]
) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()
    topic = ev.name(DISCOVERED)
    partition, offset = send_event(ev.bootstrap, topic, event_id=61, key="1", partition=0)
    send_event(ev.bootstrap, topic, event_id=62, key="1", partition=0)

    def script(call: int, _event: Event) -> None:
        if call == 1:
            raise make_error()

    health = Health(ok=False)
    probe = Probe(ev.stem, script)
    runner = ev.runner(name, (DISCOVERED,), probe, health_check=health)

    step_until(runner, Outcome.PAUSED)

    assert [runner.step(timeout=0.5) for _ in range(3)] == [Outcome.PAUSED] * 3
    assert probe.called_ids() == [61]
    assert probe.effects(ev.core, 61) == 0
    assert committed_offset(ev.bootstrap, name, topic, partition) is None
    assert processed_ids(ev.core, name) == []
    assert read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED)) == []
    assert read_topic(ev.bootstrap, ev.retry_name(DISCOVERED)) == []

    health.ok = True
    step_until(runner, Outcome.PROCESSED, tolerate=WAIT_FOR_RESUME)
    step_until(runner, Outcome.PROCESSED, tolerate=WAIT_FOR_RESUME)

    assert probe.called_ids() == [61, 61, 62]
    assert processed_ids(ev.core, name) == [61, 62]
    assert probe.effects(ev.core, 61) == 1
    assert committed_offset(ev.bootstrap, name, topic, partition) == offset + 2
    assert read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED)) == []
    assert read_topic(ev.bootstrap, ev.retry_name(DISCOVERED)) == []


# ---------------------------------------------------------------- temporary errors


def test_ac27_temporary_error_parks_the_event_in_the_retry_topic(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(retry_base_seconds=100.0)
    name = ev.consumer_name()
    topic = ev.name(DISCOVERED)
    partition, offset = send_event(
        ev.bootstrap, topic, event_id=71, key="1", fields={"posting_id": 1}, partition=0
    )
    send_event(ev.bootstrap, topic, event_id=72, key="2", fields={"posting_id": 2}, partition=0)

    def script(_call: int, event: Event) -> None:
        if event.event_id == 71:
            raise TemporaryError("429 quota", TemporaryKind.QUOTA)

    probe = Probe(ev.stem, script)
    runner = ev.runner(name, (DISCOVERED,), probe, settings=settings)

    start, end = step_until(runner, Outcome.PARKED)

    (parked,) = read_topic(ev.bootstrap, ev.retry_name(DISCOVERED))
    assert parked.key == b"1"
    assert parked.value == payload_bytes({"posting_id": 1})
    assert parked.number("event_id") == 71
    assert parked.number("retries") == 1
    assert start + 100_000 - SLACK_MS <= parked.number("not_before_ms") <= end + 100_000 + SLACK_MS
    assert start - SLACK_MS <= parked.number("first_failed_ms") <= end + SLACK_MS
    assert committed_offset(ev.bootstrap, name, topic, partition) == offset + 1
    assert probe.effects(ev.core, 71) == 0

    step_until(runner, Outcome.PROCESSED)

    assert processed_ids(ev.core, name) == [72]
    assert read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED)) == []


@pytest.mark.parametrize(
    ("new_retries", "expected_delay_seconds"),
    [(2, 40), (3, 50), (4, 50), (5, 50), (1100, 50)],
)
def test_ac28_each_park_doubles_the_delay_up_to_the_cap_and_keeps_first_failed(
    ev: EventsEnv, new_retries: int, expected_delay_seconds: int
) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(retry_base_seconds=20.0, retry_max_seconds=50.0)
    name = ev.consumer_name()
    first_failed = now_ms() - 60_000
    partition, offset, _ = _seed_retry_message(
        ev, 81, retries=new_retries - 1, first_failed_ms=first_failed
    )
    runner = ev.runner(
        name, (DISCOVERED,), Probe(ev.stem, _always_temporary()), retry=True, settings=settings
    )

    start, end = step_until(runner, Outcome.PARKED)

    reparked = [
        m
        for m in read_topic(ev.bootstrap, ev.retry_name(DISCOVERED))
        if m.number("retries") == new_retries
    ]
    assert len(reparked) == 1
    delay_ms = expected_delay_seconds * 1000
    not_before = reparked[0].number("not_before_ms")
    assert start + delay_ms - SLACK_MS <= not_before <= end + delay_ms + SLACK_MS
    assert reparked[0].number("first_failed_ms") == first_failed
    assert reparked[0].number("event_id") == 81
    assert committed_offset(
        ev.bootstrap, f"{name}.retry", ev.retry_name(DISCOVERED), partition
    ) == (offset + 1)


def test_ac28_repeated_temporary_errors_count_retries_and_wait_until_due(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(retry_base_seconds=0.3, retry_max_seconds=0.6)
    name = ev.consumer_name()
    probe = Probe(ev.stem, _always_temporary())
    main = ev.runner(name, (DISCOVERED,), probe, settings=settings)
    retry = ev.runner(name, (DISCOVERED,), probe, retry=True, settings=settings)
    send_event(ev.bootstrap, ev.name(DISCOVERED), event_id=91, key="1", partition=0)

    step_until(main, Outcome.PARKED)
    handled_at = [
        step_until(retry, Outcome.PARKED, tolerate=WAIT_FOR_RESUME)[1],
        step_until(retry, Outcome.PARKED, tolerate=WAIT_FOR_RESUME)[1],
    ]

    parked = sorted(
        read_topic(ev.bootstrap, ev.retry_name(DISCOVERED)), key=lambda m: m.number("retries")
    )
    assert [m.number("retries") for m in parked] == [1, 2, 3]
    assert len({m.number("first_failed_ms") for m in parked}) == 1
    not_befores = [m.number("not_before_ms") for m in parked]
    assert not_befores == sorted(set(not_befores))
    # Each retry was handled only once it was due.
    assert handled_at[0] >= not_befores[0]
    assert handled_at[1] >= not_befores[1]
    assert read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED)) == []


@pytest.mark.parametrize(
    ("kind", "age_seconds", "expected"),
    [
        (TemporaryKind.OTHER, 500, Outcome.DEAD_LETTERED),
        (TemporaryKind.QUOTA, 500, Outcome.PARKED),
        (TemporaryKind.QUOTA, 2000, Outcome.DEAD_LETTERED),
        (TemporaryKind.OTHER, 50, Outcome.PARKED),
    ],
)
def test_ac28a_retry_limit_depends_on_the_kind_of_the_latest_error(
    ev: EventsEnv, kind: TemporaryKind, age_seconds: int, expected: Outcome
) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(
        retry_limit_other_seconds=100.0, retry_limit_quota_seconds=1000.0, retry_base_seconds=10.0
    )
    name = ev.consumer_name()
    first_failed = now_ms() - age_seconds * 1000
    partition, offset, value = _seed_retry_message(ev, 95, retries=1, first_failed_ms=first_failed)
    runner = ev.runner(
        name, (DISCOVERED,), Probe(ev.stem, _always_temporary(kind)), retry=True, settings=settings
    )

    step_until(runner, expected)

    retry_messages = read_topic(ev.bootstrap, ev.retry_name(DISCOVERED))
    dead = read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED))
    retry_group = f"{name}.retry"
    assert committed_offset(ev.bootstrap, retry_group, ev.retry_name(DISCOVERED), partition) == (
        offset + 1
    )
    assert processed_ids(ev.core, name) == []
    if expected is Outcome.DEAD_LETTERED:
        assert len(retry_messages) == 1
        assert len(dead) == 1
        assert dead[0].key == b"1"
        assert dead[0].value == value
        assert dead[0].number("event_id") == 95
        assert dead[0].text("error")
        assert dead[0].text("consumer") == name
    else:
        assert dead == []
        assert len(retry_messages) == 2
        newest = next(m for m in retry_messages if m.number("retries") == 2)
        assert newest.number("first_failed_ms") == first_failed


def test_ac29_retry_runner_leaves_a_message_that_is_not_due_yet(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()
    partition, _, _ = _seed_retry_message(
        ev, 97, retries=1, first_failed_ms=now_ms(), not_before_ms=now_ms() + 3_600_000
    )
    probe = Probe(ev.stem)
    runner = ev.runner(name, (DISCOVERED,), probe, retry=True)

    step_until(runner, Outcome.PAUSED)

    later = [runner.step(timeout=0.5) for _ in range(3)]
    assert set(later) <= PAUSED_OR_IDLE
    assert probe.calls == []
    assert processed_ids(ev.core, name) == []
    topic = ev.retry_name(DISCOVERED)
    assert committed_offset(ev.bootstrap, f"{name}.retry", topic, partition) is None


def test_ac29_due_retry_is_handled_under_the_main_identity_and_the_retry_group(
    ev: EventsEnv,
) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()
    partition, offset, _ = _seed_retry_message(
        ev, 98, retries=1, first_failed_ms=now_ms() - 5000, not_before_ms=now_ms() - 1000
    )
    probe = Probe(ev.stem)
    runner = ev.runner(name, (DISCOVERED,), probe, retry=True)

    step_until(runner, Outcome.PROCESSED)

    topic = ev.retry_name(DISCOVERED)
    assert probe.called_ids() == [98]
    assert processed_ids(ev.core, name) == [98]
    assert processed_ids(ev.core, f"{name}.retry") == []
    assert committed_offset(ev.bootstrap, f"{name}.retry", topic, partition) == offset + 1
    assert committed_offset(ev.bootstrap, name, topic, partition) is None


# ---------------------------------------------------------------- ordered topics


def test_ac30_ordered_topic_pauses_only_the_failing_partition(ev: EventsEnv) -> None:
    ev.ensure(CLASSIFIED)
    name = ev.consumer_name()
    topic = ev.name(CLASSIFIED)
    p0, offset1 = send_event(ev.bootstrap, topic, event_id=101, key="a", partition=0)
    _, offset2 = send_event(ev.bootstrap, topic, event_id=102, key="a", partition=0)
    p1, offset3 = send_event(ev.bootstrap, topic, event_id=103, key="b", partition=1)
    health = Health(ok=False)

    def script(_call: int, event: Event) -> None:
        if event.event_id == 101 and probe.called_ids().count(101) == 1:
            raise TemporaryError("503 from the model")

    probe = Probe(ev.stem, script)
    runner = ev.runner(name, (CLASSIFIED,), probe, health_check=health)

    step_while(
        runner,
        lambda: 101 in probe.called_ids() and 103 in probe.called_ids(),
        "the failing event is tried and the other partition keeps running",
    )

    later = [runner.step(timeout=0.5) for _ in range(3)]
    assert set(later) <= PAUSED_OR_IDLE
    assert 102 not in probe.called_ids()
    assert processed_ids(ev.core, name) == [103]
    assert committed_offset(ev.bootstrap, name, topic, p0) is None
    assert ev.retry_name(CLASSIFIED) not in topic_names(ev.bootstrap, ev.prefix)
    assert read_topic(ev.bootstrap, ev.dlq_name(CLASSIFIED)) == []

    health.ok = True
    step_while(
        runner,
        lambda: processed_ids(ev.core, name) == [101, 102, 103],
        "the paused partition resumes",
    )

    assert [i for i in probe.called_ids() if i in (101, 102)] == [101, 101, 102]
    assert committed_offset(ev.bootstrap, name, topic, p0) == offset2 + 1
    assert committed_offset(ev.bootstrap, name, topic, p1) == offset3 + 1
    assert offset2 == offset1 + 1


# ---------------------------------------------------------------- poison events


def test_ac31_poison_is_tried_max_attempts_times_then_dead_lettered(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()
    topic = ev.name(DISCOVERED)
    partition, offset = send_event(
        ev.bootstrap, topic, event_id=111, key="7", fields={"posting_id": 7}, partition=0
    )
    send_event(ev.bootstrap, topic, event_id=112, key="8", fields={"posting_id": 8}, partition=0)

    def script(_call: int, event: Event) -> None:
        if event.event_id == 111:
            raise ValueError("cannot parse posting 111")

    probe = Probe(ev.stem, script)
    runner = ev.runner(name, (DISCOVERED,), probe)

    step_until(runner, Outcome.DEAD_LETTERED)

    assert probe.called_ids() == [111, 111, 111]
    (dead,) = read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED))
    assert dead.key == b"7"
    assert dead.value == payload_bytes({"posting_id": 7})
    assert dead.number("event_id") == 111
    assert "cannot parse posting 111" in dead.text("error")
    assert "ValueError" in dead.text("error_type")
    assert dead.text("consumer") == name
    assert dead.number("attempts") == 3
    assert committed_offset(ev.bootstrap, name, topic, partition) == offset + 1
    assert processed_ids(ev.core, name) == []
    assert probe.effects(ev.core, 111) == 0

    step_until(runner, Outcome.PROCESSED)
    assert processed_ids(ev.core, name) == [112]


def test_ac31_attempt_limit_follows_the_setting(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(max_attempts=5)
    probe = Probe(ev.stem, _always_raise(lambda: ValueError("bad")))
    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), probe, settings=settings)
    send_event(ev.bootstrap, ev.name(DISCOVERED), event_id=113, key="1", partition=0)

    step_until(runner, Outcome.DEAD_LETTERED)

    assert len(probe.calls) == 5
    (dead,) = read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED))
    assert dead.number("attempts") == 5


@pytest.mark.parametrize("text", ["x" * 2000, "ש" * 2000], ids=["ascii", "hebrew"])
def test_ac31_error_header_is_at_most_500_characters(ev: EventsEnv, text: str) -> None:
    ev.ensure(DISCOVERED)

    def script(_call: int, _event: Event) -> None:
        raise ValueError(text)

    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), Probe(ev.stem, script))
    send_event(ev.bootstrap, ev.name(DISCOVERED), event_id=114, key="1", partition=0)

    step_until(runner, Outcome.DEAD_LETTERED)

    (dead,) = read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED))
    error = dead.text("error")
    assert 0 < len(error) <= 500
    assert text[:10] in error


def test_ac31_poison_in_the_retry_topic_goes_to_the_origin_topics_dlq(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()
    partition, offset, value = _seed_retry_message(ev, 115, retries=2, first_failed_ms=now_ms())
    probe = Probe(ev.stem, _always_raise(lambda: ValueError("bad")))
    runner = ev.runner(name, (DISCOVERED,), probe, retry=True)

    step_until(runner, Outcome.DEAD_LETTERED)

    assert len(probe.calls) == 3
    (dead,) = read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED))
    assert dead.value == value
    assert dead.number("event_id") == 115
    assert dead.text("consumer") == name
    assert f"{ev.retry_name(DISCOVERED)}.dlq" not in topic_names(ev.bootstrap, ev.prefix)
    retry_group = f"{name}.retry"
    assert committed_offset(ev.bootstrap, retry_group, ev.retry_name(DISCOVERED), partition) == (
        offset + 1
    )


def test_ac32_a_handler_that_fails_once_then_succeeds_is_processed(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    name = ev.consumer_name()

    def script(call: int, _event: Event) -> None:
        if call == 1:
            raise ValueError("flaky")

    probe = Probe(ev.stem, script)
    runner = ev.runner(name, (DISCOVERED,), probe)
    send_event(ev.bootstrap, ev.name(DISCOVERED), event_id=121, key="1", partition=0)

    step_until(runner, Outcome.PROCESSED)

    assert probe.called_ids() == [121, 121]
    assert probe.effects(ev.core, 121) == 1
    assert processed_ids(ev.core, name) == [121]
    assert read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED)) == []


def test_ac32_a_temporary_error_on_a_later_attempt_parks_at_once(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)

    def script(call: int, _event: Event) -> None:
        raise ValueError("bad") if call == 1 else TemporaryError("503")

    probe = Probe(ev.stem, script)
    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), probe)
    send_event(ev.bootstrap, ev.name(DISCOVERED), event_id=122, key="1", partition=0)

    step_until(runner, Outcome.PARKED)

    assert probe.called_ids() == [122, 122]
    assert len(read_topic(ev.bootstrap, ev.retry_name(DISCOVERED))) == 1
    assert read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED)) == []


def test_ac32_a_dependency_error_on_a_later_attempt_pauses_at_once(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)

    def script(call: int, _event: Event) -> None:
        raise ValueError("bad") if call == 1 else _operational()

    probe = Probe(ev.stem, script)
    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), probe, health_check=Health(ok=False))
    send_event(ev.bootstrap, ev.name(DISCOVERED), event_id=123, key="1", partition=0)

    step_until(runner, Outcome.PAUSED)

    assert probe.called_ids() == [123, 123]
    assert read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED)) == []
    assert read_topic(ev.bootstrap, ev.retry_name(DISCOVERED)) == []


# ---------------------------------------------------------------- dead-letter streak


def _poison_ids(poison: set[int]) -> Callable[[int, Event], None]:
    def script(_call: int, event: Event) -> None:
        if event.event_id in poison:
            raise ValueError(f"poison {event.event_id}")

    return script


def test_ac33_a_streak_of_dead_letters_pauses_the_runner_and_raises_an_alert(
    ev: EventsEnv, caplog: pytest.LogCaptureFixture
) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(dead_letter_streak_limit=3)
    name = ev.consumer_name()
    topic = ev.name(DISCOVERED)
    poison = {131, 132, 133, 201}
    probe = Probe(ev.stem, _poison_ids(poison))
    runner = ev.runner(name, (DISCOVERED,), probe, settings=settings)
    for event_id in (131, 132, 133):
        send_event(ev.bootstrap, topic, event_id=event_id, key="1", partition=0)

    with caplog.at_level(logging.ERROR):
        assert drain(runner, 3) == [Outcome.DEAD_LETTERED] * 3
        for event_id in (200, 201, 202):
            send_event(ev.bootstrap, topic, event_id=event_id, key="1", partition=0)
        after = [runner.step(timeout=0.5) for _ in range(4)]

    assert after == [Outcome.PAUSED] * 4
    assert not {200, 201, 202} & set(probe.called_ids())
    assert len(read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED))) == 3
    alert = f"ALERT consumer={name} paused after 3 dead letters in a row"
    assert any(r.levelno >= logging.ERROR and alert in r.getMessage() for r in caplog.records), [
        r.getMessage() for r in caplog.records
    ]

    # It stays paused until the process restarts: a new runner carries on.
    runner.close()
    restarted = ev.runner(name, (DISCOVERED,), probe, settings=settings)
    assert drain(restarted, 3) == [Outcome.PROCESSED, Outcome.DEAD_LETTERED, Outcome.PROCESSED]
    assert processed_ids(ev.core, name) == [200, 202]


def test_ac33_a_good_event_between_poison_events_resets_the_count(
    ev: EventsEnv, caplog: pytest.LogCaptureFixture
) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(dead_letter_streak_limit=3)
    topic = ev.name(DISCOVERED)
    poison = {141, 142, 144, 145}
    runner = ev.runner(
        ev.consumer_name(), (DISCOVERED,), Probe(ev.stem, _poison_ids(poison)), settings=settings
    )
    for event_id in (141, 142, 143, 144, 145, 146):
        send_event(ev.bootstrap, topic, event_id=event_id, key="1", partition=0)

    with caplog.at_level(logging.ERROR):
        outcomes = drain(runner, 6)

    dead, ok = Outcome.DEAD_LETTERED, Outcome.PROCESSED
    assert outcomes == [dead, dead, ok, dead, dead, ok]
    assert not any("ALERT" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------- the dead-letter topic is down


def test_ac34_missing_dlq_pauses_then_writes_the_dead_letter_once_it_exists(ev: EventsEnv) -> None:
    topic = ev.name(DISCOVERED)
    create_topic_directly(ev.bootstrap, topic, partitions=1)
    name = ev.consumer_name()
    partition, offset = send_event(ev.bootstrap, topic, event_id=151, key="1", partition=0)
    send_event(ev.bootstrap, topic, event_id=152, key="2", partition=0)
    health = Health(ok=False)
    probe = Probe(ev.stem, _poison_ids({151}))
    runner = ev.runner(name, (DISCOVERED,), probe, health_check=health)

    step_until(runner, Outcome.PAUSED)

    assert runner.step(timeout=0.5) == Outcome.PAUSED
    assert committed_offset(ev.bootstrap, name, topic, partition) is None
    assert ev.dlq_name(DISCOVERED) not in topic_names(ev.bootstrap, ev.prefix)

    ev.ensure(DISCOVERED)
    health.ok = True
    step_until(runner, Outcome.DEAD_LETTERED, tolerate=WAIT_FOR_RESUME, deadline=60)

    (dead,) = read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED))
    assert dead.number("event_id") == 151
    assert committed_offset(ev.bootstrap, name, topic, partition) == offset + 1
    step_until(runner, Outcome.PROCESSED)
    assert processed_ids(ev.core, name) == [152]
    assert probe.effects(ev.core, 151) == 0
