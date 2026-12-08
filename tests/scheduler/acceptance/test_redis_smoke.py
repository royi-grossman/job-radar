"""One smoke test against a real Redis: a poll message lands in the queue of its hiring system."""

from collections.abc import Iterator
from typing import Any

import pytest
from testcontainers.core.container import DockerContainer
from testcontainers.core.waiting_utils import wait_for_logs

from job_radar.feeds.api import Ats
from job_radar.scheduler.api import Queue, make_celery, queue_for
from tests.conftest import compose_image
from tests.scheduler.acceptance.support import make_settings

redis_lib = pytest.importorskip("redis")
IMAGE = compose_image("redis:")


@pytest.fixture(scope="module")
def redis_url(docker_ready: None) -> Iterator[str]:
    container = DockerContainer(IMAGE).with_exposed_ports(6379)
    with container:
        wait_for_logs(container, "Ready to accept connections")
        host = container.get_container_host_ip()
        yield f"redis://{host}:{container.get_exposed_port(6379)}/0"


def depth(client: Any, queue: Queue) -> int:
    return int(client.llen(queue.value))


def test_poll_message_lands_in_its_own_queue_and_no_other(redis_url: str) -> None:
    app = make_celery(make_settings(redis_url=redis_url))
    client = redis_lib.Redis.from_url(redis_url)
    client.flushall()
    app.send_task("radar.poll_board", args=[42], queue=queue_for(Ats.COMEET).value)
    assert depth(client, Queue.COMEET) == 1
    for other in (Queue.GREENHOUSE, Queue.LEVER, Queue.CONTROL):
        assert depth(client, other) == 0
    client.close()


def test_control_message_lands_in_the_control_queue(redis_url: str) -> None:
    app = make_celery(make_settings(redis_url=redis_url))
    client = redis_lib.Redis.from_url(redis_url)
    client.flushall()
    app.send_task("radar.resume_paused_boards", queue=Queue.CONTROL.value)
    assert depth(client, Queue.CONTROL) == 1
    for other in (Queue.GREENHOUSE, Queue.LEVER, Queue.COMEET):
        assert depth(client, other) == 0
    client.close()
