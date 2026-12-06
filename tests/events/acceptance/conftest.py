"""Fixtures: one Kafka container per session, one isolated environment per test.

The broker uses the image and settings of ``compose.yaml`` with automatic topic
creation off. Isolation is by name: every test gets its own topic prefix and
consumer-name stem, and a fresh database from ``migrated_db``.
"""

import time
import uuid
from collections.abc import Iterator

import pytest
from testcontainers.core.container import DockerContainer

from job_radar.settings import EventSettings
from tests.conftest import MigratedDb, compose_image
from tests.events.acceptance.support import (
    EventsEnv,
    create_topic_directly,
    free_port,
    produce_raw,
    read_topic,
)

READY_DEADLINE_SECONDS = 150.0


def _wait_until_ready(bootstrap: str) -> None:
    """Ready means a real produce and consume round trip works (not a fixed sleep)."""
    end = time.monotonic() + READY_DEADLINE_SECONDS
    while True:
        topic = f"ready.{uuid.uuid4().hex[:8]}"
        try:
            create_topic_directly(bootstrap, topic)
            produce_raw(bootstrap, topic, key="k", value=b"ping", event_id=None)
            if len(read_topic(bootstrap, topic, deadline=10)) == 1:
                return
        except Exception:
            if time.monotonic() > end:
                raise
        time.sleep(1)


@pytest.fixture(scope="session")
def kafka_broker(docker_ready: None) -> Iterator[str]:
    """One single-node KRaft broker for the whole session; yields its bootstrap address."""
    port = free_port()
    container = (
        DockerContainer(compose_image("apache/kafka"))
        .with_bind_ports(port, port)
        .with_env("KAFKA_NODE_ID", "1")
        .with_env("KAFKA_PROCESS_ROLES", "broker,controller")
        .with_env(
            "KAFKA_LISTENERS",
            f"PLAINTEXT://0.0.0.0:9092,CONTROLLER://0.0.0.0:9093,HOST://0.0.0.0:{port}",
        )
        .with_env(
            "KAFKA_ADVERTISED_LISTENERS", f"PLAINTEXT://localhost:9092,HOST://127.0.0.1:{port}"
        )
        .with_env(
            "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP",
            "CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT,HOST:PLAINTEXT",
        )
        .with_env("KAFKA_INTER_BROKER_LISTENER_NAME", "PLAINTEXT")
        .with_env("KAFKA_CONTROLLER_LISTENER_NAMES", "CONTROLLER")
        .with_env("KAFKA_CONTROLLER_QUORUM_VOTERS", "1@localhost:9093")
        .with_env("KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR", "1")
        .with_env("KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR", "1")
        .with_env("KAFKA_TRANSACTION_STATE_LOG_MIN_ISR", "1")
        .with_env("KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS", "0")
        .with_env("KAFKA_NUM_PARTITIONS", "1")
        .with_env("KAFKA_AUTO_CREATE_TOPICS_ENABLE", "false")
        .with_env("KAFKA_HEAP_OPTS", "-Xmx512M -Xms256M")
        .with_env("CLUSTER_ID", "MkU3OEVBNTcwNTJENDM2Qk")
    )
    with container:
        bootstrap = f"127.0.0.1:{port}"
        _wait_until_ready(bootstrap)
        yield bootstrap


@pytest.fixture
def ev(migrated_db: MigratedDb, kafka_broker: str) -> Iterator[EventsEnv]:
    """A fresh database, a unique topic prefix and consumer stem, short test timeouts."""
    stem = f"t{uuid.uuid4().hex[:8]}"
    settings = EventSettings(
        kafka_bootstrap_servers=kafka_broker,
        topic_prefix=f"{stem}.",
        relay_poll_seconds=0.2,
        delivery_timeout_seconds=5.0,
        health_check_seconds=0.0,
    )
    env = EventsEnv(db=migrated_db, bootstrap=kafka_broker, stem=stem, settings=settings)
    try:
        yield env
    finally:
        env.close()
