"""Builders shared by the scheduler unit tests."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, Company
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
    watchlisted: bool = False,
    extra: dict[str, str | None] | None = None,
) -> int:
    """A company with one board, committed; returns the board id."""
    company = Company(name=f"Co {token}", watchlisted=watchlisted)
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
    return board.id
