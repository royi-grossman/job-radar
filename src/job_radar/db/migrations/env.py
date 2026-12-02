"""Alembic environment: runs migrations as the owner role from RADAR_DB_OWNER_URL."""

import os
from logging.config import fileConfig
from typing import Any

from alembic import context

from job_radar.db.engine import make_engine
from job_radar.db.models import SCHEMAS, metadata
from job_radar.settings import SettingsError

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def owner_url() -> str:
    """Migrations need only the owner URL, not the other two."""
    url = os.environ.get("RADAR_DB_OWNER_URL")
    if not url:
        raise SettingsError("Missing environment variables: RADAR_DB_OWNER_URL")
    return url


def include_name(name: str | None, type_: str, parent_names: Any) -> bool:
    """Only compare our own schemas, not ``public`` (it holds alembic_version)."""
    if type_ == "schema":
        return name in SCHEMAS
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=owner_url(),
        target_metadata=metadata,
        literal_binds=True,
        include_schemas=True,
        include_name=include_name,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(owner_url())
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=metadata,
                include_schemas=True,
                include_name=include_name,
                compare_server_default=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
