"""Celery tasks: thin wrappers that call the poller and the company sync.

One HTTP client, one raw store and one database engine live in each worker process. They are
created when the process starts (or on first use) and never per task. A task never raises:
an expected failure is already counted by the code it calls, an unexpected one is logged once
and the task ends, because the next timetable run is the retry.
"""

import atexit
import functools
import logging
import os
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from celery import shared_task
from celery.signals import worker_process_init, worker_process_shutdown
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from job_radar.companies.api import (
    DEFAULT_TECHMAP_PATH,
    DEFAULT_TECHMAP_URL,
    SyncAlreadyRunning,
    TechmapRepo,
    sync_techmap,
)
from job_radar.db.api import Ats, make_engine
from job_radar.obs import api as obs
from job_radar.poller.api import HttpSettings, PoliteClient, check_pending_boards, poll_boards
from job_radar.rawstore.api import (
    BotoCoreError,
    ClientError,
    RawStore,
    S3RawStore,
    make_s3_client,
)
from job_radar.scheduler import timetable
from job_radar.scheduler.timetable import (
    TASK_CHECK,
    TASK_DISPATCH,
    TASK_POLL,
    TASK_RESUME,
    TASK_SYNC,
    ScheduleSettings,
    queue_for,
)
from job_radar.settings import RawStoreSettings, SettingsError, core_url_from_env

log = logging.getLogger(__name__)

SYNC_TIME_LIMIT_S: Final = 3600


class _Resources:
    """What one worker process holds on to between tasks."""

    __slots__ = ("client", "engine", "raw_store", "session_factory")

    def __init__(self) -> None:
        self.client: PoliteClient | None = None
        self.engine: Engine | None = None
        self.raw_store: RawStore | None = None
        self.session_factory: sessionmaker[Session] | None = None


_resources = _Resources()


def _now() -> datetime:
    return datetime.now(UTC)


@functools.cache
def get_settings() -> ScheduleSettings:
    return ScheduleSettings.from_env()


def get_client() -> PoliteClient:
    if _resources.client is None:
        _resources.client = PoliteClient(HttpSettings())
    return _resources.client


def get_raw_store() -> RawStore:
    if _resources.raw_store is None:
        settings = RawStoreSettings.from_env()
        try:
            _resources.raw_store = S3RawStore(make_s3_client(settings), settings.bucket)
        except (BotoCoreError, ClientError, ValueError) as exc:
            raise SettingsError(f"cannot set up the raw store ({type(exc).__name__})") from None
    return _resources.raw_store


def get_session_factory() -> sessionmaker[Session]:
    if _resources.session_factory is None:
        _resources.engine = make_engine(core_url_from_env())
        _resources.session_factory = sessionmaker(_resources.engine)
    return _resources.session_factory


@worker_process_init.connect
def _open_resources(**_: Any) -> None:
    """Build the shared client, raw store and engine once, when the worker process starts."""
    obs.setup("worker")  # here and not at import: the pool's processes are forked
    get_client()
    get_session_factory()
    try:
        get_raw_store()
    except SettingsError:
        log.warning("raw store is not set up; poll tasks will fail until it is")


@worker_process_shutdown.connect
def _close_resources(**_: Any) -> None:
    obs.shutdown()
    if _resources.client is not None:
        _resources.client.close()
    if _resources.engine is not None:
        _resources.engine.dispose()
    _resources.client = _resources.engine = _resources.raw_store = None
    _resources.session_factory = None


# Without a prefork pool (the solo pool) there is no process-shutdown signal: close at exit.
atexit.register(_close_resources)


def _never_raises(func: Callable[..., None]) -> Callable[..., None]:
    """Log an unexpected exception once and end the task; there are no Celery retries."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        try:
            func(*args, **kwargs)
        except Exception:
            log.exception("task %s failed", func.__name__)

    return wrapper


def send_poll(board_id: int, ats: Ats) -> None:
    """Queue one poll on the queue of the board's hiring system."""
    poll_board.apply_async(
        args=[board_id],
        queue=queue_for(ats).value,
        # A poll not started within one dispatch interval is dropped; the next dispatch resends it.
        expires=get_settings().dispatch_every.total_seconds(),
    )


@shared_task(name=TASK_DISPATCH)
@_never_raises
def dispatch_due_polls() -> None:
    summary = timetable.dispatch_due_polls(get_session_factory(), send_poll, _now, get_settings())
    queued = {queue.value: count for queue, count in summary.queued.items()}
    log.info(
        "dispatch finished: due=%d queued=%s skipped_no_token=%d",
        summary.due,
        queued,
        summary.skipped_no_token,
    )


@shared_task(name=TASK_POLL)
@_never_raises
def poll_board(board_id: int) -> None:
    # Always sent with an explicit queue (only the dispatcher sends it); no routing rule exists.
    # A slow queue can make the dispatcher send a board twice; the second run is skipped as recent.
    summary = poll_boards(
        get_session_factory(),
        get_client(),
        get_raw_store(),
        _now,
        board_ids=[board_id],
        min_interval=get_settings().dispatch_every,
    )
    counts = " ".join(f"{k}={v}" for k, v in asdict(summary).items() if v)
    log.info("poll of board %s finished: %s", board_id, counts or "nothing to do")


@shared_task(name=TASK_CHECK)
@_never_raises
def check_boards(ats: str) -> None:
    results = check_pending_boards(get_session_factory(), get_client(), ats=Ats(ats))
    outcomes = Counter(str(result.outcome) for result in results)
    log.info("board check for %s finished: checked=%d %s", ats, len(results), dict(outcomes))


@shared_task(name=TASK_SYNC, time_limit=SYNC_TIME_LIMIT_S)
@_never_raises
def sync_companies() -> None:
    url = os.environ.get("RADAR_TECHMAP_URL") or DEFAULT_TECHMAP_URL
    path = Path(os.environ.get("RADAR_TECHMAP_PATH") or DEFAULT_TECHMAP_PATH)
    try:
        with get_session_factory()() as session:
            summary = sync_techmap(session, TechmapRepo(url, path), _now())
    except SyncAlreadyRunning:
        log.info("company sync is already running elsewhere, skipped")
        return
    log.info("company sync finished: %s", asdict(summary))


@shared_task(name=TASK_RESUME)
@_never_raises
def resume_paused_boards() -> None:
    count = timetable.resume_paused_boards(get_session_factory(), _now, get_settings())
    log.info("resume finished: %d boards", count)
