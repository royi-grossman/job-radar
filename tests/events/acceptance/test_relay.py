"""Acceptance criteria 5-11 and 13-16: the relay.

Criterion 12 (the producer configuration) is the implementer's own unit test.
"""

import json
import logging
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from job_radar.db.api import make_engine
from job_radar.events.api import (
    RELAY_LOCK_ID,
    Outcome,
    RelayResult,
    Topic,
    make_producer,
    relay_once,
    run_relay,
)
from tests.events.acceptance.support import (
    EventsEnv,
    Probe,
    drain,
    enqueue_commit,
    event_ids,
    free_port,
    insert_outbox_row_directly,
    processed_ids,
    published_ids,
    read_topic,
    run_module,
    scalar,
    step_until,
    unpublished_ids,
    wait_until,
)

pytestmark = pytest.mark.integration

DISCOVERED = Topic.POSTING_DISCOVERED


def test_ac5_publishes_in_id_order_with_the_documented_message(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED, Topic.POSTING_CLASSIFIED)
    wanted: dict[Topic, list[int]] = {DISCOVERED: [], Topic.POSTING_CLASSIFIED: []}
    for i in range(6):
        topic = DISCOVERED if i % 2 == 0 else Topic.POSTING_CLASSIFIED
        fields: dict[str, int | str | None] = {
            "posting_id": i,
            "source_key": f"src-{i}",
            "board_id": None,
        }
        wanted[topic].append(enqueue_commit(ev.core, topic, "7", fields))

    result = ev.relay()

    assert result.published == 6
    assert not result.locked_out
    assert result.failed_id is None
    assert unpublished_ids(ev.core) == []
    with ev.db.owner.connect() as conn:
        stored = {
            int(r.id): r.payload for r in conn.execute(text("SELECT id, payload FROM ops.outbox"))
        }
    for topic, ids in wanted.items():
        messages = read_topic(ev.bootstrap, ev.name(topic))
        assert event_ids(messages) == ids
        for message in messages:
            assert message.key_text == "7"
            assert message.value == json.dumps(
                stored[message.number("event_id")], separators=(",", ":")
            ).encode("utf-8")
            body = message.payload()
            assert body["v"] == 1
            assert body["replay"] is False
    second = ev.relay()
    assert (second.published, second.locked_out, second.failed_id) == (0, False, None)


def test_ac5_unicode_and_null_values_survive_the_relay(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    hebrew = "תל-אביב-" + "ש" * 20
    enqueue_commit(ev.core, DISCOVERED, "1", {"source_key": hebrew, "company_id": None})
    assert ev.relay().published == 1
    (message,) = read_topic(ev.bootstrap, ev.name(DISCOVERED))
    assert message.payload() == {
        "v": 1,
        "replay": False,
        "source_key": hebrew,
        "company_id": None,
    }


def test_ac5_replay_flag_is_carried_into_the_message(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": 1}, replay=True)
    assert ev.relay().published == 1
    (message,) = read_topic(ev.bootstrap, ev.name(DISCOVERED))
    assert message.payload()["replay"] is True


def test_ac6_each_keys_events_stay_in_outbox_order_per_partition(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    keys = ["key-a", "key-b", "key-c"]
    by_key: dict[str, list[int]] = {k: [] for k in keys}
    for i in range(20):
        key = keys[i % 3]
        by_key[key].append(enqueue_commit(ev.core, DISCOVERED, key, {"posting_id": i}))

    assert ev.relay().published == 20

    messages = read_topic(ev.bootstrap, ev.name(DISCOVERED))
    assert len(messages) == 20
    for key, ids in by_key.items():
        of_key = [m for m in messages if m.key_text == key]
        assert len({m.partition for m in of_key}) == 1
        assert event_ids(of_key) == ids


def test_ac7_timestamp_is_the_created_at_in_milliseconds_exactly(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    event_id = enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": 1})
    with ev.db.owner.begin() as conn:
        conn.execute(
            text("UPDATE ops.outbox SET created_at = '2021-03-04 05:06:07.123+00' WHERE id = :i"),
            {"i": event_id},
        )
    expected = int(datetime(2021, 3, 4, 5, 6, 7, tzinfo=UTC).timestamp()) * 1000 + 123

    assert ev.relay().published == 1

    (message,) = read_topic(ev.bootstrap, ev.name(DISCOVERED))
    assert message.timestamp_ms == expected


def test_ac7_timestamp_of_a_fresh_row_matches_its_created_at(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    event_id = enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": 1})
    created_at = scalar(ev.db.owner, "SELECT created_at FROM ops.outbox WHERE id = :i", i=event_id)
    assert ev.relay().published == 1
    (message,) = read_topic(ev.bootstrap, ev.name(DISCOVERED))
    assert abs(message.timestamp_ms - round(created_at.timestamp() * 1000)) <= 1


def test_ac8_batch_size_limits_each_pass(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(relay_batch_size=10)
    ids = [enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": i}) for i in range(25)]
    producer = make_producer(settings)

    published = [relay_once(ev.core, producer, settings).published for _ in range(4)]

    assert published == [10, 10, 5, 0]
    assert event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED))) == ids


def test_ac9_a_failed_row_stops_the_pass_and_later_rows_wait(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    r1 = enqueue_commit(ev.core, DISCOVERED, "5", {"posting_id": 1})
    r2 = enqueue_commit(ev.core, DISCOVERED, "5", {"posting_id": 2})
    r3 = enqueue_commit(ev.core, Topic.COMPANY_CHANGED, "5", {"company_id": 3})
    r4 = enqueue_commit(ev.core, DISCOVERED, "5", {"posting_id": 4})
    r5 = enqueue_commit(ev.core, DISCOVERED, "5", {"posting_id": 5})

    first = ev.relay()

    assert first.published == 2
    assert first.failed_id == r3
    assert published_ids(ev.core) == [r1, r2]
    assert unpublished_ids(ev.core) == [r3, r4, r5]
    assert event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED))) == [r1, r2]

    ev.ensure(Topic.COMPANY_CHANGED)
    second = ev.relay()

    assert second.published == 3
    assert second.failed_id is None
    assert unpublished_ids(ev.core) == []
    assert event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED))) == [r1, r2, r4, r5]
    assert event_ids(read_topic(ev.bootstrap, ev.name(Topic.COMPANY_CHANGED))) == [r3]


def test_ac9_a_row_with_an_unknown_topic_value_fails_and_is_logged(
    ev: EventsEnv, caplog: pytest.LogCaptureFixture
) -> None:
    ev.ensure(DISCOVERED)
    r1 = enqueue_commit(ev.core, DISCOVERED, "5", {"posting_id": 1})
    bad = insert_outbox_row_directly(ev.core, "not.a.topic", "5")
    r3 = enqueue_commit(ev.core, DISCOVERED, "5", {"posting_id": 3})

    with caplog.at_level(logging.ERROR):
        result = ev.relay()

    assert result.published == 1
    assert result.failed_id == bad
    assert published_ids(ev.core) == [r1]
    assert unpublished_ids(ev.core) == [bad, r3]
    assert event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED))) == [r1]
    errors = [
        r
        for r in caplog.records
        if r.levelno >= logging.ERROR
        and r.name.startswith("job_radar.events")
        and str(bad) in r.getMessage()
    ]
    assert errors, "expected an ERROR log naming the outbox id of the bad row"


def test_ac10_unreachable_broker_marks_nothing_and_keeps_the_rows(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    ids = [enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": i}) for i in range(3)]
    closed = ev.with_settings(kafka_bootstrap_servers=f"127.0.0.1:{free_port()}")

    result = ev.relay(closed)

    assert result.published == 0
    assert not result.locked_out
    assert result.failed_id == ids[0]
    assert unpublished_ids(ev.core) == ids
    assert read_topic(ev.bootstrap, ev.name(DISCOVERED)) == []

    healthy = ev.relay()

    assert healthy.published == 3
    assert event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED))) == ids


def test_ac11_relay_crash_window_duplicates_are_handled_once(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    ids = [enqueue_commit(ev.core, DISCOVERED, str(i), {"posting_id": i}) for i in range(3)]
    assert ev.relay().published == 3
    # The state after "published, then crashed before marking the rows sent".
    with ev.core.begin() as conn:
        conn.execute(text("UPDATE ops.outbox SET published_at = NULL"))
    assert unpublished_ids(ev.core) == ids

    again = ev.relay()

    assert again.published == 3
    messages = read_topic(ev.bootstrap, ev.name(DISCOVERED))
    assert sorted(event_ids(messages)) == sorted(ids + ids)
    name = ev.consumer_name()
    probe = Probe(ev.stem)
    runner = ev.runner(name, (DISCOVERED,), probe)

    outcomes = drain(runner, 6)

    assert outcomes.count(Outcome.PROCESSED) == 3
    assert outcomes.count(Outcome.DUPLICATE) == 3
    assert sorted(probe.called_ids()) == sorted(ids)
    assert all(probe.effects(ev.core, i) == 1 for i in ids)
    assert processed_ids(ev.core, name) == sorted(ids)


def test_ac13_a_held_lock_locks_the_relay_out_until_that_connection_dies(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    ids = [enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": i}) for i in range(2)]
    holder = ev.core.connect()
    try:
        holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": RELAY_LOCK_ID})
        pid = holder.execute(text("SELECT pg_backend_pid()")).scalar_one()

        blocked = ev.relay()

        assert blocked.locked_out
        assert blocked.published == 0
        assert blocked.failed_id is None
        assert unpublished_ids(ev.core) == ids
        assert read_topic(ev.bootstrap, ev.name(DISCOVERED)) == []

        killed = scalar(ev.db.owner, "SELECT pg_terminate_backend(:p, 10000)", p=pid)
        assert killed is True
    finally:
        holder.invalidate()
        holder.close()

    takeover = ev.relay()

    assert not takeover.locked_out
    assert takeover.published == 2
    assert event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED))) == ids


def test_ac14_two_relays_at_once_publish_every_row_exactly_once_in_order(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(relay_batch_size=10)
    ids = [enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": i}) for i in range(50)]
    engines = [ev.core, make_engine(ev.core.url.render_as_string(hide_password=False))]
    start = threading.Barrier(2)

    def worker(engine_index: int) -> list[RelayResult]:
        producer = make_producer(settings)
        results: list[RelayResult] = []
        start.wait(timeout=30)
        end = time.monotonic() + 60
        while time.monotonic() < end:
            result = relay_once(engines[engine_index], producer, settings)
            results.append(result)
            if result.failed_id is not None or (result.published == 0 and not result.locked_out):
                break
        return results

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [f.result(timeout=90) for f in [pool.submit(worker, i) for i in (0, 1)]]
    finally:
        engines[1].dispose()

    assert all(r.failed_id is None for results in outcomes for r in results)
    assert sum(r.published for results in outcomes for r in results) == 50
    assert unpublished_ids(ev.core) == []
    assert event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED))) == ids


def test_ac15_relay_and_consumer_work_as_the_radar_core_role(ev: EventsEnv) -> None:
    assert scalar(ev.core, "SELECT current_user") == "radar_core"
    ev.ensure(DISCOVERED)
    event_id = enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": 1})
    assert ev.relay().published == 1
    name = ev.consumer_name()
    runner = ev.runner(name, (DISCOVERED,), Probe(ev.stem))

    step_until(runner, Outcome.PROCESSED)

    assert processed_ids(ev.core, name) == [event_id]


@pytest.fixture
def relay_thread(ev: EventsEnv) -> Iterator[tuple[threading.Thread, threading.Event]]:
    """``run_relay`` in a thread; always stopped at teardown."""
    stop = threading.Event()
    settings = ev.settings
    producer = make_producer(settings)
    thread = threading.Thread(
        target=run_relay, args=(ev.core, producer, settings, stop), daemon=True
    )
    thread.start()
    try:
        yield thread, stop
    finally:
        stop.set()
        thread.join(timeout=20)


def test_ac16_run_relay_publishes_a_row_inserted_while_running(
    ev: EventsEnv, relay_thread: tuple[threading.Thread, threading.Event]
) -> None:
    thread, stop = relay_thread
    ev.ensure(DISCOVERED)
    assert thread.is_alive()

    event_id = enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": 1})

    wait_until(lambda: published_ids(ev.core) == [event_id], "relay marks the new row sent")
    assert event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED))) == [event_id]
    stopped_at = time.monotonic()
    stop.set()
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert time.monotonic() - stopped_at < 10


def test_ac16_run_relay_returns_promptly_even_with_a_long_poll_interval(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(relay_poll_seconds=60.0)
    event_id = enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": 1})
    stop = threading.Event()
    thread = threading.Thread(
        target=run_relay, args=(ev.core, make_producer(settings), settings, stop), daemon=True
    )
    thread.start()
    try:
        # Once the row is marked sent, the next pass is empty and the relay waits 60 s.
        wait_until(lambda: published_ids(ev.core) == [event_id], "relay marks the row sent")
        stopped_at = time.monotonic()
        stop.set()
        thread.join(timeout=10)
        assert not thread.is_alive()
        assert time.monotonic() - stopped_at < 10
    finally:
        stop.set()


def test_ac16_cli_once_publishes_pending_rows_and_exits_zero(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    ids = [enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": i}) for i in range(3)]

    done = run_module(
        "job_radar.events.relay",
        "--once",
        env={
            "RADAR_DB_CORE_URL": ev.core.url.render_as_string(hide_password=False),
            "RADAR_KAFKA_BOOTSTRAP_SERVERS": ev.bootstrap,
            "RADAR_TOPIC_PREFIX": ev.prefix,
            "RADAR_DELIVERY_TIMEOUT_SECONDS": "5",
        },
    )

    assert done.returncode == 0, done.stderr
    assert unpublished_ids(ev.core) == []
    assert event_ids(read_topic(ev.bootstrap, ev.name(DISCOVERED))) == ids


def test_relay_pass_over_an_empty_outbox_does_nothing(ev: EventsEnv) -> None:
    result = ev.relay()
    assert (result.published, result.locked_out, result.failed_id) == (0, False, None)
