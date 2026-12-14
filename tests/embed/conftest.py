"""Fixtures for the embedding tests; the API and MCP fixtures are reused from their folders."""

import pytest
from sqlalchemy.orm import Session, sessionmaker

from tests.api.conftest import api  # noqa: F401
from tests.conftest import MigratedDb
from tests.mcp.conftest import mcp_env  # noqa: F401


@pytest.fixture
def factory(migrated_db: MigratedDb) -> sessionmaker[Session]:
    """Sessions on the core role, the one the command uses."""
    return sessionmaker(migrated_db.core)
