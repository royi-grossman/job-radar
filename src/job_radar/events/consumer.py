"""Consumer runner: reads topics under a versioned identity and handles each event once."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

from confluent_kafka import (
    Consumer,
    KafkaError,
    KafkaException,
    Message,
    Producer,
    TopicPartition,
)
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import Session

from job_radar.events.delivery import epoch_ms, make_producer, produce_confirmed
from job_radar.events.topics import TOPIC_SPECS, Topic, dlq_topic, kafka_topic, retry_topic
from job_radar.obs import api as obs
from job_radar.settings import EventSettings

__all__ = [
    "ConsumerRunner",
    "ConsumerSpec",
    "Event",
    "Handler",
    "Outcome",
    "TemporaryError",
    "TemporaryKind",
]

log = logging.getLogger("job_radar.events")

HEALTH_TIMEOUT_SECONDS: Final = 5.0
MAX_ERROR_LENGTH: Final = 500
MAX_TRACEPARENT_LENGTH: Final = 128
LAG_REFRESH_SECONDS: Final = 2.0
COMMITTED_TIMEOUT_SECONDS: Final = 1.0
RECOVER_WAIT_SECONDS: Final = 1.0
_NAME: Final = re.compile(r"^[a-z][a-z0-9_]*-v[0-9]+$")
_FIRST_RUN = text(
    "SELECT COALESCE(min(at), now()) FROM ops.processed_event WHERE consumer = :consumer"
)
_CLAIM = text(
    "INSERT INTO ops.processed_event (consumer, event_id) VALUES (:consumer, :event_id) "
    "ON CONFLICT DO NOTHING RETURNING event_id"
)


class _DependencyDown(Exception):
    """Postgres or Kafka cannot be reached: wait, do not retry or dead-letter."""


class _Malformed(Exception):
    """The message is not an event this runner can read."""


@dataclass(slots=True, frozen=True)
class Event:
    """One event as the handler sees it."""

    event_id: int
    topic: Topic
    key: str
    payload: Mapping[str, Any]
    timestamp_ms: int
    replay: bool
    # The W3C traceparent the event was written under, if it had one.
    traceparent: str | None = None


class TemporaryKind(StrEnum):
    """Why a temporary error happened: ``QUOTA`` is HTTP 429, ``OTHER`` is a timeout or 5xx."""

    QUOTA = "quota"
    OTHER = "other"


class TemporaryError(Exception):
    """A handler raises this for errors that are expected to pass (429, timeout, 5xx)."""

    def __init__(self, message: str, kind: TemporaryKind = TemporaryKind.OTHER) -> None:
        super().__init__(message)
        self.kind = kind


Handler = Callable[[Session, Event], None]


@dataclass(slots=True, frozen=True)
class ConsumerSpec:
    """A consumer version: ``name`` is its identity (for example ``classifier-v4``)."""

    name: str
    topics: tuple[Topic, ...]
    handler: Handler

    def __post_init__(self) -> None:
        if _NAME.fullmatch(self.name) is None:
            raise ValueError(f"consumer name {self.name!r} must look like 'classifier-v4'")


class Outcome(StrEnum):
    """What one ``step`` did."""

    IDLE = "idle"
    PROCESSED = "processed"
    DUPLICATE = "duplicate"
    PARKED = "parked"
    DEAD_LETTERED = "dead_lettered"
    PAUSED = "paused"


# The outcomes that mean one event was dealt with (and its offset committed).
_DEALT_WITH: Final = frozenset(
    {Outcome.PROCESSED, Outcome.DUPLICATE, Outcome.PARKED, Outcome.DEAD_LETTERED}
)


def _header(msg: Message, name: str) -> bytes | None:
    raw = msg.headers() or []
    items = raw.items() if isinstance(raw, dict) else raw
    for key, value in items:
        if key == name:
            return value.encode() if isinstance(value, str) else value
    return None


def _int_header(msg: Message, name: str, default: int) -> int:
    raw = _header(msg, name)
    return int(raw) if raw is not None and raw.isdigit() else default


def _traceparent(msg: Message) -> str | None:
    """The ``traceparent`` header as text, or None; a bad value is passed on as it is."""
    raw = _header(msg, "traceparent")
    if not raw or len(raw) > MAX_TRACEPARENT_LENGTH:
        return None
    return raw.decode("ascii", "replace")


def _now_ms() -> int:
    return int(time.time() * 1000)


def _position(msg: Message) -> TopicPartition:
    """The topic, partition and offset of a message."""
    return TopicPartition(msg.topic() or "", msg.partition() or 0, msg.offset() or 0)


class ConsumerRunner:
    """Reads one consumer version's topics, one message per ``step``."""

    def __init__(
        self,
        spec: ConsumerSpec,
        engine: Engine,
        settings: EventSettings,
        *,
        retry: bool = False,
        health_check: Callable[[], bool] | None = None,
    ) -> None:
        self._spec = spec
        self._engine = engine
        self._settings = settings
        self._retry = retry
        self._health_check = health_check
        self._origins: dict[str, Topic] = {}
        for topic in spec.topics:
            if not retry:
                self._origins[kafka_topic(topic, settings)] = topic
            elif TOPIC_SPECS[topic].one_event_per_key:
                self._origins[retry_topic(topic, settings)] = topic
        if not self._origins:
            raise ValueError("none of the topics has a retry topic")
        with engine.connect() as conn:
            first_run = conn.execute(_FIRST_RUN, {"consumer": spec.name}).scalar_one()
        # Events created before this consumer version first ran are being caught up (replay).
        self._first_run_ms = epoch_ms(first_run)
        self._consumer = Consumer(
            {
                "bootstrap.servers": settings.kafka_bootstrap_servers,
                "group.id": spec.name + ".retry" if retry else spec.name,
                "enable.auto.commit": False,
                "auto.offset.reset": "earliest",
            }
        )
        self._producer: Producer | None = None
        self._streak = 0
        self._halted = False
        self._down = False
        self._last_check = 0.0
        # Partitions paused after a temporary error on an ordered topic (until healthy).
        self._held: set[tuple[str, int]] = set()
        # Retry partitions paused until a wall-clock time (seconds since the epoch).
        self._waiting: dict[tuple[str, int], float] = {}
        self._consumer.subscribe(
            list(self._origins), on_assign=self._on_assign, on_revoke=self._on_revoke
        )
        # What the lag gauge reports; the loop thread refreshes it (see `_refresh_lag`).
        self._lag_snapshot: list[tuple[str, str, int]] = []
        self._lag_due = 0.0
        # The next offset to read per partition: the committed one at first, then ours.
        self._next_offset: dict[tuple[str, int], int] = {}
        obs.prime_consumer(spec.name)
        obs.watch_lag(self._lag)

    def step(self, timeout: float = 1.0) -> Outcome:
        """Poll once and handle at most one message.

        While a dependency is down the runner is paused: ``step`` returns ``PAUSED`` and
        handles nothing until the health check passes.
        """
        outcome = self._step(timeout)
        if outcome in _DEALT_WITH:
            obs.events_handled(self._spec.name, outcome.value)
        if obs.enabled():
            self._refresh_lag()
        return outcome

    def _lag(self) -> list[tuple[str, str, int]]:
        """The last lag per topic, as ``_refresh_lag`` left it (read by the telemetry thread)."""
        return self._lag_snapshot

    def _refresh_lag(self) -> None:
        """Work out the events waiting per topic: end offset minus the next offset to read.

        It runs in the loop thread, every ``LAG_REFRESH_SECONDS``, and asks the client only
        for what it already knows (the end offsets it last saw). The one call to the broker
        is for the committed offset of a newly assigned partition, with a short timeout. The
        telemetry thread must not call the consumer itself: those calls queue up behind the
        loop's own.
        """
        now = time.monotonic()
        if now < self._lag_due:
            return
        self._lag_due = now + LAG_REFRESH_SECONDS
        try:
            totals: dict[Topic, int] = {}
            assigned = self._consumer.assignment()
            self._read_committed(assigned)
            for tp in assigned:
                origin = self._origins.get(tp.topic)
                if origin is None:
                    continue
                low, high = self._consumer.get_watermark_offsets(tp, cached=True)
                position = self._next_offset.get((tp.topic, tp.partition), low)
                if high >= 0 and position >= 0:
                    totals[origin] = totals.get(origin, 0) + max(0, high - position)
        except KafkaException as exc:
            log.debug("consumer %s: lag not refreshed: %s", self._spec.name, exc)
            return
        self._lag_snapshot = [(self._spec.name, t.value, lag) for t, lag in totals.items()]

    def _read_committed(self, assigned: list[TopicPartition]) -> None:
        """Start the position of each new partition at the group's committed offset.

        A partition with no commit yet stays unknown and counts from its first event.
        """
        new = [tp for tp in assigned if (tp.topic, tp.partition) not in self._next_offset]
        if not new:
            return
        for tp in self._consumer.committed(new, timeout=COMMITTED_TIMEOUT_SECONDS):
            if tp.error is None and tp.offset >= 0:
                self._next_offset[(tp.topic, tp.partition)] = tp.offset

    def _step(self, timeout: float) -> Outcome:
        if self._halted:
            self._poll_paused(timeout)
            return Outcome.PAUSED
        self._resume_waiting()
        if self._down:
            if not self._healthy_now():
                self._poll_paused(timeout)
                return Outcome.PAUSED
            skipped = self._held | self._waiting.keys()
            self._resume(
                [
                    tp
                    for tp in self._consumer.assignment()
                    if (tp.topic, tp.partition) not in skipped
                ]
            )
            self._down = False
            log.info("consumer %s resumed", self._spec.name)
        if self._held and self._healthy_now():
            self._resume([TopicPartition(t, p) for t, p in self._held])
            self._held.clear()
        if self._waiting:  # do not sleep past the moment a waiting partition is due
            timeout = min(timeout, max(0.0, min(self._waiting.values()) - time.time()))
        msg = self._consumer.poll(timeout)
        if msg is None:
            return Outcome.PAUSED if self._held or self._waiting else Outcome.IDLE
        error = msg.error()
        if error is not None:
            if error.code() == KafkaError._PARTITION_EOF:
                return Outcome.IDLE
            self._pause_all(f"Kafka consumer error: {error}")
            return Outcome.PAUSED
        try:
            return self._process(msg)
        except _DependencyDown as exc:
            self._pause_all(str(exc))
            self._seek(_position(msg))
            return Outcome.PAUSED

    def run(self, stop: threading.Event) -> None:
        """Call ``step`` until ``stop`` is set."""
        while not stop.is_set():
            try:
                self.step()
            except KafkaException as exc:
                log.warning("consumer %s: Kafka error in a step: %s", self._spec.name, exc)
                self._down = True
                self._last_check = time.monotonic()
                stop.wait(RECOVER_WAIT_SECONDS)

    def close(self) -> None:
        obs.unwatch_lag(self._lag)
        self._consumer.close()
        if self._producer is not None:
            self._producer.flush(self._settings.delivery_timeout_seconds)
            self._producer = None

    def _pause_all(self, reason: str) -> None:
        log.warning("consumer %s is paused: %s", self._spec.name, reason)
        self._down = True
        self._last_check = time.monotonic()
        self._pause(self._consumer.assignment())

    def _poll_paused(self, timeout: float) -> None:
        """Poll to keep the group membership. A message that still arrives is put back."""
        msg = self._consumer.poll(timeout)
        if msg is not None and msg.error() is None:
            tp = _position(msg)
            self._pause([tp])
            self._seek(tp)

    def _on_assign(self, consumer: Consumer, partitions: list[TopicPartition]) -> None:
        """After a rebalance the new partitions start unpaused: pause those that must stay so."""
        consumer.assign(partitions)
        if self._halted or self._down:
            self._pause(partitions)
        else:
            keep = self._held | self._waiting.keys()
            self._pause([tp for tp in partitions if (tp.topic, tp.partition) in keep])

    def _on_revoke(self, _consumer: Consumer, partitions: list[TopicPartition]) -> None:
        for tp in partitions:
            self._held.discard((tp.topic, tp.partition))
            self._waiting.pop((tp.topic, tp.partition), None)
            self._next_offset.pop((tp.topic, tp.partition), None)

    def _pause(self, partitions: list[TopicPartition]) -> None:
        self._for_each_assigned(self._consumer.pause, partitions)

    def _resume(self, partitions: list[TopicPartition]) -> None:
        self._for_each_assigned(self._consumer.resume, partitions)

    def _seek(self, tp: TopicPartition) -> None:
        try:
            self._consumer.seek(tp)
        except KafkaException as exc:  # no longer assigned: the next owner starts from the commit
            log.debug(
                "consumer %s: seek of %s[%s] skipped: %s",
                self._spec.name,
                tp.topic,
                tp.partition,
                exc,
            )

    def _for_each_assigned(
        self, action: Callable[[list[TopicPartition]], None], partitions: list[TopicPartition]
    ) -> None:
        """Apply pause or resume; partitions that are no longer assigned are skipped."""
        if not partitions:
            return
        try:
            action(partitions)
        except KafkaException:
            for tp in partitions:
                try:
                    action([tp])
                except KafkaException as exc:
                    log.debug(
                        "consumer %s: %s[%s] is no longer assigned: %s",
                        self._spec.name,
                        tp.topic,
                        tp.partition,
                        exc,
                    )

    def _healthy_now(self) -> bool:
        """Run the health check, but at most every ``health_check_seconds``."""
        now = time.monotonic()
        if now - self._last_check < self._settings.health_check_seconds:
            return False
        self._last_check = now
        return self._healthy()

    def _resume_waiting(self) -> None:
        """Resume the retry partitions whose wait is over."""
        if not self._waiting:
            return
        now = time.time()
        due = [tp for tp, at in self._waiting.items() if at <= now]
        if due:
            self._resume([TopicPartition(t, p) for t, p in due])
            for tp in due:
                del self._waiting[tp]

    def _healthy(self) -> bool:
        try:
            if self._health_check is not None:
                return self._health_check()
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            self._consumer.list_topics(timeout=HEALTH_TIMEOUT_SECONDS)
        except Exception:
            return False
        return True

    def _event(self, msg: Message) -> Event:
        raw_id = _header(msg, "event_id")
        if raw_id is None or not raw_id.isdigit():
            raise _Malformed("the event_id header is missing or not a number")
        try:
            payload = json.loads(msg.value() or b"")
        except ValueError:
            raise _Malformed("the value is not JSON") from None
        if not isinstance(payload, dict):
            raise _Malformed("the value is not a JSON object")
        key = msg.key()
        return Event(
            event_id=int(raw_id),
            topic=self._origins[msg.topic() or ""],
            key=key.decode("utf-8", "replace") if key else "",
            payload=payload,
            timestamp_ms=msg.timestamp()[1],
            replay=msg.timestamp()[1] < self._first_run_ms or payload.get("replay") is True,
            traceparent=_traceparent(msg),
        )

    def _process(self, msg: Message) -> Outcome:
        try:
            event = self._event(msg)
        except _Malformed as exc:
            origin = self._origins[msg.topic() or ""]
            self._dead_letter(msg, origin, f"malformed message: {exc}", "MalformedMessage", 0)
            self._commit(msg)
            return self._dead_lettered()
        with obs.span_from(
            event.traceparent,
            "consume",
            event_id=event.event_id,
            topic=event.topic.value,
            consumer=self._spec.name,
        ) as span:
            try:
                outcome = self._handle(msg, event)
            except Exception:
                span.set("outcome", "error")
                raise
            span.set("outcome", outcome.value)
        return outcome

    def _handle(self, msg: Message, event: Event) -> Outcome:
        if self._retry:
            not_before = _int_header(msg, "not_before_ms", 0)
            if not_before > _now_ms():
                self._wait(msg, not_before)
                return Outcome.PAUSED
        attempts = 0
        while True:
            attempts += 1
            try:
                handled = self._transaction(event)
            except TemporaryError as exc:
                return self._temporary(msg, event, exc)
            except Exception as exc:
                if self._is_outage(exc):
                    raise _DependencyDown(f"database error: {exc}") from exc
                log.warning(
                    "consumer %s failed on event %s (attempt %s of %s): %s",
                    self._spec.name,
                    event.event_id,
                    attempts,
                    self._settings.max_attempts,
                    exc,
                )
                if attempts < self._settings.max_attempts:
                    continue
                reason = f"{type(exc).__name__}: {exc}"
                self._dead_letter(msg, event.topic, reason, type(exc).__name__, attempts)
                self._commit(msg)
                return self._dead_lettered()
            break
        self._commit(msg)
        if not handled:
            return Outcome.DUPLICATE
        self._streak = 0
        return Outcome.PROCESSED

    def _is_outage(self, exc: Exception) -> bool:
        """Whether a handler error means the database is gone, not that the event is bad.

        An ``OperationalError`` also covers a bad query or a failed constraint, so it counts as
        an outage only if the connection was invalidated or the health check fails right now.
        """
        if isinstance(exc, InterfaceError):
            return True
        if isinstance(exc, OperationalError):
            return exc.connection_invalidated or not self._healthy()
        return False

    def _dead_lettered(self) -> Outcome:
        """Count a dead letter; after too many in a row, pause until the process restarts."""
        self._streak += 1
        if self._streak >= self._settings.dead_letter_streak_limit and not self._halted:
            self._halted = True
            self._pause(self._consumer.assignment())
            log.error(
                "ALERT consumer=%s paused after %s dead letters in a row",
                self._spec.name,
                self._streak,
            )
        return Outcome.DEAD_LETTERED

    def _wait(self, msg: Message, not_before_ms: int) -> None:
        """Leave a retry message that is not due yet: pause its partition until then."""
        tp = _position(msg)
        self._seek(tp)
        self._pause([tp])
        self._waiting[(tp.topic, tp.partition)] = not_before_ms / 1000

    def _hold(self, msg: Message, reason: str) -> None:
        """Pause only this message's partition until the health check passes."""
        log.warning("consumer %s holds partition of %s: %s", self._spec.name, msg.topic(), reason)
        tp = _position(msg)
        self._seek(tp)
        self._pause([tp])
        self._held.add((tp.topic, tp.partition))
        self._last_check = time.monotonic()

    def _temporary(self, msg: Message, event: Event, exc: TemporaryError) -> Outcome:
        settings = self._settings
        if not TOPIC_SPECS[event.topic].one_event_per_key:
            self._hold(msg, f"temporary error: {exc}")
            return Outcome.PAUSED
        now = _now_ms()
        parked_before = _int_header(msg, "retries", 0) if self._retry else 0
        first_failed = _int_header(msg, "first_failed_ms", now) if self._retry else now
        limit = (
            settings.retry_limit_quota_seconds
            if exc.kind is TemporaryKind.QUOTA
            else settings.retry_limit_other_seconds
        )
        if now - first_failed > limit * 1000:
            reason = f"retry limit of {limit:g} s for {exc.kind} errors passed: {exc}"
            self._dead_letter(msg, event.topic, reason, type(exc).__name__, parked_before + 1)
            self._commit(msg)
            return self._dead_lettered()
        retries = parked_before + 1
        delay = min(
            settings.retry_base_seconds * 2 ** min(retries - 1, 60), settings.retry_max_seconds
        )
        headers = [
            ("event_id", str(event.event_id).encode("ascii")),
            ("not_before_ms", str(now + int(delay * 1000)).encode("ascii")),
            ("retries", str(retries).encode("ascii")),
            ("first_failed_ms", str(first_failed).encode("ascii")),
        ]
        if event.traceparent is not None:
            headers.append(("traceparent", event.traceparent.encode("ascii", "replace")))
        failure = produce_confirmed(
            self._get_producer(),
            retry_topic(event.topic, settings),
            key=msg.key(),
            value=msg.value(),
            headers=headers,
            timestamp_ms=max(event.timestamp_ms, 0),
            timeout_seconds=settings.delivery_timeout_seconds,
        )
        if failure is not None:
            raise _DependencyDown(f"retry message was not delivered: {failure}")
        self._commit(msg)
        return Outcome.PARKED

    def _dead_letter(
        self, msg: Message, origin: Topic, error: str, error_type: str, attempts: int
    ) -> None:
        """Send the message to the dead-letter topic of ``origin`` and wait for the broker."""
        headers: list[tuple[str, bytes]] = []
        event_id = _header(msg, "event_id")
        if event_id is not None:
            headers.append(("event_id", event_id))
        trace_context = _header(msg, "traceparent")
        if trace_context is not None:
            headers.append(("traceparent", trace_context))
        headers += [
            ("error", error[:MAX_ERROR_LENGTH].encode("utf-8")),
            ("error_type", error_type.encode("utf-8")),
            ("consumer", self._spec.name.encode("utf-8")),
            ("attempts", str(attempts).encode("ascii")),
        ]
        failure = produce_confirmed(
            self._get_producer(),
            dlq_topic(origin, self._settings),
            key=msg.key(),
            value=msg.value(),
            headers=headers,
            timestamp_ms=max(msg.timestamp()[1], 0),
            timeout_seconds=self._settings.delivery_timeout_seconds,
        )
        if failure is not None:
            raise _DependencyDown(f"dead letter was not delivered: {failure}")

    def _get_producer(self) -> Producer:
        if self._producer is None:
            self._producer = make_producer(self._settings)
        return self._producer

    def _commit(self, msg: Message) -> None:
        """Commit the offset (after the database commit)."""
        try:
            self._consumer.commit(message=msg, asynchronous=False)
        except KafkaException as exc:
            raise _DependencyDown(f"offset commit failed: {exc}") from exc
        self._next_offset[(msg.topic() or "", msg.partition() or 0)] = (msg.offset() or 0) + 1

    def _transaction(self, event: Event) -> bool:
        """Claim the event and run the handler in one transaction. False for a duplicate."""
        with Session(self._engine) as session, session.begin():
            claimed = session.execute(
                _CLAIM, {"consumer": self._spec.name, "event_id": event.event_id}
            ).first()
            if claimed is None:
                return False
            self._spec.handler(session, event)
        return True
