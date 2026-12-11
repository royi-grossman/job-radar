"""Helpers for the scheduler acceptance tests (public interfaces only)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from job_radar.db.api import BoardStatus, BoardTier
from job_radar.feeds.api import Ats
from job_radar.scheduler.api import Queue, ScheduleSettings
from tests.poller.acceptance.support import Env

NOW = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)
REDIS_URL = "redis://localhost:6379/0"
SECRET_REDIS_URL = "redis://:hunter2-secret@cache.example.test:6379/0"


def make_settings(**kwargs: Any) -> ScheduleSettings:
    kwargs.setdefault("redis_url", REDIS_URL)
    return ScheduleSettings(**kwargs)


def ago(**delta: float) -> datetime:
    return NOW - timedelta(**delta)


def mark_watchlisted(env: Env, board_id: int, value: bool = True) -> None:
    """Watch (or stop watching) the board's company as the one user."""
    with env.db.owner.begin() as conn:
        company = "(SELECT company_id FROM core.ats_board WHERE id = :i)"
        if value:
            conn.execute(
                text(
                    "INSERT INTO core.watched_company (user_id, company_id) "
                    f"SELECT min(id), {company} FROM core.app_user ON CONFLICT DO NOTHING"
                ),
                {"i": board_id},
            )
        else:
            conn.execute(
                text(f"DELETE FROM core.watched_company WHERE company_id = {company}"),
                {"i": board_id},
            )


def set_tier(env: Env, board_id: int, tier: BoardTier) -> None:
    with env.db.owner.begin() as conn:
        conn.execute(
            text("UPDATE core.ats_board SET tier = :t WHERE id = :i"),
            {"t": tier.value, "i": board_id},
        )


def board(
    env: Env,
    *,
    status: BoardStatus = BoardStatus.OK,
    tier: BoardTier | None = None,
    watchlisted: bool = False,
    last_polled_at: datetime | None = None,
    ats: Ats = Ats.GREENHOUSE,
    token: str = "acme",
    api_token: str | None = "TOKEN-ABC-123",
) -> int:
    """A board with a company of its own; Comeet boards carry an api token by default."""
    if ats is Ats.COMEET:
        board_id = env.new_comeet_board(
            slug=token, uid="41.AB1", api_token=api_token, status=status,
            last_polled_at=last_polled_at,
        )  # fmt: skip
    else:
        board_id = env.new_board(ats, token, status=status, last_polled_at=last_polled_at)
    if watchlisted:
        mark_watchlisted(env, board_id)
    if tier is not None:
        set_tier(env, board_id, tier)
    return board_id


class Sent:
    """A fake ``send``: remembers every (board id, hiring system) it was given."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, Ats]] = []

    def __call__(self, board_id: int, ats: Ats) -> None:
        self.calls.append((board_id, ats))

    def ids(self) -> list[int]:
        return [board_id for board_id, _ in self.calls]


def clock_at(moment: datetime) -> Callable[[], datetime]:
    return lambda: moment


def queue_names() -> tuple[str, ...]:
    return tuple(q.value for q in Queue)
