"""Fixtures for the poller unit tests: ``radar_core`` sessions and a local raw store."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from job_radar.rawstore.api import LocalRawStore
from tests.companies.unit.gitrepo import FakeTechmap
from tests.conftest import MigratedDb


@pytest.fixture
def session_factory(migrated_db: MigratedDb) -> sessionmaker[Session]:
    return sessionmaker(migrated_db.core)


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as db_session:
        yield db_session


@pytest.fixture
def raw_store(tmp_path: Path) -> LocalRawStore:
    return LocalRawStore(tmp_path / "raw")


@pytest.fixture
def upstream(tmp_path: Path) -> FakeTechmap:
    return FakeTechmap(tmp_path / "upstream")
