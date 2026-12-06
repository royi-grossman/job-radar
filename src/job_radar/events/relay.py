"""Relay: publishes unsent ``ops.outbox`` rows to Kafka in id order."""

from __future__ import annotations

import argparse
import json
import logging
import signal
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from confluent_kafka import KafkaError, KafkaException, Producer
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from job_radar.db.api import make_engine
from job_radar.events.topics import Topic, kafka_topic
from job_radar.settings import EventSettings, core_url_from_env

__all__ = ["RELAY_LOCK_ID", "RelayResult", "make_producer", "relay_once", "run_relay"]

log = logging.getLogger("job_radar.events")

EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
ONE_MS: Final = timedelta(milliseconds=1)
# librdkafka reports every message within message.timeout.ms; this is only a safety margin.
REPORT_GRACE_SECONDS: Final = 5.0
POLL_SECONDS: Final = 0.05
# Postgres advisory lock key: only the relay that holds it may publish ("jr_relay").
RELAY_LOCK_ID: Final = 0x6A725F72656C6179

_TRY_LOCK = text("SELECT pg_try_advisory_xact_lock(:id)")
_SELECT_UNSENT = text(
    "SELECT id, topic, key, payload, created_at FROM ops.outbox "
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


class _Delivery:
    """The delivery report of one message."""

    __slots__ = ("done", "error")

    def __init__(self) -> None:
        self.done = False
        self.error: KafkaError | None = None

    def __call__(self, err: KafkaError | None, _msg: object) -> None:
        self.done = True
        self.error = err


def make_producer(settings: EventSettings) -> Producer:
    """An idempotent producer; every message gets a delivery report within the timeout."""
    return Producer(
        {
            "bootstrap.servers": settings.kafka_bootstrap_servers,
            "enable.idempotence": True,
            "acks": "all",
            "message.timeout.ms": int(settings.delivery_timeout_seconds * 1000),
        }
    )


def _send(
    producer: Producer,
    settings: EventSettings,
    topic: str,
    key: str,
    payload: dict[str, Any],
    created_at: datetime,
    event_id: int,
) -> bool:
    """Produce one message and wait for its delivery report. True only if it was delivered."""
    delivery = _Delivery()
    try:
        producer.produce(
            topic,
            key=key.encode("utf-8"),
            value=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            headers=[("event_id", str(event_id).encode("ascii"))],
            timestamp=(created_at - EPOCH) // ONE_MS,
            on_delivery=delivery,
        )
    except (KafkaException, BufferError) as exc:
        log.warning("event %s could not be queued: %s", event_id, exc)
        return False
    deadline = time.monotonic() + settings.delivery_timeout_seconds + REPORT_GRACE_SECONDS
    while not delivery.done and time.monotonic() < deadline:
        producer.poll(POLL_SECONDS)
    if not delivery.done or delivery.error is not None:
        log.warning("event %s was not delivered: %s", event_id, delivery.error or "no report")
        return False
    return True


def relay_once(engine: Engine, producer: Producer, settings: EventSettings) -> RelayResult:
    """Publish up to ``relay_batch_size`` unsent rows in id order.

    The pass is one transaction that holds an advisory lock, so only one relay publishes at a
    time. If another relay holds the lock, nothing is read and ``locked_out`` is set.
    The pass stops at the first row that is not confirmed. Confirmed rows are marked in one
    update; the failed row and everything after it stay unsent for the next pass.
    """
    published: list[int] = []
    failed_id: int | None = None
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
            if not _send(producer, settings, name, row.key, row.payload, row.created_at, row.id):
                failed_id = row.id
                break
            published.append(row.id)
        if published:
            conn.execute(_MARK_SENT, {"ids": published})
    return RelayResult(published=len(published), locked_out=False, failed_id=failed_id)


def run_relay(
    engine: Engine, producer: Producer, settings: EventSettings, stop: threading.Event
) -> None:
    """Repeat ``relay_once`` until ``stop`` is set.

    After a pass that published nothing (empty, locked out or failed) it waits
    ``relay_poll_seconds``. A database error is logged and the loop goes on.
    """
    while not stop.is_set():
        published = 0
        try:
            published = relay_once(engine, producer, settings).published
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
    producer = make_producer(settings)
    stop = threading.Event()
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
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
