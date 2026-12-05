"""Shared fixtures for events acceptance tests.

Kafka
-----
A real, single-node **Apache Kafka in KRaft mode** (official ``apache/kafka``
image; **no ZooKeeper**) is started with testcontainers. One partition is used
where partitioning is irrelevant.

There is **no skip gating**: if Docker or Kafka is unavailable the test FAILS
(it is never skipped). ``RADAR_REQUIRE_DOCKER=1`` (set in CI) is respected —
Docker is always required and nothing is silently passed. We override the
repository ``docker_ready`` fixture for tests under ``tests/events`` so a
missing Docker daemon can never become a skip here.

Container environment for ``apache/kafka`` KRaft uses ``KAFKA_*`` (NOT the
Redpanda ``KAFKA_CFG_*`` convention):

* ``KAFKA_NODE_ID``
* ``KAFKA_PROCESS_ROLES=broker,controller``
* ``KAFKA_CONTROLLER_QUORUM_VOTERS``
* ``KAFKA_LISTENERS``
* ``KAFKA_ADVERTISED_LISTENERS`` — ``127.0.0.1`` + the bound host port,
  NOT ``0.0.0.0`` and NOT ``kafka:9092`` (must be reachable from the test
  process); container ``9092`` is bound to a host port.
* ``KAFKA_LISTENER_SECURITY_PROTOCOL_MAP``
* ``KAFKA_INTER_BROKER_LISTENER_NAME``
* ``KAFKA_CONTROLLER_LISTENER_NAMES``
* ``KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR=1``
* ``KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR=1``
* ``KAFKA_TRANSACTION_STATE_LOG_MIN_ISR=1``
* ``KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS=0``
* ``KAFKA_HEAP_OPTS`` small (Kafka is a Java process; heap must be capped)
* ``KAFKA_NUM_PARTITIONS=1``
* ``CLUSTER_ID``

Readiness: ``AdminClient`` metadata with timeout AND a topic roundtrip
(produce + ``flush`` + consume), NOT a fixed sleep.

Postgres
--------
Schema comes from repository Alembic migrations (task 04 ``0001`` + events
migration ``0002_events_outbox``); tests never create tables. We reuse the
repository ``migrated_db`` fixture; our no-skip ``docker_ready`` override
applies to it for tests under ``tests/events``.
"""

from __future__ import annotations

import socket
import time
import uuid
from collections.abc import Iterator

import pytest
from confluent_kafka import Consumer, KafkaException, Producer
from confluent_kafka.admin import AdminClient
from testcontainers.core.container import DockerContainer

# Official Apache Kafka image, KRaft mode (no ZooKeeper; Kafka 4+).
KAFKA_IMAGE = "apache/kafka:4.0.0"
KAFKA_BROKER_PORT = 9092
KAFKA_CONTROLLER_PORT = 9093
# Valid Kafka KRaft cluster id (22-char base64url form).
KAFKA_CLUSTER_ID = "MkU3OEVBNTcwNTJENDM2Qk"
# Kafka is a Java process; cap the heap.
KAFKA_HEAP_OPTS = "-Xmx512M -Xms256M"

CONSUMER_GROUP_CLASSIFIER = "classifier"
CONSUMER_GROUP_EMBEDDER = "embedder"
CONSUMER_GROUP_SCORER = "scorer"


@pytest.fixture(scope="session")
def docker_ready() -> None:
    """Never skip for events tests; Docker unavailable must FAIL, not skip.

    ``RADAR_REQUIRE_DOCKER=1`` is respected: Docker is always required here.
    A missing/unreachable daemon surfaces as a testcontainers error (failure).
    """
    return None


def _free_host_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="function")
def kafka_bootstrap_servers() -> Iterator[str]:
    """Bootstrap servers (``127.0.0.1:<hostport>``) of a real KRaft Kafka."""
    host_port = _free_host_port()
    bootstrap_servers = f"127.0.0.1:{host_port}"
    container = DockerContainer(KAFKA_IMAGE)
    # Bind container 9092 -> host port; advertise the reachable host address.
    container.with_bind_ports(KAFKA_BROKER_PORT, host_port)
    container.with_env("KAFKA_NODE_ID", "1")
    container.with_env("KAFKA_PROCESS_ROLES", "broker,controller")
    container.with_env(
        "KAFKA_LISTENERS",
        f"PLAINTEXT://0.0.0.0:{KAFKA_BROKER_PORT},CONTROLLER://0.0.0.0:{KAFKA_CONTROLLER_PORT}",
    )
    # Reachable from the test process: 127.0.0.1 + bound host port. Not 0.0.0.0, not kafka:9092.
    container.with_env("KAFKA_ADVERTISED_LISTENERS", f"PLAINTEXT://127.0.0.1:{host_port}")
    container.with_env(
        "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP", "CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT"
    )
    container.with_env("KAFKA_INTER_BROKER_LISTENER_NAME", "PLAINTEXT")
    container.with_env("KAFKA_CONTROLLER_LISTENER_NAMES", "CONTROLLER")
    container.with_env("KAFKA_CONTROLLER_QUORUM_VOTERS", f"1@localhost:{KAFKA_CONTROLLER_PORT}")
    container.with_env("KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR", "1")
    container.with_env("KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR", "1")
    container.with_env("KAFKA_TRANSACTION_STATE_LOG_MIN_ISR", "1")
    container.with_env("KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS", "0")
    container.with_env("KAFKA_NUM_PARTITIONS", "1")
    container.with_env("KAFKA_HEAP_OPTS", KAFKA_HEAP_OPTS)
    container.with_env("CLUSTER_ID", KAFKA_CLUSTER_ID)
    # No skipping: if Docker/Kafka is unavailable this raises and the test FAILS.
    container.start()
    try:
        _wait_for_kafka_ready(bootstrap_servers, timeout_s=120.0)
        yield bootstrap_servers
    finally:
        container.stop()


def _wait_for_kafka_ready(bootstrap_servers: str, timeout_s: float) -> None:
    """Readiness = AdminClient metadata (timeout) + a real topic roundtrip, not a fixed sleep."""
    admin = AdminClient({"bootstrap.servers": bootstrap_servers})
    probe_topic = f"_readiness_probe_{uuid.uuid4().hex}"
    deadline = time.monotonic() + timeout_s
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            admin.list_topics(timeout=5.0)  # cluster metadata with timeout
            _kafka_roundtrip(bootstrap_servers, probe_topic, timeout_s=10.0)
            return
        except Exception as exc:  # retry until ready; never skip
            last_error = exc
            time.sleep(1.0)
    raise RuntimeError(f"Kafka not ready at {bootstrap_servers}: {last_error!r}")


def _kafka_roundtrip(bootstrap_servers: str, topic: str, timeout_s: float) -> None:
    """Produce one message, flush, consume it back (a real topic roundtrip)."""
    key = b"readiness-probe"
    value = b"readiness-probe"
    producer = Producer({"bootstrap.servers": bootstrap_servers})
    producer.produce(topic, key=key, value=value)
    undelivered = producer.flush(timeout_s)
    if undelivered != 0:
        raise KafkaException(f"{undelivered} message(s) not delivered to {topic}")
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap_servers,
            "group.id": f"readiness-{uuid.uuid4().hex}",
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        }
    )
    try:
        consumer.subscribe([topic])
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            message = consumer.poll(1.0)
            if message is None:
                continue
            error = message.error()
            if error is not None:
                raise KafkaException(error)
            if message.value() == value:
                return
        raise RuntimeError(f"roundtrip message not received on {topic}")
    finally:
        consumer.close()


def make_producer(bootstrap_servers: str) -> Producer:
    """A confluent-kafka producer for tests (one shared producer per process)."""
    return Producer({"bootstrap.servers": bootstrap_servers})


def make_consumer(
    bootstrap_servers: str, group_id: str, *, auto_offset_reset: str = "earliest"
) -> Consumer:
    """A confluent-kafka consumer in ``group_id``; manual offset commit."""
    return Consumer(
        {
            "bootstrap.servers": bootstrap_servers,
            "group.id": group_id,
            "auto.offset.reset": auto_offset_reset,
            "enable.auto.commit": False,
            "enable.partition.eof": False,
        }
    )
