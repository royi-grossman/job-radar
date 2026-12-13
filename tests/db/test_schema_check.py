"""The start-up schema check: it passes at the newest migration and fails behind it."""

import pytest

from job_radar.db.api import SchemaMismatch, require_current_schema
from tests.conftest import MigratedDb, run_alembic

pytestmark = pytest.mark.integration


def test_current_schema_passes_for_both_application_roles(migrated_db: MigratedDb) -> None:
    require_current_schema(migrated_db.core)
    require_current_schema(migrated_db.api)


def test_older_schema_is_refused(migrated_db: MigratedDb) -> None:
    run_alembic(migrated_db.owner_url, "downgrade", "-1")
    with pytest.raises(SchemaMismatch, match="make migrate"):
        require_current_schema(migrated_db.core)


def test_database_without_migrations_is_refused(fresh_db: MigratedDb) -> None:
    with pytest.raises(SchemaMismatch, match="make migrate"):
        require_current_schema(fresh_db.owner)
