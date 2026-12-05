"""Idempotent consumer + retry/DLQ. [Seaglass]

``handle_event``: effectively-once in one transaction; ``work``: up to N
attempts with a savepoint per attempt, then ``<topic>.dlq`` + retire.

* ``handle_event(session, consumer, event_id, *, own_write=None, handler=None,
  apply=None, bypass_idempotency=False) -> None`` — callback = ``own_write or
  handler or apply``; SAME transaction; if not ``bypass_idempotency`` and
  ``(consumer, event_id)`` already in ``ops.processed_event`` no-op; else run
  callback then ``INSERT ... ON CONFLICT DO NOTHING``; rollback rolls back
  insert + callback; ``at`` default now(); ``event_id`` = ``ops.outbox.id``;
  ``bypass_idempotency=True`` reprocess + re-apply even if already processed
  (still ``ON CONFLICT DO NOTHING``); does NOT commit.
* ``work(...)`` — attempts up to ``max_attempts`` (3); savepoint per attempt;
  on final failure rollback own write, produce ``<topic>.dlq`` (original
  payload + error/attempt info; no PII; key preserved; NOT inside rolled-back
  DB txn), ``INSERT ... ON CONFLICT DO NOTHING`` retire, commit; no auto-retry
  after DLQ; already processed/retired -> skip; consumer continues; no infinite
  loop; ``KafkaException``. Kafka + Postgres cannot be atomic; NOT
  exactly-once; at-least-once + idempotent. Robust order: rollback own write
  -> produce DLQ (must actually deliver; ``KafkaException`` propagates;
  nothing retired/committed on DLQ failure; nothing dropped) -> retire +
  commit. If commit fails AFTER DLQ delivery, the event may not be retired
  (redelivery + duplicate DLQ possible; at-least-once; consumers dedup); the
  remaining duplicate-DLQ/redelivery window cannot be eliminated.
* ``bypass_idempotency`` spec-pinned name + keyword; default ``False``; ``consumers`` registry.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from confluent_kafka import KafkaException, Producer
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.topics import Consumer, Topic, consumers, dlq_topic
from job_radar.settings import Settings

# Callback type: consumer's own write; result ignored. Resolved own_write or handler or apply.
Callback = Callable[[], object]

# Spec-pinned name AND keyword ``bypass_idempotency=`` on ``handle_event``.
# Module value is the safe default ``False``; callers opt IN with keyword
# ``bypass_idempotency=True``. Never ``True`` by default (no silent reprocess).
bypass_idempotency = False

DEFAULT_MAX_ATTEMPTS = 3

# produce + flush(timeout=...); check undelivered == 0; broker-down must not block forever.
FLUSH_TIMEOUT_SECONDS = 5.0

_IS_PROCESSED = text(
    "SELECT 1 FROM ops.processed_event WHERE consumer = :consumer AND event_id = :event_id"
)
_INSERT_PROCESSED = text(
    "INSERT INTO ops.processed_event (consumer, event_id) "
    "VALUES (:consumer, :event_id) ON CONFLICT DO NOTHING"
)

# ``consumer`` group names; re-exported.
__all__ = ["Callback", "Consumer", "bypass_idempotency", "consumers", "handle_event", "work"]


def _consumer_name(consumer: str | Consumer) -> str:
    """Consumer group name as plain text."""
    return consumer.value if isinstance(consumer, Consumer) else str(consumer)


def _resolve_callback(
    own_write: Callback | None, handler: Callback | None, apply: Callback | None
) -> Callback | None:
    """callback = own_write or handler or apply."""
    return own_write or handler or apply


def _is_processed(session: Session, consumer: str, event_id: int) -> bool:
    row = session.execute(_IS_PROCESSED, {"consumer": consumer, "event_id": event_id}).scalar()
    return row is not None


def handle_event(
    session: Session,
    consumer: str,
    event_id: int,
    *,
    own_write: Callback | None = None,
    handler: Callback | None = None,
    apply: Callback | None = None,
    bypass_idempotency: bool = False,
) -> None:
    """Idempotently apply an event in the caller's transaction; does NOT commit.

    callback = ``own_write or handler or apply``. If not ``bypass_idempotency``
    and ``(consumer, event_id)`` already in ``ops.processed_event``: no-op
    (callback not run, nothing inserted). Else run callback, then insert
    ``ON CONFLICT DO NOTHING``. With ``bypass_idempotency=True`` reprocess +
    re-apply even if already processed (still ``ON CONFLICT DO NOTHING``).
    Rollback rolls back insert + callback. Same transaction as own write.
    """
    consumer_name = _consumer_name(consumer)
    callback = _resolve_callback(own_write, handler, apply)

    if not bypass_idempotency and _is_processed(session, consumer_name, event_id):
        return  # already processed -> no-op

    if callback is not None:
        callback()

    session.execute(_INSERT_PROCESSED, {"consumer": consumer_name, "event_id": event_id})


def _key_bytes(key: str | bytes) -> bytes:
    return key if isinstance(key, bytes) else str(key).encode("utf-8")


def _jsonable(value: Any) -> Any:
    """Best-effort JSON-able copy of original payload (no PII added)."""
    try:
        return json.loads(json.dumps(value))
    except (TypeError, ValueError):
        return json.loads(json.dumps(str(value)))


def _dlq_message(
    *,
    payload: Any,
    error: BaseException,
    attempts: int,
    max_attempts: int,
    topic: str,
    consumer: str,
    event_id: int,
    key: bytes,
) -> dict[str, Any]:
    """Original payload + error/attempt info; no PII added; key preserved."""
    return {
        "payload": _jsonable(payload),
        "error": f"{type(error).__name__}: {error}",
        "error_type": type(error).__name__,
        "attempts": attempts,
        "max_attempts": max_attempts,
        "attempt": attempts,
        "topic": topic,
        "consumer": consumer,
        "event_id": event_id,
        "key": key.decode("utf-8", "replace"),
    }


def _produce_dlq(producer: Producer, topic: str, key: bytes, value: bytes) -> None:
    """Produce to ``<topic>.dlq``; flush; check undelivered; KafkaException handled.

    Called NOT inside the DB transaction that gets rolled back.
    """
    try:
        producer.produce(topic, key=key, value=value)
    except (KafkaException, BufferError) as exc:
        raise KafkaException(f"failed to produce DLQ message to {topic}: {exc}") from exc
    try:
        undelivered = producer.flush(timeout=FLUSH_TIMEOUT_SECONDS)
    except KafkaException as exc:
        raise KafkaException(f"failed to flush DLQ message to {topic}: {exc}") from exc
    if undelivered != 0:
        raise KafkaException(f"{undelivered} DLQ message(s) not delivered to {topic}")


def _shared_producer(
    producer: Producer | None,
    bootstrap_servers: str | None = None,
    settings: Settings | None = None,
) -> Producer:
    """Passed producer, else relay's shared producer from Settings/bootstrap."""
    if producer is not None:
        return producer
    from job_radar.events.relay import shared_producer

    servers = (
        bootstrap_servers
        or (settings.kafka_bootstrap_servers if settings is not None else None)
        or Settings.from_env().kafka_bootstrap_servers
    )
    return shared_producer(servers)


def work(
    session: Session,
    consumer: str,
    event_id: int,
    topic: Topic | str,
    key: str | bytes,
    payload: Any,
    handler: Callback | None = None,
    apply: Callback | None = None,
    own_write: Callback | None = None,
    producer: Producer | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    bootstrap_servers: str | None = None,
    settings: Settings | None = None,
) -> None:
    """Attempt up to ``max_attempts``; savepoint per attempt; DLQ + retire on final failure.

    callback = ``own_write or handler or apply``. If already
    ``(consumer, event_id)`` processed/retired -> skip (no auto-retry).
    ``bypass_idempotency`` is honored by ``handle_event``; ``work`` retires
    via ``ops.processed_event`` (``ON CONFLICT DO NOTHING``).

    On final handler failure (after ``max_attempts`` attempts / savepoints):
    rollback own write + clear txn; produce ``<topic>.dlq`` NOT inside any
    rolled-back DB transaction (original payload + error/attempt info; no PII;
    key preserved); retire ``processed_event``; commit; consumer continues;
    no auto-retry after DLQ; no infinite loop. Ordering (robust; Kafka +
    Postgres cannot be atomic; NOT exactly-once; at-least-once + idempotent):

    1. rollback own write (own write never persisted);
    2. produce DLQ and verify delivery (``produce`` + ``flush(timeout=...)`` +
       undelivered == 0); if ``_produce_dlq`` raises ``KafkaException`` the DLQ
       was NOT actually delivered -> do NOT silently mark processed, do NOT
       commit retire, leave DB clean, re-raise ``KafkaException`` (event not
       dropped; appropriate continuation is caller's; nothing retired);
    3. only after DLQ delivered: ``INSERT ... ON CONFLICT DO NOTHING`` retire
       + commit.

    If commit (step 3) fails after DLQ delivery, the event may remain
    unretired (redelivery); the DLQ message was already emitted, so a retry
    can produce a duplicate DLQ; consumers dedup; this remaining
    duplicate-DLQ / redelivery possibility cannot be eliminated because
    Kafka and Postgres are not one transaction. ``KafkaException`` requirement
    preserved (propagated; not converted to success).
    """
    consumer_name = _consumer_name(consumer)
    callback = _resolve_callback(own_write, handler, apply)
    topic_str = topic.value if isinstance(topic, Topic) else str(topic)
    key_bytes = _key_bytes(key)
    attempts_allowed = max(1, int(max_attempts))

    if _is_processed(session, consumer_name, event_id):
        return  # already processed/retired -> skip; no auto-retry

    last_error: BaseException | None = None
    for _ in range(1, attempts_allowed + 1):
        try:
            # Savepoint per attempt; rollback own-write to savepoint on failure.
            with session.begin_nested():
                if callback is not None:
                    callback()
                session.execute(
                    _INSERT_PROCESSED, {"consumer": consumer_name, "event_id": event_id}
                )
        except Exception as exc:  # retry any handler failure
            last_error = exc
            continue
        # Success: release savepoint; commit own write + processed_event.
        session.commit()
        return

    # Final failure: rollback own write (and clear txn); nothing of own write persisted.
    session.rollback()
    error = last_error if last_error is not None else RuntimeError("handler failed")

    dlq_value = json.dumps(
        _dlq_message(
            payload=payload,
            error=error,
            attempts=attempts_allowed,
            max_attempts=attempts_allowed,
            topic=topic_str,
            consumer=consumer_name,
            event_id=event_id,
            key=key_bytes,
        ),
        default=str,
    ).encode("utf-8")

    # Produce DLQ NOT inside the DB transaction that gets rolled back; must
    # actually deliver BEFORE retiring. KafkaException propagates; nothing
    # retired/committed; event not dropped; DB left clean.
    try:
        _produce_dlq(
            _shared_producer(producer, bootstrap_servers, settings),
            dlq_topic(topic_str),
            key_bytes,
            dlq_value,
        )
    except KafkaException:
        session.rollback()  # leave DB clean; NOT marked processed; not retired
        raise

    # Only after DLQ delivered: mark retired so it is not reprocessed; commit.
    # If commit fails after DLQ, event may remain unretired; duplicate DLQ on
    # retry possible; cannot eliminate cross-system atomicity.
    session.execute(_INSERT_PROCESSED, {"consumer": consumer_name, "event_id": event_id})
    session.commit()
