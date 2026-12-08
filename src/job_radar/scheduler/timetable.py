"""What runs when: queues, poll tiers and the settings behind them."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from typing import Final, Self

from job_radar.db.api import Ats, AtsBoard, BoardTier, Company
from job_radar.settings import SettingsError

TIMEZONE: Final = "Asia/Jerusalem"
_SYNC_AT = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


class Queue(StrEnum):
    """Celery queues: one per hiring system (one worker each) and one for the timetable work."""

    GREENHOUSE = "poll.greenhouse"
    COMEET = "poll.comeet"
    LEVER = "poll.lever"
    CONTROL = "control"


_ATS_QUEUES: Final = {
    Ats.GREENHOUSE: Queue.GREENHOUSE,
    Ats.COMEET: Queue.COMEET,
    Ats.LEVER: Queue.LEVER,
}


def queue_for(ats: Ats) -> Queue:
    """The queue of the single worker that talks to this hiring system."""
    return _ATS_QUEUES[ats]


def _minutes(env: Mapping[str, str], name: str, default: timedelta) -> timedelta:
    """A whole, positive number of minutes; an empty or missing variable gives ``default``."""
    raw = env.get(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SettingsError(f"{name} must be a whole number of minutes, got {raw!r}") from None
    if value < 1:
        raise SettingsError(f"{name} must be at least 1, got {value}")
    return timedelta(minutes=value)


@dataclass(slots=True, frozen=True)
class ScheduleSettings:
    """How often each tier is polled and when the other jobs run."""

    redis_url: str = field(repr=False)
    fast_every: timedelta = timedelta(minutes=30)
    normal_every: timedelta = timedelta(hours=6)
    stale_every: timedelta = timedelta(hours=24)
    dispatch_every: timedelta = timedelta(minutes=5)
    check_every: timedelta = timedelta(hours=6)
    sync_at: str = "03:00"
    resume_paused_after: timedelta = timedelta(hours=24)
    task_time_limit_s: int = 600

    def __post_init__(self) -> None:
        if not _SYNC_AT.fullmatch(self.sync_at):
            raise SettingsError(f"sync_at must look like 03:00, got {self.sync_at!r}")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        """Read ``RADAR_REDIS_URL`` (required) and the ``RADAR_TIER_*_MINUTES`` overrides."""
        source = os.environ if env is None else env
        redis_url = source.get("RADAR_REDIS_URL")
        if not redis_url:
            raise SettingsError("Missing environment variables: RADAR_REDIS_URL")
        defaults = cls(redis_url=redis_url)
        return cls(
            redis_url=redis_url,
            fast_every=_minutes(source, "RADAR_TIER_FAST_MINUTES", defaults.fast_every),
            normal_every=_minutes(source, "RADAR_TIER_NORMAL_MINUTES", defaults.normal_every),
            stale_every=_minutes(source, "RADAR_TIER_STALE_MINUTES", defaults.stale_every),
        )


def effective_tier(board: AtsBoard, company: Company) -> BoardTier:
    """Boards of watchlisted companies are fast; the others keep the tier the poller stored."""
    if company.watchlisted:
        return BoardTier.FAST
    return BoardTier(board.tier)


def tier_interval(tier: BoardTier, s: ScheduleSettings) -> timedelta:
    """How long a board of this tier waits between polls."""
    match tier:
        case BoardTier.FAST:
            return s.fast_every
        case BoardTier.NORMAL:
            return s.normal_every
        case BoardTier.STALE:
            return s.stale_every
