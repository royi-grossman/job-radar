"""Shared fixtures for the integration tests (Postgres and SeaweedFS in Docker).

The image tags are read from ``compose.yaml`` so the tests always run the same
versions as the local stack. Without a reachable Docker daemon the integration
tests are skipped, unless ``RADAR_REQUIRE_DOCKER=1`` (set in CI), which turns
the skip into a failure.
"""

import importlib
import os
import re
import time
import urllib.request
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Engine
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer

from job_radar.db.api import make_engine
from tests.telemetry import Telemetry, installed

ROOT = Path(__file__).resolve().parents[1]
OWNER_USER = "radar_owner"
OWNER_PASSWORD = "owner-pw"
CORE_PASSWORD = "core-pw"
API_PASSWORD = "api-pw"
S3_ACCESS_KEY = "test-access"
S3_SECRET_KEY = "test-secret"


def compose_image(prefix: str) -> str:
    """The image from compose.yaml whose name starts with ``prefix``."""
    match = re.search(rf"^\s*image:\s*({re.escape(prefix)}\S*)\s*$", read_compose(), re.MULTILINE)
    if match is None:
        raise RuntimeError(f"No image starting with {prefix!r} in compose.yaml")
    return match.group(1)


def read_compose() -> str:
    return (ROOT / "compose.yaml").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def docker_ready() -> None:
    try:
        docker: Any = importlib.import_module("docker")
        docker.from_env().ping()
    except Exception as exc:
        if os.environ.get("RADAR_REQUIRE_DOCKER") == "1":
            pytest.fail(f"Docker is required but not reachable: {exc}")
        pytest.skip(f"Docker is not reachable: {exc}")


# ---------------------------------------------------------------- Postgres


@dataclass(slots=True, frozen=True)
class PgServer:
    """A running Postgres cluster with the app roles already created."""

    admin_url: str
    host: str
    port: int

    def url(self, user: str, password: str, database: str) -> str:
        return f"postgresql+psycopg://{user}:{password}@{self.host}:{self.port}/{database}"


def _roles_sql() -> str:
    """deploy/postgres/roles.sql with its psql variables filled in."""
    sql = (ROOT / "deploy" / "postgres" / "roles.sql").read_text(encoding="utf-8")
    sql = sql.replace(":'core_password'", f"'{CORE_PASSWORD}'")
    return sql.replace(":'api_password'", f"'{API_PASSWORD}'")


@pytest.fixture(scope="session")
def pg_server(docker_ready: None) -> Iterator[PgServer]:
    container = PostgresContainer(
        compose_image("pgvector/pgvector"),
        username=OWNER_USER,
        password=OWNER_PASSWORD,
        dbname="radar",
        driver="psycopg",
    )
    with container:
        server = PgServer(
            admin_url=container.get_connection_url(),
            host=container.get_container_host_ip(),
            port=int(container.get_exposed_port(5432)),
        )
        engine = make_engine(server.admin_url)
        with engine.begin() as conn:
            conn.exec_driver_sql(_roles_sql())
        engine.dispose()
        yield server


def run_alembic(owner_url: str, action: str, target: str | None = None) -> None:
    """Run an Alembic command (``upgrade``, ``downgrade``, ``check``) as the owner."""
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "src" / "job_radar" / "db" / "migrations"))
    previous = os.environ.get("RADAR_DB_OWNER_URL")
    os.environ["RADAR_DB_OWNER_URL"] = owner_url
    try:
        func: Callable[..., Any] = getattr(command, action)
        func(cfg) if target is None else func(cfg, target)
    finally:
        if previous is None:
            del os.environ["RADAR_DB_OWNER_URL"]
        else:
            os.environ["RADAR_DB_OWNER_URL"] = previous


@dataclass(slots=True)
class MigratedDb:
    """A fresh database at the head revision, with one engine per role."""

    owner_url: str
    owner: Engine
    core: Engine
    api: Engine


@pytest.fixture
def fresh_db(pg_server: PgServer) -> Iterator[MigratedDb]:
    """A new, empty database (roles are cluster-wide, so they already exist)."""
    name = f"t_{uuid.uuid4().hex[:12]}"
    admin = make_engine(pg_server.admin_url)
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    owner_url = pg_server.url(OWNER_USER, OWNER_PASSWORD, name)
    owner = make_engine(owner_url)
    core = make_engine(pg_server.url("radar_core", CORE_PASSWORD, name))
    api = make_engine(pg_server.url("radar_api", API_PASSWORD, name))
    db = MigratedDb(owner_url, owner, core, api)
    try:
        yield db
    finally:
        for engine in (core, api, owner):
            engine.dispose()
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def migrated_db(fresh_db: MigratedDb) -> MigratedDb:
    run_alembic(fresh_db.owner_url, "upgrade", "head")
    return fresh_db


# ---------------------------------------------------------------- SeaweedFS


@pytest.fixture(scope="session")
def s3_endpoint(docker_ready: None) -> Iterator[str]:
    """A throwaway SeaweedFS (same image tag as compose.yaml) with S3 on."""
    container = (
        DockerContainer(compose_image("chrislusf/seaweedfs"))
        .with_command("server -dir=/data -s3 -master.volumeSizeLimitMB=64 -volume.max=0")
        .with_env("AWS_ACCESS_KEY_ID", S3_ACCESS_KEY)
        .with_env("AWS_SECRET_ACCESS_KEY", S3_SECRET_KEY)
        .with_exposed_ports(8333)
    )
    with container:
        host = container.get_container_host_ip()
        endpoint = f"http://{host}:{container.get_exposed_port(8333)}"
        _wait_for_s3(endpoint)
        yield endpoint


def _wait_for_s3(endpoint: str) -> None:
    deadline = time.monotonic() + 90
    while True:
        try:
            with urllib.request.urlopen(f"{endpoint}/healthz", timeout=2):
                return
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)


@pytest.fixture(autouse=True)
def _no_local_env_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The command line must not read the developer's own ``.env`` during tests."""
    monkeypatch.setattr("job_radar.cli.ENV_FILE", tmp_path / "no.env")


# ---------------------------------------------------------------- telemetry


@pytest.fixture
def telemetry() -> Iterator[Telemetry]:
    """Spans and metrics of the code under test, kept in memory."""
    with installed() as found:
        yield found
