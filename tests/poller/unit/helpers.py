"""Builders shared by the poller unit tests."""

from collections.abc import Callable

import httpx
from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, Company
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


def add_board(
    session: Session,
    ats: str = "greenhouse",
    token: str = "acmelabs",
    *,
    company: str = "Acme Labs",
    status: str = "pending_review",
    extra: dict[str, str] | None = None,
    match_score: float | None = None,
    domain: str | None = None,
    name_he: str | None = None,
) -> AtsBoard:
    """A company with one board, committed."""
    owner = Company(name=company, domain=domain, name_he=name_he)
    session.add(owner)
    session.flush()
    board = AtsBoard(
        company_id=owner.id,
        ats=ats,
        token=token,
        found_by="test",
        status=status,
        extra=extra or {},
        match_score=match_score,
    )
    session.add(board)
    session.commit()
    return board
