"""Builders shared by the poller unit tests."""

from collections.abc import Callable

import httpx

from job_radar.poller.api import HttpSettings, PoliteClient


class FakeClock:
    """A clock that only moves when ``sleep`` is called (or ``advance``)."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_client(
    handler: Callable[[httpx.Request], httpx.Response],
    clock: FakeClock | None = None,
    settings: HttpSettings | None = None,
) -> PoliteClient:
    fake = clock or FakeClock()
    return PoliteClient(
        settings or HttpSettings(),
        transport=httpx.MockTransport(handler),
        clock=fake,
        sleep=fake.sleep,
    )
