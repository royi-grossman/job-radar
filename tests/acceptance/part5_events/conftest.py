"""Docker/Kafka fixtures for part 5 acceptance tests.

Mirrors the style of tests/conftest.py: testcontainers + Docker, skipped when
Docker is unavailable unless RADAR_REQUIRE_DOCKER=1.

Broker: Apache Kafka in KRaft mode (docs/adr/0003-kafka-outbox.md, §3.11).
Python client: confluent-kafka (§3.11: "The client code is identical either
way (confluent-kafka in Python)").

The broker advertises itself on localhost so producers and consumers running
outside the container can reach it through Docker Desktop port forwarding.
"""

from __future__ import annotations

import socket
import time
import uuid
from collections.abc import Iterator, Mapping
from typing import Any

import pytest

try:
    from confluent_kafka import AdminClient, Consumer, NewTopic, Producer, TopicPartition
except ImportError:  # confluent-kafka not installed
    AdminClient = None
    Consumer = None
    NewTopic = None
    Producer = None
    TopicPartition = None

try:
    from testcontainers.core.container import DockerContainer
except ImportError:  # testcontainers not installed
    DockerContainer = None

KAFKA_IMAGE = "apache/kafka:4.0.0"
KAFKA_PORT = 9092
CONTROLLER_PORT = 9093

_KAFKA_ENV: Mapping[str, str] = {
    "KAFKA_CFG_NODE_ID": "1",
    "KAFKA_CFG_PROCESS_ROLES": "controller,broker",
    "KAFKA_CFG_CONTROLLER_QUORUM_VOTERS": "1@localhost:9093",
    "KAFKA_CFG_LISTENERS": "PLAINTEXT://0.0.0.0:9092,CONTROLLER://0.0.0.0:9093",
    "KAFKA_CFG_ADVERTISED_LISTENERS": "PLAINTEXT://localhost:9092,CONTROLLER://localhost:9093",
    "KAFKA_CFG_INTER_BROKER_LISTENER_NAME": "PLAINTEXT",
    "KAFKA_CFG_CONTROLLER_LISTENER_NAMES": "CONTROLLER",
}

requires_kafka = pytest.mark.skipif(
    DockerContainer is None
    or AdminClient is None
    or Consumer is None
    or Producer is None
    or NewTopic is None,
    reason="confluent-kafka or testcontainers not installed",
)


def _wait_for_kafka(bootstrap: str, timeout: float = 90.0) -> None:
    deadline = time.monotonic() + timeout
    last_error: str | None = None
    while time.monotonic() < deadline:
        try:
            admin = AdminClient({"bootstrap.servers": bootstrap})
            admin.list_topics(timeout=5.0)
            return
        except Exception as exc:  # broker not ready yet
            last_error = str(exc)
            time.sleep(1.5)
    raise TimeoutError(f"Kafka at {bootstrap} did not become ready: {last_error}")


@requires_kafka
@pytest.fixture(scope="session")
def kafka_bootstrap(docker_ready: None) -> Iterator[str]:
    """A single-node Kafka KRaft broker in a throwaway container.

    Ports 9092/9093 are bound to the same host ports so the advertised
    listeners (localhost:9092) line up with what clients actually dial.
    """
    container = DockerContainer(KAFKA_IMAGE)
    for key, value in _KAFKA_ENV.items():
        container = container.with_env(key, value)
    container = container.with_bind_ports({9092: 9092, 9093: 9093})

    with container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(KAFKA_PORT)
        bootstrap = f"{host}:{port}"
        _wait_for_kafka(bootstrap)
        yield bootstrap


@requires_kafka
@pytest.fixture
def kafka_admin(kafka_bootstrap: str) -> AdminClient:
    return AdminClient({"bootstrap.servers": kafka_bootstrap})


@requires_kafka
@pytest.fixture
def kafka_topic(kafka_admin: AdminClient) -> str:
    """Create a one-partition dev topic and return its name."""
    topic = f"test-topic-{uuid.uuid4().hex[:8]}"
    futures = kafka_admin.create_topics(
        [NewTopic(topic, num_partitions=1, replication_factor=1)]
    )
    for _, future in futures.items():
        future.result()  # raise if creation failed
    return topic


def produce_records(
    bootstrap: str, topic: str, records: list[tuple[str, str]]
) -> None:
    """Produce ``[(key, value), ...]`` to ``topic`` and wait for delivery."""
    producer = Producer({"bootstrap.servers": bootstrap})
    for key, value in records:
        producer.produce(topic, key=key, value=value)
    producer.flush(timeout=30)


def consume_records(
    bootstrap: str,
    topic: str,
    group: str,
    expected: int,
    timeout: float = 30.0,
    from_beginning: bool = True,
) -> list[Any]:
    """Consume ``expected`` messages for ``group`` and return them."""
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": group,
            "auto.offset.reset": "earliest" if from_beginning else "latest",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([topic])
    messages: list[Any] = []
    deadline = time.monotonic() + timeout
    while len(messages) < expected and time.monotonic() < deadline:
        message = consumer.poll(1.0)
        if message is None:
            continue
        if message.error():
            raise RuntimeError(f"consumer error: {message.error()}")
        messages.append(message)
    consumer.close()
    return messages


def reset_group_to_beginning(bootstrap: str, topic: str, group: str) -> None:
    """Reset ``group``'s committed offset to the start of ``topic``.

    This is the Kafka-side half of the Makefile replay target described in
    §3.11 5b / §5.7 ("resets the classifier consumer group offset to the
    start of posting.discovered").
    """
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": group,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([topic])
    assignment: list[TopicPartition] = []
    deadline = time.monotonic() + 15.0
    while not assignment and time.monotonic() < deadline:
        assignment = consumer.assignment()
        if not assignment:
            consumer.poll(1.0)
    offsets = [
        TopicPartition(tp.topic, tp.partition, TopicPartition.OFFSET_BEGINNING)
        for tp in assignment
    ]
    if offsets:
        consumer.commit(offsets=offsets)
    consumer.close()
