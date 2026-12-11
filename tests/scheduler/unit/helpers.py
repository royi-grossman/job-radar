"""Builders shared by the scheduler unit tests."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from job_radar.db.api import AppUser, AtsBoard, Company, WatchedCompany
from job_radar.scheduler.api import ScheduleSettings

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
SETTINGS = ScheduleSettings(redis_url="redis://127.0.0.1:6379/0")


def ago(**kwargs: float) -> datetime:
    return NOW - timedelta(**kwargs)


def add_board(
    session: Session,
    *,
    ats: str = "greenhouse",
    token: str = "acmelabs",
    status: str = "ok",
    tier: str = "normal",
    last_polled_at: datetime | None = None,
    watched_by: Engine | None = None,
    extra: dict[str, str | None] | None = None,
) -> int:
    """A company with one board, committed; returns the board id.

    ``watched_by`` is an owner engine: the company is then watched by the one user (the
    workers' role cannot write the watchlist).
    """
    company = Company(name=f"Co {token}")
    session.add(company)
    session.flush()
    board = AtsBoard(
        company_id=company.id,
        ats=ats,
        token=token,
        found_by="test",
        status=status,
        tier=tier,
        last_polled_at=last_polled_at,
        extra=extra or {},
    )
    session.add(board)
    session.commit()
    if watched_by is not None:
        with Session(watched_by) as owner_session, owner_session.begin():
            user_id = owner_session.scalar(select(func.min(AppUser.id)))
            assert user_id is not None
            owner_session.add(WatchedCompany(user_id=user_id, company_id=company.id))
    return board.id
