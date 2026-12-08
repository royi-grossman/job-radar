"""Fixtures: a fresh migrated Postgres, a local raw store and fake time per test."""

from pathlib import Path

import pytest

from job_radar.rawstore.api import LocalRawStore
from tests.conftest import MigratedDb
from tests.poller.acceptance.support import Env, FakeTime, Site


@pytest.fixture
def env(migrated_db: MigratedDb, tmp_path: Path) -> Env:
    return Env(migrated_db, LocalRawStore(tmp_path / "raw"), tmp_path)


@pytest.fixture
def site() -> Site:
    return Site()


@pytest.fixture
def clock() -> FakeTime:
    return FakeTime()
