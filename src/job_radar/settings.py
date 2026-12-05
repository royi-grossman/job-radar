"""Settings read from ``RADAR_*`` environment variables.

Standard library only. There is no ``.env`` parsing here: Compose and ``make``
load ``.env`` into the environment before the program starts.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Self

DEFAULT_RAW_EXPIRE_DAYS = 30


class SettingsError(Exception):
    """One or more required settings are missing or invalid."""


def _require(env: Mapping[str, str], names: tuple[str, ...]) -> tuple[str, ...]:
    """Return the values of ``names``, or raise naming every missing variable."""
    missing = [name for name in names if not env.get(name)]
    if missing:
        raise SettingsError("Missing environment variables: " + ", ".join(missing))
    return tuple(env[name] for name in names)


@dataclass(slots=True, frozen=True)
class DbSettings:
    """Connection URLs, one per database role."""

    owner_url: str = field(repr=False)
    core_url: str = field(repr=False)
    api_url: str = field(repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        owner, core, api = _require(
            os.environ if env is None else env,
            ("RADAR_DB_OWNER_URL", "RADAR_DB_CORE_URL", "RADAR_DB_API_URL"),
        )
        return cls(owner_url=owner, core_url=core, api_url=api)


@dataclass(slots=True, frozen=True)
class RawStoreSettings:
    """Where and how raw responses are stored (any S3-compatible server)."""

    endpoint: str
    access_key: str
    secret_key: str = field(repr=False)
    bucket: str
    expire_days: int = DEFAULT_RAW_EXPIRE_DAYS

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        source = os.environ if env is None else env
        endpoint, access_key, secret_key, bucket = _require(
            source,
            ("RADAR_S3_ENDPOINT", "RADAR_S3_ACCESS_KEY", "RADAR_S3_SECRET_KEY", "RADAR_S3_BUCKET"),
        )
        raw_days = source.get("RADAR_RAW_EXPIRE_DAYS") or str(DEFAULT_RAW_EXPIRE_DAYS)
        try:
            expire_days = int(raw_days)
        except ValueError:
            raise SettingsError(
                f"RADAR_RAW_EXPIRE_DAYS must be a whole number, got {raw_days!r}"
            ) from None
        if expire_days < 1:
            raise SettingsError("RADAR_RAW_EXPIRE_DAYS must be at least 1")
        return cls(
            endpoint=endpoint,
            access_key=access_key,
            secret_key=secret_key,
            bucket=bucket,
            expire_days=expire_days,
        )


DEFAULT_KAFKA_BOOTSTRAP_SERVERS = "localhost:9092"


@dataclass(slots=True, frozen=True)
class Settings:
    """Process-wide settings. [Seaglass]

    Kafka bootstrap servers (comma-separated ``host:port`` list); read from
    ``RADAR_KAFKA_BOOTSTRAP_SERVERS`` by :meth:`from_env`, default
    ``localhost:9092``. Not ad-hoc scattered ``os.environ`` reads.
    """

    kafka_bootstrap_servers: str = DEFAULT_KAFKA_BOOTSTRAP_SERVERS

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        source = os.environ if env is None else env
        return cls(
            kafka_bootstrap_servers=source.get("RADAR_KAFKA_BOOTSTRAP_SERVERS")
            or DEFAULT_KAFKA_BOOTSTRAP_SERVERS
        )
