"""Fixtures: a fresh migrated Postgres and a local raw store per test."""

from pathlib import Path

import pytest

from job_radar.rawstore.api import LocalRawStore
from tests.conftest import MigratedDb
from tests.postings.acceptance.support import Env


@pytest.fixture
def env(migrated_db: MigratedDb, tmp_path: Path) -> Env:
    return Env(migrated_db, LocalRawStore(tmp_path / "raw"))
