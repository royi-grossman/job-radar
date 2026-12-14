"""Refusing to run against a database whose schema does not fit the code."""

import inspect
import socket
import time
from typing import Any

import psycopg
import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from job_radar.db.api import SchemaMismatch, make_engine, require_current_schema
from tests.conftest import ROOT, MigratedDb, run_alembic

MIGRATIONS = ROOT / "src" / "job_radar" / "db" / "migrations"


def _head() -> str:
    head = ScriptDirectory(str(MIGRATIONS)).get_current_head()
    assert head is not None
    return head


def _previous() -> str:
    previous = ScriptDirectory(str(MIGRATIONS)).get_revision(_head()).down_revision
    assert isinstance(previous, str)
    return previous


def _sql(engine: Engine, statement: str, **params: Any) -> None:
    with engine.begin() as conn:
        conn.execute(text(statement), params)


def _check(engine: Engine) -> None:
    require_current_schema(engine, wait_seconds=1.0, retry_seconds=0.1)


def test_waiting_defaults_are_one_minute_in_five_second_steps() -> None:
    parameters = inspect.signature(require_current_schema).parameters

    assert parameters["wait_seconds"].default == 60.0
    assert parameters["retry_seconds"].default == 5.0


def test_mismatch_is_a_runtime_error() -> None:
    assert issubclass(SchemaMismatch, RuntimeError)


@pytest.mark.integration
def test_current_schema_passes_for_both_app_roles(migrated_db: MigratedDb) -> None:
    _check(migrated_db.core)
    _check(migrated_db.api)


@pytest.mark.integration
@pytest.mark.parametrize("stored", ["previous", "unknown"])
def test_wrong_revision_raises_with_both_revisions(migrated_db: MigratedDb, stored: str) -> None:
    revision = _previous() if stored == "previous" else "zz_from_the_future"
    _sql(migrated_db.owner, "UPDATE public.alembic_version SET version_num = :v", v=revision)

    with pytest.raises(SchemaMismatch) as caught:
        _check(migrated_db.core)

    message = str(caught.value)
    assert revision in message
    assert _head() in message
    assert "make migrate" in message


@pytest.mark.integration
@pytest.mark.parametrize(
    "statement",
    ["DELETE FROM public.alembic_version", "DROP TABLE public.alembic_version"],
    ids=["no-row", "no-table"],
)
def test_missing_revision_raises(migrated_db: MigratedDb, statement: str) -> None:
    _sql(migrated_db.owner, statement)

    with pytest.raises(SchemaMismatch, match="make migrate"):
        _check(migrated_db.core)


@pytest.mark.integration
def test_never_migrated_database_raises(fresh_db: MigratedDb) -> None:
    with pytest.raises(SchemaMismatch, match="make migrate"):
        _check(fresh_db.core)


@pytest.mark.integration
def test_unreadable_revision_raises(migrated_db: MigratedDb) -> None:
    _sql(migrated_db.owner, "REVOKE SELECT ON public.alembic_version FROM app_core")

    with pytest.raises(SchemaMismatch, match="make migrate"):
        _check(migrated_db.core)


@pytest.mark.integration
def test_database_one_step_behind_raises(migrated_db: MigratedDb) -> None:
    run_alembic(migrated_db.owner_url, "downgrade", "-1")

    with pytest.raises(SchemaMismatch):
        _check(migrated_db.core)


@pytest.mark.integration
def test_read_access_comes_and_goes_with_the_migration(migrated_db: MigratedDb) -> None:
    def privileges() -> list[bool]:
        with migrated_db.owner.connect() as conn:
            return [
                bool(
                    conn.execute(
                        text("SELECT has_table_privilege(:r, 'public.alembic_version', :p)"),
                        {"r": role, "p": privilege},
                    ).scalar_one()
                )
                for role in ("app_core", "app_api")
                for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE")
            ]

    read_only = [True, False, False, False] * 2
    assert privileges() == read_only
    run_alembic(migrated_db.owner_url, "downgrade", "0004_user_watchlist_labels")
    assert privileges() == [False] * 8
    run_alembic(migrated_db.owner_url, "upgrade", "head")
    assert privileges() == read_only
    run_alembic(migrated_db.owner_url, "downgrade", "base")
    run_alembic(migrated_db.owner_url, "upgrade", "head")
    assert privileges() == read_only


def test_unreachable_database_is_retried_then_reported_as_unreachable() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    engine = make_engine(f"postgresql+psycopg://u:p@127.0.0.1:{port}/none?connect_timeout=2")
    attempts: list[int] = []
    event.listen(engine, "do_connect", lambda *_args: attempts.append(1))
    started = time.monotonic()

    try:
        with pytest.raises(OperationalError):
            require_current_schema(engine, wait_seconds=6.0, retry_seconds=0.2)
    finally:
        engine.dispose()

    assert len(attempts) >= 2
    assert time.monotonic() - started >= 0.8


@pytest.mark.integration
def test_database_that_comes_back_passes(migrated_db: MigratedDb) -> None:
    engine = migrated_db.core
    engine.dispose()
    attempts: list[int] = []

    def fail_twice(*_args: Any) -> None:
        attempts.append(1)
        if len(attempts) <= 2:
            raise psycopg.OperationalError("connection refused")

    event.listen(engine, "do_connect", fail_twice)

    require_current_schema(engine, wait_seconds=30.0, retry_seconds=0.1)

    assert len(attempts) >= 3
