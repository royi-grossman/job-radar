"""Fixtures for the events unit tests: one Kafka per session, topics isolated by prefix."""

import socket
import time
import uuid
from collections.abc import Iterator

import pytest
from confluent_kafka import Consumer, KafkaException, Producer
from confluent_kafka.admin import AdminClient
from confluent_kafka.cimpl import NewTopic
from sqlalchemy.engine import Engine
from testcontainers.core.container import DockerContainer

from job_radar.events.api import EventSettings
from tests.conftest import MigratedDb, compose_image

BROKER_PORT = 9092
CONTROLLER_PORT = 9093


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _roundtrip(bootstrap: str, timeout: float) -> None:
    """Produce one message and read it back: the broker is really ready."""
    topic = f"probe-{uuid.uuid4().hex}"
    admin = AdminClient({"bootstrap.servers": bootstrap})
    for future in admin.create_topics([NewTopic(topic, 1, 1)]).values():
        future.result(timeout)
    producer = Producer({"bootstrap.servers": bootstrap})
    producer.produce(topic, value=b"ping")
    if producer.flush(timeout) != 0:
        raise KafkaException("probe message not delivered")
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": topic,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        }
    )
    try:
        consumer.subscribe([topic])
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message = consumer.poll(1.0)
            if message is not None and message.error() is None:
                return
        raise RuntimeError("probe message not received")
    finally:
        consumer.close()


@pytest.fixture(scope="session")
def kafka_broker(docker_ready: None) -> Iterator[str]:
    """Bootstrap address of a single-node KRaft Kafka with topic auto-creation off."""
    port = _free_port()
    container = (
        DockerContainer(compose_image("apache/kafka"))
        .with_bind_ports(BROKER_PORT, port)
        .with_env("KAFKA_NODE_ID", "1")
        .with_env("KAFKA_PROCESS_ROLES", "broker,controller")
        .with_env(
            "KAFKA_LISTENERS",
            f"PLAINTEXT://0.0.0.0:{BROKER_PORT},CONTROLLER://0.0.0.0:{CONTROLLER_PORT}",
        )
        .with_env("KAFKA_ADVERTISED_LISTENERS", f"PLAINTEXT://127.0.0.1:{port}")
        .with_env(
            "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP", "CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT"
        )
        .with_env("KAFKA_INTER_BROKER_LISTENER_NAME", "PLAINTEXT")
        .with_env("KAFKA_CONTROLLER_LISTENER_NAMES", "CONTROLLER")
        .with_env("KAFKA_CONTROLLER_QUORUM_VOTERS", f"1@localhost:{CONTROLLER_PORT}")
        .with_env("KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR", "1")
        .with_env("KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR", "1")
        .with_env("KAFKA_TRANSACTION_STATE_LOG_MIN_ISR", "1")
        .with_env("KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS", "0")
        .with_env("KAFKA_AUTO_CREATE_TOPICS_ENABLE", "false")
        .with_env("KAFKA_HEAP_OPTS", "-Xmx512M -Xms256M")
        .with_env("CLUSTER_ID", "MkU3OEVBNTcwNTJENDM2Qk")
    )
    bootstrap = f"127.0.0.1:{port}"
    with container:
        deadline = time.monotonic() + 120
        while True:
            try:
                _roundtrip(bootstrap, timeout=10.0)
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise
                time.sleep(1)
        yield bootstrap


@pytest.fixture
def event_settings(kafka_broker: str) -> Iterator[EventSettings]:
    """Settings with a unique topic prefix; topics created with it are deleted afterwards."""
    prefix = f"t{uuid.uuid4().hex[:8]}."
    settings = EventSettings(
        kafka_bootstrap_servers=kafka_broker,
        topic_prefix=prefix,
        delivery_timeout_seconds=5.0,
        relay_poll_seconds=0.05,
        retry_base_seconds=60.0,
        health_check_seconds=0.0,
    )
    yield settings
    admin = AdminClient({"bootstrap.servers": kafka_broker})
    names = [name for name in admin.list_topics(timeout=10).topics if name.startswith(prefix)]
    if names:
        for future in admin.delete_topics(names, operation_timeout=10).values():
            future.result(10)


@pytest.fixture
def core_engine(migrated_db: MigratedDb) -> Engine:
    """Engine for the role the relay and consumers really use."""
    return migrated_db.core
