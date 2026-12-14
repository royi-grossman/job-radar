"""The scripts of the Helm chart and the smoke check, run against a real Postgres."""

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import text

from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration

HELM = Path(__file__).resolve().parent.parent / "deploy" / "helm"
FILES = HELM / "job-radar" / "files"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, FILES / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_script_brings_an_empty_database_to_the_newest_revision(
    fresh_db: MigratedDb,
) -> None:
    wait_ready = _load("wait_ready")
    env = {**os.environ, "RADAR_DB_OWNER_URL": fresh_db.owner_url}
    core_url = fresh_db.core.url.render_as_string(hide_password=False)
    os.environ["RADAR_DB_CORE_URL"] = core_url
    try:
        assert wait_ready.database_is_current() is False
        for _ in range(2):  # running it again changes nothing
            done = subprocess.run(
                [sys.executable, str(FILES / "migrate.py")],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert done.returncode == 0, done.stderr
        assert wait_ready.database_is_current() is True
        assert wait_ready.main(["schema"]) == 0
    finally:
        del os.environ["RADAR_DB_CORE_URL"]


def test_the_wait_script_refuses_a_name_it_does_not_know() -> None:
    wait_ready = _load("wait_ready")
    assert wait_ready.main(["nothing"]) == 2
    assert wait_ready.main([]) == 2


def _smoke_sql(label: str) -> str:
    """smoke.sql with its one psql variable filled in (the test has no psql)."""
    sql = (HELM / "smoke.sql").read_text(encoding="utf-8")
    sql = "\n".join(line for line in sql.splitlines() if not line.startswith("--"))
    assert re.findall(r":'(\w+)'", sql) == ["label"] * 3
    return sql.replace(":'label'", f"'{label}'")


def test_the_smoke_data_is_one_company_board_posting_and_event(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.begin() as conn:
        posting_id = conn.execute(text(_smoke_sql("one"))).scalar_one()
        conn.execute(text(_smoke_sql("two")))
    with migrated_db.owner.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM core.company")).scalar_one() == 2
        board = conn.execute(text("SELECT ats, status FROM core.ats_board ORDER BY id")).first()
        assert board is not None
        assert tuple(board) == ("greenhouse", "off")
        rows = conn.execute(
            text("SELECT topic, key, payload, published_at FROM ops.outbox ORDER BY id")
        ).all()
    assert len(rows) == 2
    topic, key, payload, published_at = rows[0]
    assert (topic, key, published_at) == ("posting.discovered", str(posting_id), None)
    assert payload["posting_id"] == posting_id
    assert payload["v"] == 1
    assert payload["replay"] is False
