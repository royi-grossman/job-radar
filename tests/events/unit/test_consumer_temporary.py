"""Temporary errors: parking in the retry topic, delays, limits and ordered topics."""

import itertools
import time
import zlib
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
    Outcome,
    TemporaryError,
    TemporaryKind,
    Topic,
    dlq_topic,
    ensure_topics,
    kafka_topic,
    make_producer,
    retry_topic,
)
from tests.conftest import MigratedDb
from tests.events.unit.kafka_util import Msg, committed_offset, read_topic
from tests.events.unit.pipeline import (
    company_count,
    consumer_name,
    processed,
    publish,
    step_until,
    write_row_handler,
)

DISCOVERED = Topic.POSTING_DISCOVERED
CLASSIFIED = Topic.POSTING_CLASSIFIED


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
    spec: ConsumerSpec,
    *,
    retry: bool = False,
    healthy: list[bool] | None = None,
) -> ConsumerRunner:
    check = None if healthy is None else (lambda: healthy[0])
    runner = ConsumerRunner(spec, db.core, settings, retry=retry, health_check=check)
    runners.append(runner)
    return runner


def _int(msg: Msg, name: str) -> int:
    return int(msg.headers[name])


def _always_temporary(kind: TemporaryKind = TemporaryKind.OTHER) -> ConsumerSpec:
    def handler(session: Session, event: Event) -> None:
        raise TemporaryError("provider timeout", kind)

    return ConsumerSpec(consumer_name(), (DISCOVERED,), handler)


def test_a_temporary_error_parks_the_event_and_the_next_one_is_handled(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    ids = publish(migrated_db, event_settings, producer, DISCOVERED, ["same", "same"])
    failing = {ids[0]}

    def handler(session: Session, event: Event) -> None:
        if event.event_id in failing:
            raise TemporaryError("429 from the provider", TemporaryKind.QUOTA)
        write_row_handler()(session, event)

    spec = ConsumerSpec(consumer_name(), (DISCOVERED,), handler)
    runner = _open(runners, migrated_db, event_settings, spec)
    before = int(time.time() * 1000)

    assert step_until(runner) is Outcome.PARKED
    assert step_until(runner) is Outcome.PROCESSED

    (parked,) = read_topic(event_settings, retry_topic(DISCOVERED, event_settings))
    assert parked.key == "same"
    assert int(parked.headers["event_id"]) == ids[0]
    assert b'"posting_id":0' in parked.value
    assert _int(parked, "retries") == 1
    assert _int(parked, "first_failed_ms") >= before
    delay_ms = _int(parked, "not_before_ms") - _int(parked, "first_failed_ms")
    assert abs(delay_ms - event_settings.retry_base_seconds * 1000) < 5000
    assert processed(migrated_db, spec.name) == [ids[1]]
    assert read_topic(event_settings, dlq_topic(DISCOVERED, event_settings)) == []
    both = read_topic(event_settings, kafka_topic(DISCOVERED, event_settings))
    topic = kafka_topic(DISCOVERED, event_settings)
    assert (
        committed_offset(event_settings, spec.name, topic, both[-1].partition)
        == both[-1].offset + 1
    )


def test_repeated_temporary_errors_back_off_and_keep_the_first_failure_time(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    settings = replace(event_settings, retry_base_seconds=0.5, retry_max_seconds=1.0)
    publish(migrated_db, settings, producer, DISCOVERED, ["k"])
    spec = _always_temporary()
    main = _open(runners, migrated_db, settings, spec)
    retry = _open(runners, migrated_db, settings, spec, retry=True)

    assert step_until(main) is Outcome.PARKED
    for _ in range(3):
        assert step_until(retry, Outcome.PARKED) is Outcome.PARKED

    messages = read_topic(settings, retry_topic(DISCOVERED, settings))
    assert [_int(m, "retries") for m in messages] == [1, 2, 3, 4]
    assert len({_int(m, "first_failed_ms") for m in messages}) == 1
    due = [_int(m, "not_before_ms") for m in messages]
    # The first delay is exact; later ones are measured from the earlier due time, which is
    # when the retry runner picked the message up (a little latency is added).
    assert due[0] - _int(messages[0], "first_failed_ms") == 500
    gaps = [later - earlier for earlier, later in itertools.pairwise(due)]
    assert 1000 <= gaps[0] < 1900  # 2nd retry: base * 2
    assert 1000 <= gaps[1] < 1900  # 3rd retry: 2 s uncapped, capped to 1 s
    assert 1000 <= gaps[2] < 1900  # 4th retry: 4 s uncapped, capped to 1 s
    assert processed(migrated_db, spec.name) == []


def _retry_message(
    settings: EventSettings,
    event_id: int,
    *,
    not_before_ms: int,
    first_failed_ms: int,
    retries: int = 1,
) -> None:
    raw = Producer({"bootstrap.servers": settings.kafka_bootstrap_servers})
    raw.produce(
        retry_topic(DISCOVERED, settings),
        key=b"k",
        value=b'{"v":1,"replay":false,"posting_id":1}',
        headers=[
            ("event_id", str(event_id).encode()),
            ("not_before_ms", str(not_before_ms).encode()),
            ("retries", str(retries).encode()),
            ("first_failed_ms", str(first_failed_ms).encode()),
        ],
    )
    assert raw.flush(15) == 0


def test_the_retry_runner_waits_for_not_before_and_then_handles_the_event(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    calls: list[Event] = []
    spec = ConsumerSpec(consumer_name(), (DISCOVERED,), write_row_handler(calls))
    runner = _open(runners, migrated_db, event_settings, spec, retry=True)
    now = int(time.time() * 1000)
    _retry_message(event_settings, 501, not_before_ms=now + 3000, first_failed_ms=now)

    assert step_until(runner) is Outcome.PAUSED
    assert calls == []
    assert company_count(migrated_db) == 0
    assert step_until(runner, Outcome.PROCESSED, deadline=30) is Outcome.PROCESSED

    assert int(time.time() * 1000) >= now + 3000
    assert processed(migrated_db, spec.name) == [501]
    topic = retry_topic(DISCOVERED, event_settings)
    (message,) = read_topic(event_settings, topic)
    group = spec.name + ".retry"
    assert committed_offset(event_settings, group, topic, message.partition) == message.offset + 1


def test_a_due_retry_message_is_handled_at_once(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    spec = ConsumerSpec(consumer_name(), (DISCOVERED,), write_row_handler())
    runner = _open(runners, migrated_db, event_settings, spec, retry=True)
    now = int(time.time() * 1000)
    _retry_message(event_settings, 502, not_before_ms=now - 1000, first_failed_ms=now - 2000)
    assert step_until(runner) is Outcome.PROCESSED
    assert processed(migrated_db, spec.name) == [502]


@pytest.mark.parametrize(
    ("kind", "age_seconds", "expected_dead"),
    [
        (TemporaryKind.OTHER, 30_000, True),
        (TemporaryKind.QUOTA, 10_000, False),
        (TemporaryKind.QUOTA, 200_000, True),
        (TemporaryKind.OTHER, 100, False),
    ],
)
def test_retry_limits_depend_on_the_kind_of_error(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
    kind: TemporaryKind,
    age_seconds: int,
    expected_dead: bool,
) -> None:
    spec = _always_temporary(kind)
    runner = _open(runners, migrated_db, event_settings, spec, retry=True)
    now = int(time.time() * 1000)
    _retry_message(
        event_settings, 503, not_before_ms=0, first_failed_ms=now - age_seconds * 1000, retries=2
    )
    # defaults: 6 h (21600 s) for other errors, 48 h (172800 s) for quota errors

    outcome = step_until(runner)

    dead = read_topic(event_settings, dlq_topic(DISCOVERED, event_settings))
    parked = read_topic(event_settings, retry_topic(DISCOVERED, event_settings))
    if expected_dead:
        assert outcome is Outcome.DEAD_LETTERED
        assert len(dead) == 1
        assert len(parked) == 1  # only the message we put there
        assert int(dead[0].headers["event_id"]) == 503
        assert "retry limit" in dead[0].headers["error"].decode()
    else:
        assert outcome is Outcome.PARKED
        assert dead == []
        assert [_int(m, "retries") for m in parked] == [2, 3]


def _partition_of(key: str, partitions: int) -> int:
    """librdkafka's default partitioner (consistent_random) for a string key: CRC32."""
    return zlib.crc32(key.encode()) % partitions


def test_a_temporary_error_on_an_ordered_topic_holds_only_that_partition(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    runners: list[ConsumerRunner],
) -> None:
    key_a = "key-a"
    key_b = next(
        f"key-{i}" for i in range(100) if _partition_of(f"key-{i}", 3) != _partition_of(key_a, 3)
    )
    failing = True
    handled: list[tuple[str, int]] = []

    def handler(session: Session, event: Event) -> None:
        if event.key == key_a and failing:
            raise TemporaryError("503 from the provider")
        handled.append((event.key, event.event_id))

    spec = ConsumerSpec(consumer_name(), (CLASSIFIED,), handler)
    healthy = [False]
    runner = _open(runners, migrated_db, event_settings, spec, healthy=healthy)
    (a1,) = publish(migrated_db, event_settings, producer, CLASSIFIED, [key_a])

    assert step_until(runner) is Outcome.PAUSED
    a2, b1 = publish(migrated_db, event_settings, producer, CLASSIFIED, [key_a, key_b])
    messages = read_topic(event_settings, kafka_topic(CLASSIFIED, event_settings))
    assert {m.key: m.partition for m in messages}[key_a] == _partition_of(key_a, 3)

    outcomes = [runner.step(timeout=1.0) for _ in range(8)]

    assert Outcome.PROCESSED in outcomes
    assert handled == [(key_b, b1)]  # a2 is behind the failed a1 and was not handled
    assert read_topic(event_settings, dlq_topic(CLASSIFIED, event_settings)) == []

    failing = False
    healthy[0] = True
    while len(handled) < 3:
        step_until(runner, Outcome.PROCESSED)
    assert handled == [(key_b, b1), (key_a, a1), (key_a, a2)]
    assert processed(migrated_db, spec.name) == sorted([a1, a2, b1])
