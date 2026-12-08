"""Injecting fakes into the Celery task module.

The task module keeps one client, one raw store and one session factory per worker
process behind module-level accessors. The tests replace those accessors; every guess
about their names lives in this one file.
"""

from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from job_radar.poller.api import PoliteClient
from job_radar.rawstore.api import RawStore
from job_radar.scheduler import tasks
from job_radar.scheduler.api import ScheduleSettings


def install(
    monkeypatch: pytest.MonkeyPatch,
    *,
    client: PoliteClient | None = None,
    raw_store: RawStore | None = None,
    session_factory: sessionmaker[Session] | Any = None,
    settings: ScheduleSettings | None = None,
) -> None:
    if client is not None:
        monkeypatch.setattr(tasks, "get_client", lambda: client)
    if raw_store is not None:
        monkeypatch.setattr(tasks, "get_raw_store", lambda: raw_store)
    if session_factory is not None:
        monkeypatch.setattr(tasks, "get_session_factory", lambda: session_factory)
    if settings is not None:
        monkeypatch.setattr(tasks, "get_settings", lambda: settings)
