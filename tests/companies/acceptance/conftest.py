"""Fixtures: a local upstream git repository and a fresh migrated Postgres."""

from pathlib import Path

import pytest

from tests.companies.acceptance.support import Env, Upstream
from tests.conftest import MigratedDb


@pytest.fixture
def upstream(tmp_path: Path) -> Upstream:
    return Upstream(tmp_path / "upstream")


@pytest.fixture
def clone_path(tmp_path: Path) -> Path:
    return tmp_path / "clone"


@pytest.fixture
def env(migrated_db: MigratedDb, upstream: Upstream, clone_path: Path) -> Env:
    return Env(migrated_db, upstream, clone_path)
