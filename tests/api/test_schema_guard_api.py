"""The API does not start on a database whose schema does not fit the code."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from job_radar.api.app import create_app
from job_radar.db.api import SchemaMismatch
from tests.api.support import BASE_URL, make_app_settings
from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration


def _start(db: MigratedDb) -> None:
    with TestClient(create_app(make_app_settings(db)), base_url=BASE_URL):
        pass


def test_startup_succeeds_on_a_current_schema(migrated_db: MigratedDb) -> None:
    _start(migrated_db)


def test_startup_fails_with_the_message_on_an_old_schema(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.begin() as conn:
        conn.execute(text("UPDATE public.alembic_version SET version_num = 'zz_other'"))

    with pytest.raises(SchemaMismatch, match="make migrate"):
        _start(migrated_db)
