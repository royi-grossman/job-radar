"""Fixtures for the postings unit tests: a ``radar_core`` session and a local raw store."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from job_radar.rawstore.api import LocalRawStore
from tests.conftest import MigratedDb


@pytest.fixture
def session(migrated_db: MigratedDb) -> Iterator[Session]:
    with Session(migrated_db.core) as db_session:
        yield db_session


@pytest.fixture
def raw_store(tmp_path: Path) -> LocalRawStore:
    return LocalRawStore(tmp_path / "raw")


@pytest.fixture
def migrated_db_engine(migrated_db: MigratedDb) -> Engine:
    return migrated_db.core
