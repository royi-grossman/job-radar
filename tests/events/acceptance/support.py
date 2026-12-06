"""Helpers for the events acceptance tests.

Only the public interface in ``job_radar.events.api`` is used to drive the
system. Plain Kafka and Postgres clients observe the results from outside.
"""

import contextlib
import dataclasses
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from confluent_kafka import (
    OFFSET_BEGINNING,
    Consumer,
    ConsumerGroupTopicPartitions,
    KafkaError,
    KafkaException,
    Message,
    Producer,
    TopicPartition,
)
from confluent_kafka.admin import AdminClient
from confluent_kafka.admin._config import ConfigResource
from confluent_kafka.cimpl import NewTopic
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from job_radar.events.api import (
    ConsumerRunner,
    ConsumerSpec,
    Event,
    Handler,
    Outcome,
    RelayResult,
    Topic,
    enqueue,
    ensure_topics,
    make_producer,
    relay_once,
)
from job_radar.settings import EventSettings
from tests.conftest import ROOT, MigratedDb

DEFAULT_DEADLINE = 30.0


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def free_port() -> int:
    """A TCP port nothing listens on (bound and released again)."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_until(
    predicate: Callable[[], bool], what: str, deadline: float = DEFAULT_DEADLINE
) -> None:
    """Poll a condition until a deadline; used for things that happen in another thread."""
    end = time.monotonic() + deadline
    while not predicate():
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {what}")
        time.sleep(0.05)


def run_module(
    module: str, *args: str, env: Mapping[str, str], timeout: float = 120.0
) -> "subprocess.CompletedProcess[str]":
    """Run ``python -m module args`` as a subprocess with the given RADAR_* environment."""
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        env={**os.environ, **env},
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


# ------------------------------------------------------------------ Kafka reading


@dataclass(slots=True, frozen=True)
class Msg:
    """One Kafka message as seen by an independent reader."""

    partition: int
    offset: int
    key: bytes | None
    value: bytes | None
    headers: Mapping[str, bytes]
    timestamp_ms: int

    @property
    def key_text(self) -> str:
        assert self.key is not None
        return self.key.decode("utf-8")

    def text(self, name: str) -> str:
        assert name in self.headers, f"header {name!r} missing, have {sorted(self.headers)}"
        return self.headers[name].decode("utf-8")

    def number(self, name: str) -> int:
        return int(self.text(name))

    def payload(self) -> dict[str, Any]:
        assert self.value is not None
        decoded = json.loads(self.value)
        assert isinstance(decoded, dict)
        return decoded


def _as_bytes(value: str | bytes | None) -> bytes | None:
    if value is None or isinstance(value, bytes):
        return value
    return value.encode("utf-8")


def _required(value: int | None) -> int:
    assert value is not None
    return value


def _to_msg(message: Message) -> Msg:
    raw = message.headers() or []
    pairs = raw.items() if isinstance(raw, dict) else raw
    headers = {name: _as_bytes(value) or b"" for name, value in pairs}
    return Msg(
        partition=_required(message.partition()),
        offset=_required(message.offset()),
        key=_as_bytes(message.key()),
        value=_as_bytes(message.value()),
        headers=headers,
        timestamp_ms=message.timestamp()[1],
    )


def admin_client(bootstrap: str) -> AdminClient:
    return AdminClient({"bootstrap.servers": bootstrap})


def topic_names(bootstrap: str, prefix: str = "") -> set[str]:
    metadata = admin_client(bootstrap).list_topics(timeout=10)
    return {name for name in metadata.topics if name.startswith(prefix)}


def partition_count(bootstrap: str, topic: str) -> int:
    metadata = admin_client(bootstrap).list_topics(topic, timeout=10)
    return len(metadata.topics[topic].partitions)


def topic_config(bootstrap: str, topic: str) -> dict[str, str | None]:
    admin = admin_client(bootstrap)
    resource = ConfigResource(ConfigResource.Type.TOPIC, topic)
    entries = admin.describe_configs([resource])[resource].result()
    return {name: entry.value for name, entry in entries.items()}


def create_topic_directly(bootstrap: str, topic: str, partitions: int = 1) -> None:
    """Create a topic without ``ensure_topics`` (for tests that need an odd layout)."""
    admin = admin_client(bootstrap)  # keep a reference: a collected client cancels its futures
    futures = admin.create_topics(
        [NewTopic(topic, num_partitions=partitions, replication_factor=1)]
    )
    futures[topic].result()


def delete_topics_with_prefix(bootstrap: str, prefix: str) -> None:
    names = sorted(topic_names(bootstrap, prefix))
    if not names:
        return
    admin = admin_client(bootstrap)
    for future in admin.delete_topics(names, operation_timeout=30).values():
        with contextlib.suppress(KafkaException):
            future.result()


def _watermarks(reader: Consumer, tp: TopicPartition) -> tuple[int, int]:
    """Watermarks, retrying while a just-created partition has no leader yet."""
    end = time.monotonic() + 15
    while True:
        try:
            return reader.get_watermark_offsets(tp, timeout=10, cached=False)
        except KafkaException as exc:
            retriable = exc.args[0].code() in (
                KafkaError.NOT_LEADER_FOR_PARTITION,
                KafkaError.LEADER_NOT_AVAILABLE,
                KafkaError.UNKNOWN_TOPIC_OR_PART,
            )
            if not retriable or time.monotonic() > end:
                raise
            time.sleep(0.2)


def read_topic(bootstrap: str, topic: str, deadline: float = DEFAULT_DEADLINE) -> list[Msg]:
    """Everything in a topic up to its end offsets now, sorted by (partition, offset).

    A topic that does not exist reads as empty.
    """
    metadata = admin_client(bootstrap).list_topics(topic, timeout=10)
    info = metadata.topics.get(topic)
    if info is None or info.error is not None:
        return []
    reader = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": f"reader-{uuid.uuid4().hex}",
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
        }
    )
    try:
        partitions = [TopicPartition(topic, p, OFFSET_BEGINNING) for p in sorted(info.partitions)]
        expected = 0
        for tp in partitions:
            low, high = _watermarks(reader, tp)
            expected += high - low
        reader.assign(partitions)
        found: list[Msg] = []
        end = time.monotonic() + deadline
        while len(found) < expected:
            if time.monotonic() > end:
                raise AssertionError(f"read {len(found)} of {expected} messages from {topic}")
            message = reader.poll(1.0)
            if message is None:
                continue
            if message.error() is not None:
                raise KafkaException(message.error())
            found.append(_to_msg(message))
    finally:
        reader.close()
    return sorted(found, key=lambda m: (m.partition, m.offset))


def read_partition(bootstrap: str, topic: str, partition: int) -> list[Msg]:
    return [m for m in read_topic(bootstrap, topic) if m.partition == partition]


def event_ids(messages: Iterable[Msg]) -> list[int]:
    return [m.number("event_id") for m in messages]


# ------------------------------------------------------------------ Kafka writing


def payload_bytes(
    fields: Mapping[str, int | str | None] | None = None, *, replay: bool = False
) -> bytes:
    body: dict[str, Any] = {"v": 1, "replay": replay, **(fields or {})}
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def produce_raw(
    bootstrap: str,
    topic: str,
    *,
    key: str | None,
    value: bytes | None,
    event_id: int | None,
    partition: int = -1,
    timestamp_ms: int = 0,
    headers: Mapping[str, bytes] | None = None,
) -> tuple[int, int]:
    """Produce one message directly and return (partition, offset) once confirmed."""
    delivered: list[tuple[KafkaError | None, Message]] = []

    def done(err: KafkaError | None, message: Message) -> None:
        delivered.append((err, message))

    header_list: list[tuple[str, str | bytes | None]] = []
    if event_id is not None:
        header_list.append(("event_id", str(event_id).encode("ascii")))
    header_list.extend((name, raw) for name, raw in (headers or {}).items())
    producer = Producer({"bootstrap.servers": bootstrap, "message.timeout.ms": 15000})
    producer.produce(
        topic,
        value=value,
        key=key,
        partition=partition,
        timestamp=timestamp_ms,
        headers=header_list or None,
        on_delivery=done,
    )
    producer.flush(30)
    assert len(delivered) == 1, f"no delivery report for {topic}"
    err, message = delivered[0]
    assert err is None, f"produce to {topic} failed: {err}"
    return _required(message.partition()), _required(message.offset())


def send_event(
    bootstrap: str,
    topic: str,
    *,
    event_id: int,
    key: str,
    fields: Mapping[str, int | str | None] | None = None,
    replay: bool = False,
    partition: int = -1,
    timestamp_ms: int = 0,
) -> tuple[int, int]:
    return produce_raw(
        bootstrap,
        topic,
        key=key,
        value=payload_bytes(fields, replay=replay),
        event_id=event_id,
        partition=partition,
        timestamp_ms=timestamp_ms,
    )


def retry_headers(retries: int, not_before_ms: int, first_failed_ms: int) -> dict[str, bytes]:
    return {
        "retries": str(retries).encode("ascii"),
        "not_before_ms": str(not_before_ms).encode("ascii"),
        "first_failed_ms": str(first_failed_ms).encode("ascii"),
    }


def try_produce(bootstrap: str, topic: str) -> KafkaError | None:
    """Produce to a topic with a short timeout; returns the delivery error, if any."""
    delivered: list[KafkaError | None] = []

    def done(err: KafkaError | None, _message: Message) -> None:
        delivered.append(err)

    producer = Producer({"bootstrap.servers": bootstrap, "message.timeout.ms": 4000})
    producer.produce(topic, value=b"{}", key="k", on_delivery=done)
    producer.flush(20)
    assert len(delivered) == 1
    return delivered[0]


# ------------------------------------------------------------------ consumer groups


def committed_offset(bootstrap: str, group: str, topic: str, partition: int) -> int | None:
    """The committed offset of a group (the next offset to read), or None."""
    admin = admin_client(bootstrap)
    request = ConsumerGroupTopicPartitions(group, [TopicPartition(topic, partition)])
    result = admin.list_consumer_group_offsets([request])[group].result()
    for tp in result.topic_partitions:
        if tp.topic == topic and tp.partition == partition:
            return tp.offset if tp.offset >= 0 else None
    return None


def rewind_group(
    bootstrap: str,
    group: str,
    topic: str,
    partition: int,
    offset: int,
    deadline: float = DEFAULT_DEADLINE,
) -> None:
    """Move a group's committed offset with the admin API (the group must be empty)."""
    admin = admin_client(bootstrap)
    end = time.monotonic() + deadline
    while True:
        request = ConsumerGroupTopicPartitions(group, [TopicPartition(topic, partition, offset)])
        problem: object
        try:
            result = admin.alter_consumer_group_offsets([request])[group].result()
            problems = [tp.error for tp in result.topic_partitions if tp.error is not None]
            if not problems:
                return
            problem = problems[0]
        except KafkaException as exc:
            problem = exc
        if time.monotonic() > end:
            raise AssertionError(f"could not rewind group {group}: {problem}")
        time.sleep(0.2)


# ------------------------------------------------------------------ runner stepping


def step_until(
    runner: ConsumerRunner,
    outcome: Outcome,
    deadline: float = DEFAULT_DEADLINE,
    *,
    tolerate: frozenset[Outcome] = frozenset({Outcome.IDLE}),
) -> tuple[int, int]:
    """Step until the runner returns ``outcome``; return the (start, end) ms of that step.

    ``IDLE`` (the first polls before the group has joined) is always tolerated;
    any other outcome that is not wanted or listed in ``tolerate`` fails at once.
    """
    end = time.monotonic() + deadline
    seen: list[Outcome] = []
    while time.monotonic() < end:
        before = now_ms()
        got = runner.step(timeout=1.0)
        after = now_ms()
        if got == outcome:
            return before, after
        seen.append(got)
        if got not in tolerate and got != Outcome.IDLE:
            raise AssertionError(f"wanted {outcome}, got {got} (earlier steps: {seen})")
    raise AssertionError(f"wanted {outcome} within {deadline}s, steps were {seen[-10:]}")


def drain(runner: ConsumerRunner, count: int, deadline: float = DEFAULT_DEADLINE) -> list[Outcome]:
    """Step until ``count`` non-idle outcomes were returned, and return them."""
    end = time.monotonic() + deadline
    got: list[Outcome] = []
    while len(got) < count:
        if time.monotonic() > end:
            raise AssertionError(f"only {got} after {deadline}s, wanted {count} outcomes")
        outcome = runner.step(timeout=1.0)
        if outcome != Outcome.IDLE:
            got.append(outcome)
    return got


def step_while(
    runner: ConsumerRunner,
    done: Callable[[], bool],
    what: str,
    deadline: float = DEFAULT_DEADLINE,
) -> list[Outcome]:
    """Step until a condition holds; returns every outcome seen."""
    end = time.monotonic() + deadline
    seen: list[Outcome] = []
    while not done():
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for: {what}; outcomes {seen[-10:]}")
        seen.append(runner.step(timeout=1.0))
    return seen


class Health:
    """A health check the test controls."""

    __slots__ = ("checks", "ok")

    def __init__(self, ok: bool) -> None:
        self.ok = ok
        self.checks = 0

    def __call__(self) -> bool:
        self.checks += 1
        return self.ok


class Switch:
    """A flag a handler script reads (for 'the handler is fixed now')."""

    __slots__ = ("on",)

    def __init__(self, on: bool = False) -> None:
        self.on = on


class Probe:
    """A test handler: writes one ``ops.source_run`` row per call, records the call.

    The write comes first, so a script that raises afterwards proves the
    transaction rolled the write back. ``script(call_number, event)`` may raise.
    """

    __slots__ = ("calls", "script", "tag")

    def __init__(self, tag: str, script: Callable[[int, Event], None] | None = None) -> None:
        self.tag = tag
        self.script = script
        self.calls: list[Event] = []

    def __call__(self, session: Session, event: Event) -> None:
        self.calls.append(event)
        session.execute(
            text("INSERT INTO ops.source_run (source_key, status) VALUES (:k, 'ok')"),
            {"k": f"{self.tag}:{event.event_id}"},
        )
        if self.script is not None:
            self.script(len(self.calls), event)

    def called_ids(self) -> list[int]:
        return [event.event_id for event in self.calls]

    def effects(self, engine: Engine, event_id: int) -> int:
        return int(
            scalar(
                engine,
                "SELECT count(*) FROM ops.source_run WHERE source_key = :k",
                k=f"{self.tag}:{event_id}",
            )
        )


# ------------------------------------------------------------------ database


def scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar_one()


def processed_ids(engine: Engine, consumer: str) -> list[int]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT event_id FROM ops.processed_event WHERE consumer = :c ORDER BY event_id"),
            {"c": consumer},
        )
        return [int(row[0]) for row in rows]


def processed_rows(engine: Engine, consumer: str) -> list[tuple[int, Any]]:
    """(event_id, at) of every processed_event row of a consumer."""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT event_id, at FROM ops.processed_event WHERE consumer = :c ORDER BY event_id"
            ),
            {"c": consumer},
        )
        return [(int(row[0]), row[1]) for row in rows]


def unpublished_ids(engine: Engine) -> list[int]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id FROM ops.outbox WHERE published_at IS NULL ORDER BY id")
        )
        return [int(row[0]) for row in rows]


def published_ids(engine: Engine) -> list[int]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id FROM ops.outbox WHERE published_at IS NOT NULL ORDER BY id")
        )
        return [int(row[0]) for row in rows]


def enqueue_commit(
    engine: Engine,
    topic: Topic,
    key: int | str,
    fields: Mapping[str, int | str | None] | None = None,
    *,
    replay: bool = False,
) -> int:
    """``enqueue`` in its own transaction, committed; returns the event id."""
    with Session(engine) as session:
        event_id = enqueue(session, topic, key, fields or {}, replay=replay)
        session.commit()
    return event_id


def insert_outbox_row_directly(engine: Engine, topic: str, key: str) -> int:
    """A row written by SQL, to get a topic value that ``enqueue`` would refuse."""
    with engine.begin() as conn:
        return int(
            conn.execute(
                text(
                    "INSERT INTO ops.outbox (topic, key, payload) "
                    "VALUES (:t, :k, CAST(:p AS jsonb)) RETURNING id"
                ),
                {"t": topic, "k": key, "p": '{"v":1,"replay":false}'},
            ).scalar_one()
        )


# ------------------------------------------------------------------ the per-test environment


@dataclass(slots=True)
class EventsEnv:
    """One test's database, topic prefix, consumer-name stem and settings."""

    db: MigratedDb
    bootstrap: str
    stem: str
    settings: EventSettings
    _runners: list[ConsumerRunner] = field(default_factory=list)

    @property
    def core(self) -> Engine:
        """The ``radar_core`` engine: the role the relay and consumers really use."""
        return self.db.core

    @property
    def prefix(self) -> str:
        return self.settings.topic_prefix

    def with_settings(self, **changes: Any) -> EventSettings:
        return dataclasses.replace(self.settings, **changes)

    def name(self, topic: Topic) -> str:
        return f"{self.prefix}{topic.value}"

    def retry_name(self, topic: Topic) -> str:
        return f"{self.prefix}{topic.value}.retry"

    def dlq_name(self, topic: Topic) -> str:
        return f"{self.prefix}{topic.value}.dlq"

    def consumer_name(self, tag: str = "", version: int = 1) -> str:
        return f"{self.stem}{tag}-v{version}"

    def ensure(self, *topics: Topic, settings: EventSettings | None = None) -> tuple[str, ...]:
        return ensure_topics(settings or self.settings, list(topics))

    def relay(
        self, settings: EventSettings | None = None, producer: Producer | None = None
    ) -> RelayResult:
        used = settings or self.settings
        return relay_once(self.core, producer or make_producer(used), used)

    def runner(
        self,
        name: str,
        topics: tuple[Topic, ...],
        handler: Handler,
        *,
        retry: bool = False,
        health_check: Callable[[], bool] | None = None,
        settings: EventSettings | None = None,
    ) -> ConsumerRunner:
        spec = ConsumerSpec(name=name, topics=topics, handler=handler)
        runner = ConsumerRunner(
            spec, self.core, settings or self.settings, retry=retry, health_check=health_check
        )
        self._runners.append(runner)
        return runner

    def close(self) -> None:
        for runner in self._runners:
            with contextlib.suppress(Exception):
                runner.close()
        delete_topics_with_prefix(self.bootstrap, self.prefix)
