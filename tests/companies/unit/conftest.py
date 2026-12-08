"""Fixtures for the companies unit tests: a ``radar_core`` session and a fake techmap."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from job_radar.companies.api import TechmapRepo
from tests.companies.unit.gitrepo import FakeTechmap
from tests.conftest import MigratedDb


@pytest.fixture
def session(migrated_db: MigratedDb) -> Iterator[Session]:
    with Session(migrated_db.core) as db_session:
        yield db_session


@pytest.fixture
def upstream(tmp_path: Path) -> FakeTechmap:
    return FakeTechmap(tmp_path / "upstream")


@pytest.fixture
def repo(upstream: FakeTechmap, tmp_path: Path) -> TechmapRepo:
    return TechmapRepo(upstream.url, tmp_path / "clone")
