"""Relay: publishes unsent ``ops.outbox`` rows to Kafka in id order."""

from __future__ import annotations

import argparse
import json
import logging
import signal
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from confluent_kafka import Producer
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from job_radar.db.api import SchemaMismatch, make_engine, require_current_schema
from job_radar.events.delivery import DeliveryFailure, epoch_ms, make_producer, produce_confirmed
from job_radar.events.topics import Topic, kafka_topic
from job_radar.obs import api as obs
from job_radar.settings import EventSettings, core_url_from_env

__all__ = ["RELAY_LOCK_ID", "RelayResult", "relay_once", "run_relay"]

log = logging.getLogger("job_radar.events")

# Postgres advisory lock key: only the relay that holds it may publish ("jr_relay").
RELAY_LOCK_ID: Final = 0x6A725F72656C6179

_TRY_LOCK = text("SELECT pg_try_advisory_xact_lock(:id)")
_SELECT_UNSENT = text(
    "SELECT id, topic, key, payload, created_at, trace_context FROM ops.outbox "
    "WHERE published_at IS NULL ORDER BY id LIMIT :limit"
)
_MARK_SENT = text(
    "UPDATE ops.outbox SET published_at = now() WHERE id = ANY(CAST(:ids AS bigint[]))"
)


@dataclass(slots=True, frozen=True)
class RelayResult:
    """What one pass did."""

    published: int
    locked_out: bool
    failed_id: int | None
    producer_fatal: bool = False


def _send(
    producer: Producer,
    settings: EventSettings,
    topic: str,
    key: str,
    payload: dict[str, Any],
    created_at: datetime,
    event_id: int,
    trace_context: str | None = None,
) -> DeliveryFailure | None:
    """Produce one row's message and wait for its delivery report. None only if delivered."""
    headers = [("event_id", str(event_id).encode("ascii"))]
    if trace_context:
        headers.append(("traceparent", trace_context.encode("ascii", "replace")))
    with obs.span_from(trace_context, "publish", event_id=event_id, topic=topic) as span:
        failure = produce_confirmed(
            producer,
            topic,
            key=key.encode("utf-8"),
            value=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            headers=headers,
            timestamp_ms=epoch_ms(created_at),
            timeout_seconds=settings.delivery_timeout_seconds,
        )
        span.set("outcome", "delivered" if failure is None else "failed")
    if failure is not None:
        log.warning("event %s was not delivered: %s", event_id, failure)
    return failure


def relay_once(engine: Engine, producer: Producer, settings: EventSettings) -> RelayResult:
    """Publish up to ``relay_batch_size`` unsent rows in id order.

    The pass is one transaction that holds an advisory lock, so only one relay publishes at a
    time. If another relay holds the lock, nothing is read and ``locked_out`` is set.
    The pass stops at the first row that is not confirmed. Confirmed rows are marked in one
    update; the failed row and everything after it stay unsent for the next pass.
    """
    published: list[int] = []
    per_topic: dict[str, int] = {}
    failed_id: int | None = None
    fatal = False
    with engine.begin() as conn:
        if not conn.execute(_TRY_LOCK, {"id": RELAY_LOCK_ID}).scalar_one():
            return RelayResult(published=0, locked_out=True, failed_id=None)
        rows = conn.execute(_SELECT_UNSENT, {"limit": settings.relay_batch_size}).all()
        for row in rows:
            try:
                name = kafka_topic(Topic(row.topic), settings)
            except ValueError:
                log.error("outbox row %s has an unknown topic %r", row.id, row.topic)
                failed_id = row.id
                break
            failure = _send(
                producer,
                settings,
                name,
                row.key,
                row.payload,
                row.created_at,
                row.id,
                row.trace_context,
            )
            if failure is not None:
                failed_id = row.id
                fatal = failure.fatal
                break
            published.append(row.id)
            per_topic[row.topic] = per_topic.get(row.topic, 0) + 1
        if published:
            conn.execute(_MARK_SENT, {"ids": published})
    for topic_value, count in per_topic.items():
        obs.events_published(topic_value, count)
    return RelayResult(
        published=len(published), locked_out=False, failed_id=failed_id, producer_fatal=fatal
    )


def run_relay(
    engine: Engine, producer: Producer, settings: EventSettings, stop: threading.Event
) -> None:
    """Repeat ``relay_once`` until ``stop`` is set.

    After a pass that published nothing (empty, locked out or failed) it waits
    ``relay_poll_seconds``. A database error is logged and the loop goes on. After a fatal
    producer error the producer is replaced, so that later passes can succeed.
    """
    while not stop.is_set():
        published = 0
        try:
            result = relay_once(engine, producer, settings)
            published = result.published
            if result.producer_fatal:
                log.error("the producer failed for good; creating a new one")
                producer = make_producer(settings)
        except SQLAlchemyError:
            log.exception("relay pass failed")
        if published == 0:
            stop.wait(settings.relay_poll_seconds)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m job_radar.events.relay")
    parser.add_argument("--once", action="store_true", help="run one pass and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = EventSettings.from_env()
    engine = make_engine(core_url_from_env())
    try:
        require_current_schema(engine)
    except (SchemaMismatch, OperationalError) as exc:
        log.error(
            "%s",
            exc if isinstance(exc, SchemaMismatch) else f"cannot reach the database: {exc.orig}",
        )
        engine.dispose()
        return 1
    producer = make_producer(settings)
    stop = threading.Event()
    obs.setup("relay")
    obs.watch_database(engine)
    try:
        if args.once:
            result = relay_once(engine, producer, settings)
            log.info(
                "published=%s locked_out=%s failed_id=%s",
                result.published,
                result.locked_out,
                result.failed_id,
            )
        else:
            for signum in (signal.SIGINT, signal.SIGTERM):
                signal.signal(signum, lambda *_: stop.set())
            run_relay(engine, producer, settings, stop)
    finally:
        producer.flush(settings.delivery_timeout_seconds)
        obs.shutdown()
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
