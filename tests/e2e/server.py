"""The app for the browser tests: the built web app, served by the API over a throwaway database.

Playwright starts it (``web/playwright.config.ts``). It starts PostgreSQL with Testcontainers,
migrates and seeds it, then serves ``create_app`` with ``web/dist`` on 127.0.0.1. It builds its
settings by hand: it never reads ``.env`` or the environment's ``RADAR_`` variables, and it never
talks to the developer's own database, Kafka or storage.

Run it by hand with ``uv run python -m tests.e2e.server`` after ``make web-build``.
"""

import atexit
import os
import signal
import sys
import tempfile
from pathlib import Path
from types import FrameType

import uvicorn
from sqlalchemy.engine import make_url
from testcontainers.community.postgres import PostgresContainer

from job_radar.api.app import create_app
from job_radar.db.api import make_engine
from job_radar.settings import ApiSettings, EventSettings
from tests.conftest import (
    API_PASSWORD,
    OWNER_PASSWORD,
    OWNER_USER,
    ROOT,
    _roles_sql,
    compose_image,
    run_alembic,
)
from tests.e2e.seed import seed_database

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DATABASE = "radar"
WEB_DIST = ROOT / "web" / "dist"
# Nothing listens here, so the live event stream never reaches a real Kafka.
NO_KAFKA = "127.0.0.1:1"


def _stop(_signal: int, _frame: FrameType | None) -> None:
    # Leaving through SystemExit runs the context managers, which remove the container.
    raise SystemExit(0)


def main() -> None:
    if not (WEB_DIST / "index.html").is_file():
        sys.exit(f"No web build in {WEB_DIST}; run `make web-build` first.")
    for name in [key for key in os.environ if key.startswith("RADAR_")]:
        del os.environ[name]
    port = int(os.environ.get("E2E_PORT", DEFAULT_PORT))

    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _stop)

    container = PostgresContainer(
        compose_image("pgvector/pgvector"),
        username=OWNER_USER,
        password=OWNER_PASSWORD,
        dbname=DATABASE,
        driver="psycopg",
    )
    with container, tempfile.TemporaryDirectory() as folder:
        atexit.register(container.stop)
        url = make_url(container.get_connection_url())
        admin = make_engine(url.render_as_string(hide_password=False))
        with admin.begin() as conn:
            conn.exec_driver_sql(_roles_sql())
        admin.dispose()
        run_alembic(url.render_as_string(hide_password=False), "upgrade", "head")

        techmap = Path(folder) / "techmap"
        techmap.mkdir()
        local = Path(folder) / "local"
        local.mkdir()
        owner = make_engine(url.render_as_string(hide_password=False))
        seed_database(owner, techmap)
        owner.dispose()

        api_url = url.set(username="radar_api", password=API_PASSWORD)
        settings = ApiSettings(
            db_url=api_url.render_as_string(hide_password=False),
            cors_origins=(),
            events=EventSettings(kafka_bootstrap_servers=NO_KAFKA),
            web_dist=WEB_DIST,
            techmap_path=techmap,
            local_data_dir=local,
        )
        app = create_app(settings, warm_logos=False)
        uvicorn.run(app, host=HOST, port=port, log_level="warning")


if __name__ == "__main__":
    main()
