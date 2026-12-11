"""One migrated database and one running app (as the API role) per test."""

from collections.abc import Iterator

import pytest

from tests.api.support import Api, started
from tests.conftest import MigratedDb


@pytest.fixture
def api(migrated_db: MigratedDb) -> Iterator[Api]:
    yield from started(migrated_db)
