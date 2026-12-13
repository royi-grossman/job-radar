"""Refuse to run on a database whose schema is not the one this code was written for."""

import logging
import time
from functools import cache
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError, ProgrammingError

log = logging.getLogger(__name__)

_MIGRATIONS = Path(__file__).with_name("migrations")
_STORED = text("SELECT version_num FROM public.alembic_version")


class SchemaMismatch(RuntimeError):
    """The database schema is older or newer than the code, or cannot be read."""


@cache
def _packaged_revision() -> str:
    head = ScriptDirectory(str(_MIGRATIONS)).get_current_head()
    if head is None:
        raise RuntimeError(f"no migrations found in {_MIGRATIONS}")
    return head


def _stored_revision(engine: Engine, wait_seconds: float, retry_seconds: float) -> str | None:
    """The revision the database is at; retries while the database cannot be reached."""
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            with engine.connect() as conn:
                return ", ".join(conn.execute(_STORED).scalars()) or None
        except OperationalError as exc:
            if time.monotonic() >= deadline:
                raise
            log.warning(
                "cannot reach the database (%s); trying again in %s s", exc.orig, retry_seconds
            )
            time.sleep(retry_seconds)


def require_current_schema(
    engine: Engine, *, wait_seconds: float = 60.0, retry_seconds: float = 5.0
) -> None:
    """Return if the database is at the newest packaged migration, else raise ``SchemaMismatch``.

    While the database is unreachable it retries every ``retry_seconds``; after
    ``wait_seconds`` the ``OperationalError`` is raised.
    """
    needed = _packaged_revision()
    try:
        stored = _stored_revision(engine, wait_seconds, retry_seconds)
    except ProgrammingError as exc:  # no version table, or no right to read it
        raise SchemaMismatch(
            f"cannot read the database schema revision (an older schema), this code needs "
            f"{needed}; run `make migrate`"
        ) from exc
    if stored != needed:
        raise SchemaMismatch(
            f"database schema is at revision {stored or 'none'}, this code needs {needed}; "
            "run `make migrate`"
        )
