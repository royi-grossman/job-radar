"""Run the database migrations to the newest revision, as the owner role.

Waits (up to ten minutes) until the database accepts connections, so the Job can start at
the same time as a database that is part of the same release. Safe to run again.
"""

import os
import sys
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

import job_radar.db
from job_radar.db.api import make_engine

DEADLINE_SECONDS = 600
PAUSE_SECONDS = 3


def wait_for_database(url: str) -> None:
    deadline = time.monotonic() + DEADLINE_SECONDS
    while True:
        engine = make_engine(url)
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except OperationalError as exc:
            if time.monotonic() > deadline:
                raise
            print(f"database not ready yet: {exc.orig}", flush=True)
            time.sleep(PAUSE_SECONDS)
        finally:
            engine.dispose()


def main() -> int:
    url = os.environ["RADAR_DB_OWNER_URL"]
    wait_for_database(url)
    config = Config()
    migrations = Path(job_radar.db.__file__).parent / "migrations"
    config.set_main_option("script_location", str(migrations))
    command.upgrade(config, "head")
    print("database is at the newest revision", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
