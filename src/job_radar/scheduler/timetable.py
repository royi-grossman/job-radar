"""What runs when: queues, poll tiers and the settings behind them."""

import logging
import os
import re
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Final, Self

from celery import Celery
from celery.schedules import crontab
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.orm import Session

from job_radar.db.api import Ats, AtsBoard, BoardStatus, BoardTier, Company
from job_radar.settings import SettingsError

log = logging.getLogger(__name__)

TIMEZONE: Final = "Asia/Jerusalem"
RESUME_EVERY: Final = timedelta(hours=1)
TASK_DISPATCH: Final = "radar.dispatch_due_polls"
TASK_POLL: Final = "radar.poll_board"
TASK_CHECK: Final = "radar.check_boards"
TASK_SYNC: Final = "radar.sync_companies"
TASK_RESUME: Final = "radar.resume_paused_boards"
POLLABLE: Final = (BoardStatus.OK.value, BoardStatus.STALE.value, BoardStatus.UNHEALTHY.value)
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
    def from_env(cls, env: Mapping[str, str] | None = None, *, require_redis: bool = True) -> Self:
        """Read ``RADAR_REDIS_URL`` and the ``RADAR_TIER_*_MINUTES`` overrides.

        Commands that never talk to the broker pass ``require_redis=False``.
        """
        source = os.environ if env is None else env
        redis_url = source.get("RADAR_REDIS_URL") or ""
        if require_redis and not redis_url:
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


@dataclass(slots=True, frozen=True)
class DispatchSummary:
    """What one dispatch run found and sent."""

    due: int
    queued: dict[Queue, int]
    skipped_no_token: int


@dataclass(slots=True, frozen=True)
class _Due:
    board_id: int
    ats: Ats
    has_token: bool


def _due_rows(session: Session, now: datetime, s: ScheduleSettings) -> list[_Due]:
    """One query for every pollable board; the tier rule decides which are due."""
    token = func.coalesce(AtsBoard.extra["api_token"].as_string(), "")
    query = (
        select(
            AtsBoard.id,
            AtsBoard.ats,
            AtsBoard.tier,
            AtsBoard.last_polled_at,
            Company.watchlisted,
            (token != "").label("has_token"),
        )
        .join(Company, Company.id == AtsBoard.company_id)
        .where(AtsBoard.status.in_(POLLABLE))
        .order_by(AtsBoard.id)
    )
    due: list[_Due] = []
    for row in session.execute(query):
        tier = BoardTier.FAST if row.watchlisted else BoardTier(row.tier)
        # A little early is fine: a board due in a few minutes goes out now, not a run late.
        if (
            row.last_polled_at is None
            or now - row.last_polled_at >= tier_interval(tier, s) - s.dispatch_every
        ):
            due.append(_Due(row.id, Ats(row.ats), row.has_token))
    return due


def due_boards(session: Session, now: datetime, s: ScheduleSettings) -> list[tuple[int, Ats]]:
    """Boards whose tier interval has passed (or never polled), lowest id first."""
    return [(d.board_id, d.ats) for d in _due_rows(session, now, s)]


def due_summary(session: Session, now: datetime, s: ScheduleSettings) -> DispatchSummary:
    """What a dispatch would send right now, without sending anything."""
    rows = _due_rows(session, now, s)
    sendable = [row for row in rows if row.ats is not Ats.COMEET or row.has_token]
    queued = Counter(queue_for(row.ats) for row in sendable)
    return DispatchSummary(
        due=len(rows), queued=dict(queued), skipped_no_token=len(rows) - len(sendable)
    )


def dispatch_due_polls(
    session_factory: Callable[[], Session],
    send: Callable[[int, Ats], None],
    now_fn: Callable[[], datetime],
    s: ScheduleSettings,
) -> DispatchSummary:
    """Send one poll message per due board. Comeet boards without a token are not sent."""
    with session_factory() as session:
        rows = _due_rows(session, now_fn(), s)
    queued: Counter[Queue] = Counter()
    skipped = 0
    for row in rows:
        if row.ats is Ats.COMEET and not row.has_token:
            skipped += 1
            continue
        send(row.board_id, row.ats)
        queued[queue_for(row.ats)] += 1
    if skipped:
        log.info("%d comeet boards have no token yet and were not sent", skipped)
    log.debug("dispatch: %d due, %d sent", len(rows), sum(queued.values()))
    return DispatchSummary(due=len(rows), queued=dict(queued), skipped_no_token=skipped)


def resume_paused_boards(
    session_factory: Callable[[], Session],
    now_fn: Callable[[], datetime],
    s: ScheduleSettings,
) -> int:
    """Un-pause boards that have rested for ``resume_paused_after``.

    A refusal is usually temporary. A board that is refused again simply pauses again. A board
    never polled was paused by its name check, so it goes back to ``pending_review`` and the
    next check retries it; a polled one goes back to ``ok``. Boards that are ``off`` or waiting
    for review are never touched. Returns how many resumed.
    """
    cutoff = now_fn() - s.resume_paused_after
    query = (
        update(AtsBoard)
        .where(
            AtsBoard.status == BoardStatus.PAUSED.value,
            or_(AtsBoard.last_polled_at.is_(None), AtsBoard.last_polled_at < cutoff),
        )
        .values(
            status=case(
                (AtsBoard.last_polled_at.is_(None), BoardStatus.PENDING_REVIEW.value),
                else_=BoardStatus.OK.value,
            )
        )
        .returning(AtsBoard.id)
    )
    with session_factory() as session:
        ids = sorted(session.scalars(query))
        session.commit()
    if ids:
        log.info("resumed %d paused boards: %s", len(ids), ids)
    return len(ids)


def route_task(
    name: str, args: Any = (), kwargs: Any = None, *_: Any, **__: Any
) -> dict[str, str] | None:
    """Pick a queue without touching the database.

    Board checks go to the queue of their hiring system; the other timetable tasks go to
    ``control``. Polls are sent with an explicit queue by the dispatcher, so they have no rule.
    """
    if name == TASK_CHECK:
        ats: Any = args[0] if args else (kwargs or {}).get("ats")
        return {"queue": queue_for(Ats(ats)).value}
    if name in (TASK_DISPATCH, TASK_SYNC, TASK_RESUME):
        return {"queue": Queue.CONTROL.value}
    return None


def beat_schedule(s: ScheduleSettings) -> dict[str, dict[str, Any]]:
    """The Beat entries, built from the settings."""
    hour, minute = (int(part) for part in s.sync_at.split(":"))
    control = {"queue": Queue.CONTROL.value}
    schedule: dict[str, dict[str, Any]] = {
        "dispatch-due-polls": {
            "task": TASK_DISPATCH,
            "schedule": s.dispatch_every,
            "options": control,
        },
        "sync-companies": {
            "task": TASK_SYNC,
            "schedule": crontab(hour=hour, minute=minute),
            "options": control,
        },
        "resume-paused-boards": {
            "task": TASK_RESUME,
            "schedule": RESUME_EVERY,
            "options": control,
        },
    }
    for ats in Ats:
        schedule[f"check-boards-{ats.value}"] = {
            "task": TASK_CHECK,
            "schedule": s.check_every,
            "args": [ats.value],
            "options": {"queue": queue_for(ats).value},
        }
    return schedule


def make_celery(s: ScheduleSettings) -> Celery:
    """A Celery app with the routing, worker options and Beat timetable of this module."""
    app = Celery("job_radar", include=["job_radar.scheduler.tasks"])
    app.conf.update(
        broker_url=s.redis_url,
        broker_connection_retry_on_startup=True,
        task_default_queue=Queue.CONTROL.value,
        task_routes=route_task,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        task_ignore_result=True,
        task_acks_late=False,
        task_time_limit=s.task_time_limit_s,
        worker_concurrency=1,
        worker_prefetch_multiplier=1,
        timezone=TIMEZONE,
        beat_schedule=beat_schedule(s),
    )
    return app
