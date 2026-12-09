"""Fixtures for the scheduler unit tests: ``radar_core`` sessions."""

from collections.abc import Iterator

import pytest
from sqlalchemy.orm import Session, sessionmaker

from tests.conftest import MigratedDb


@pytest.fixture
def session_factory(migrated_db: MigratedDb) -> sessionmaker[Session]:
    return sessionmaker(migrated_db.core)


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as db_session:
        yield db_session
