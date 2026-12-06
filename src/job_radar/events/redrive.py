"""Redrive: send dead-lettered events back to their topic."""

from __future__ import annotations

import argparse
import logging
import sys
import time

from confluent_kafka import Consumer, KafkaError, KafkaException, Producer, TopicPartition

from job_radar.events.delivery import produce_confirmed
from job_radar.events.relay import make_producer
from job_radar.events.topics import Topic, dlq_topic, kafka_topic
from job_radar.settings import EventSettings

__all__ = ["redrive"]

log = logging.getLogger("job_radar.events")

METADATA_TIMEOUT_SECONDS = 10.0
POLL_SECONDS = 1.0
MAX_IDLE_POLLS = 30
RETRY_SECONDS = 0.2
# A topic that was just created can answer with these until its leader is in place.
LEADER_PENDING = frozenset({KafkaError.NOT_LEADER_FOR_PARTITION, KafkaError.LEADER_NOT_AVAILABLE})


def redrive(settings: EventSettings, topic: Topic, *, all_messages: bool = False) -> int:
    """Republish the dead letters of ``topic`` to ``topic`` and return how many were sent.

    Reads ``<topic>.dlq`` up to the end offsets it has when the call starts. Each message
    keeps its key, value and ``event_id``; the error headers are dropped. The position is kept
    in the consumer group ``redrive.<topic>``, so a second call only sends newer dead letters.
    With ``all_messages`` it starts from the beginning instead.
    """
    source = dlq_topic(topic, settings)
    target = kafka_topic(topic, settings)
    consumer = Consumer(
        {
            "bootstrap.servers": settings.kafka_bootstrap_servers,
            "group.id": f"redrive.{target}",
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
        }
    )
    producer = make_producer(settings)
    try:
        info = consumer.list_topics(source, timeout=METADATA_TIMEOUT_SECONDS).topics[source]
        if info.error is not None:
            raise KafkaException(info.error)
        partitions = [TopicPartition(source, p) for p in sorted(info.partitions)]
        committed = {tp.partition: tp.offset for tp in consumer.committed(partitions, timeout=10)}
        ends: dict[int, int] = {}
        starts: list[TopicPartition] = []
        for tp in partitions:
            low, high = _watermarks(consumer, tp)
            start = low if all_messages or committed[tp.partition] < 0 else committed[tp.partition]
            start = max(start, low)
            if start < high:
                ends[tp.partition] = high
                starts.append(TopicPartition(source, tp.partition, start))
        if not starts:
            return 0
        consumer.assign(starts)
        sent = _republish(consumer, producer, settings, target, ends)
        consumer.commit(
            offsets=[TopicPartition(source, p, end) for p, end in ends.items()], asynchronous=False
        )
        return sent
    finally:
        consumer.close()


def _watermarks(consumer: Consumer, tp: TopicPartition) -> tuple[int, int]:
    """Low and high offsets of a partition; retries while the broker is still electing a leader."""
    deadline = time.monotonic() + METADATA_TIMEOUT_SECONDS
    while True:
        try:
            return consumer.get_watermark_offsets(tp, timeout=METADATA_TIMEOUT_SECONDS)
        except KafkaException as exc:
            error: KafkaError = exc.args[0]
            if error.code() not in LEADER_PENDING or time.monotonic() > deadline:
                raise
            time.sleep(RETRY_SECONDS)


def _republish(
    consumer: Consumer,
    producer: Producer,
    settings: EventSettings,
    target: str,
    ends: dict[int, int],
) -> int:
    pending = set(ends)
    sent = 0
    idle = 0
    while pending:
        msg = consumer.poll(POLL_SECONDS)
        if msg is None or msg.error() is not None:
            idle += 1
            if idle > MAX_IDLE_POLLS:
                raise KafkaException("redrive stopped: the dead-letter topic stopped answering")
            continue
        idle = 0
        partition, offset = msg.partition(), msg.offset()
        if partition is None or offset is None or partition not in ends:
            continue
        if offset >= ends[partition]:
            pending.discard(partition)
            continue
        raw = msg.headers() or []
        items = raw.items() if isinstance(raw, dict) else raw
        event_id = [
            (k, v.encode() if isinstance(v, str) else v) for k, v in items if k == "event_id"
        ]
        failure = produce_confirmed(
            producer,
            target,
            key=msg.key(),
            value=msg.value() or b"",
            headers=[(k, v) for k, v in event_id if v is not None],
            timestamp_ms=max(msg.timestamp()[1], 0),
            timeout_seconds=settings.delivery_timeout_seconds,
        )
        if failure is not None:
            raise KafkaException(f"redrive stopped, message was not delivered: {failure}")
        sent += 1
        if offset + 1 >= ends[partition]:
            pending.discard(partition)
    return sent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m job_radar.events.redrive")
    parser.add_argument("topic", help="the topic whose dead letters are redriven")
    parser.add_argument("--all", action="store_true", help="redrive every dead letter again")
    args = parser.parse_args(argv)
    try:
        topic = Topic(args.topic)
    except ValueError:
        print(f"unknown topic {args.topic!r}; use one of: {', '.join(Topic)}", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO)
    print(redrive(EventSettings.from_env(), topic, all_messages=args.all))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
