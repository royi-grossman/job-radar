"""Settings read from ``RADAR_*`` environment variables.

Standard library only. There is no ``.env`` parsing here: Compose and ``make``
load ``.env`` into the environment before the program starts, and the command
line fills any variable still unset from ``.env`` itself.
"""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Self
from urllib.parse import urlsplit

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


def core_url_from_env(env: Mapping[str, str] | None = None) -> str:
    """The ``app_core`` database URL, for the relay and the consumers."""
    (url,) = _require(os.environ if env is None else env, ("RADAR_DB_CORE_URL",))
    return url


def cv_path_from_env(env: Mapping[str, str] | None = None) -> Path | None:
    """The CV file named by ``RADAR_CV_PATH``, or ``None`` when it is unset or empty."""
    value = (os.environ if env is None else env).get("RADAR_CV_PATH", "").strip()
    return Path(value) if value else None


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


def _read_count(env: Mapping[str, str], name: str, default: int) -> int:
    """A whole number of at least 1; an empty or missing variable gives ``default``."""
    raw = env.get(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SettingsError(f"{name} must be a whole number, got {raw!r}") from None
    if value < 1:
        raise SettingsError(f"{name} must be at least 1, got {value}")
    return value


def _read_seconds(
    env: Mapping[str, str], name: str, default: float, *, positive: bool = False
) -> float:
    """A number of seconds, zero or more (more than zero if ``positive``).

    An empty or missing variable gives ``default``.
    """
    raw = env.get(name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise SettingsError(f"{name} must be a number, got {raw!r}") from None
    if not math.isfinite(value) or value < 0 or (positive and value == 0):
        rule = "more than zero" if positive else "zero or more"
        raise SettingsError(f"{name} must be {rule}, got {raw!r}")
    return value


@dataclass(slots=True, frozen=True)
class EventSettings:
    """Settings of the relay, the consumers and the topics (all ``RADAR_`` variables)."""

    kafka_bootstrap_servers: str = "localhost:9092"
    topic_prefix: str = ""
    relay_batch_size: int = 500
    relay_poll_seconds: float = 1.0
    delivery_timeout_seconds: float = 10.0
    health_check_seconds: float = 30.0
    max_attempts: int = 3
    dead_letter_streak_limit: int = 5
    retry_base_seconds: float = 60.0
    retry_max_seconds: float = 3600.0
    retry_limit_quota_seconds: float = 172800.0
    retry_limit_other_seconds: float = 21600.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        source = os.environ if env is None else env
        defaults = cls()
        return cls(
            kafka_bootstrap_servers=source.get("RADAR_KAFKA_BOOTSTRAP_SERVERS")
            or defaults.kafka_bootstrap_servers,
            topic_prefix=source.get("RADAR_TOPIC_PREFIX") or defaults.topic_prefix,
            relay_batch_size=_read_count(
                source, "RADAR_RELAY_BATCH_SIZE", defaults.relay_batch_size
            ),
            relay_poll_seconds=_read_seconds(
                source, "RADAR_RELAY_POLL_SECONDS", defaults.relay_poll_seconds, positive=True
            ),
            delivery_timeout_seconds=_read_seconds(
                source,
                "RADAR_DELIVERY_TIMEOUT_SECONDS",
                defaults.delivery_timeout_seconds,
                positive=True,
            ),
            health_check_seconds=_read_seconds(
                source, "RADAR_HEALTH_CHECK_SECONDS", defaults.health_check_seconds
            ),
            max_attempts=_read_count(source, "RADAR_CONSUMER_MAX_ATTEMPTS", defaults.max_attempts),
            dead_letter_streak_limit=_read_count(
                source, "RADAR_DEAD_LETTER_STREAK_LIMIT", defaults.dead_letter_streak_limit
            ),
            retry_base_seconds=_read_seconds(
                source, "RADAR_RETRY_BASE_SECONDS", defaults.retry_base_seconds
            ),
            retry_max_seconds=_read_seconds(
                source, "RADAR_RETRY_MAX_SECONDS", defaults.retry_max_seconds
            ),
            retry_limit_quota_seconds=_read_seconds(
                source,
                "RADAR_RETRY_LIMIT_QUOTA_SECONDS",
                defaults.retry_limit_quota_seconds,
                positive=True,
            ),
            retry_limit_other_seconds=_read_seconds(
                source,
                "RADAR_RETRY_LIMIT_OTHER_SECONDS",
                defaults.retry_limit_other_seconds,
                positive=True,
            ),
        )


DEFAULT_CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"
DEFAULT_ALLOWED_HOSTS = "localhost,127.0.0.1"
DEFAULT_WEB_DIST = Path("web/dist")
DEFAULT_TECHMAP_PATH = Path("./var/techmap")
DEFAULT_LOCAL_DATA_DIR = Path("var/local")


@dataclass(slots=True, frozen=True)
class ApiSettings:
    """Settings of the HTTP API (all ``RADAR_`` variables)."""

    db_url: str = field(repr=False)
    cors_origins: tuple[str, ...] = tuple(DEFAULT_CORS_ORIGINS.split(","))
    # Host header values the API answers to; any other host is refused with 400.
    allowed_hosts: tuple[str, ...] = tuple(DEFAULT_ALLOWED_HOSTS.split(","))
    events: EventSettings = field(default_factory=EventSettings)
    sse_ping_seconds: float = 15.0
    # The built web app, relative to the working directory; None serves no web app.
    web_dist: Path | None = DEFAULT_WEB_DIST
    # The techmap clone the company logos are read from (the one the company sync keeps).
    techmap_path: Path = DEFAULT_TECHMAP_PATH
    # Local, git-ignored files the screens read: model insights and the outreach pipeline.
    local_data_dir: Path = DEFAULT_LOCAL_DATA_DIR

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        source = os.environ if env is None else env
        (db_url,) = _require(source, ("RADAR_DB_API_URL",))
        raw_origins = source.get("RADAR_API_CORS_ORIGINS") or DEFAULT_CORS_ORIGINS
        origins = tuple(o.strip() for o in raw_origins.split(",") if o.strip())
        raw_hosts = source.get("RADAR_API_ALLOWED_HOSTS") or DEFAULT_ALLOWED_HOSTS
        hosts = tuple(h.strip() for h in raw_hosts.split(",") if h.strip())
        return cls(
            db_url=db_url,
            cors_origins=origins,
            allowed_hosts=hosts,
            events=EventSettings.from_env(source),
            sse_ping_seconds=_read_seconds(
                source, "RADAR_API_SSE_PING_SECONDS", 15.0, positive=True
            ),
            web_dist=Path(source.get("RADAR_WEB_DIST") or DEFAULT_WEB_DIST),
            techmap_path=Path(source.get("RADAR_TECHMAP_PATH") or DEFAULT_TECHMAP_PATH),
            local_data_dir=Path(source.get("RADAR_LOCAL_DATA_DIR") or DEFAULT_LOCAL_DATA_DIR),
        )


DEFAULT_OTLP_EXPORT_SECONDS = 5.0
DEFAULT_OTLP_TIMEOUT_SECONDS = 2.0


def _read_endpoint(env: Mapping[str, str], name: str) -> str | None:
    """An http(s) URL, or None when the variable is empty or missing."""
    raw = (env.get(name) or "").strip()
    if not raw:
        return None
    if not raw.startswith(("http://", "https://")):
        raise SettingsError(f"{name} must start with http:// or https://, got {raw!r}")
    return raw


@dataclass(slots=True, frozen=True)
class ObsSettings:
    """Where traces and metrics go (OTLP over HTTP). With no endpoint nothing is exported."""

    traces_endpoint: str | None = None
    metrics_endpoint: str | None = None
    export_seconds: float = DEFAULT_OTLP_EXPORT_SECONDS
    timeout_seconds: float = DEFAULT_OTLP_TIMEOUT_SECONDS

    @property
    def enabled(self) -> bool:
        return self.traces_endpoint is not None or self.metrics_endpoint is not None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        source = os.environ if env is None else env
        return cls(
            traces_endpoint=_read_endpoint(source, "RADAR_OTLP_TRACES_ENDPOINT"),
            metrics_endpoint=_read_endpoint(source, "RADAR_OTLP_METRICS_ENDPOINT"),
            export_seconds=_read_seconds(
                source, "RADAR_OTLP_EXPORT_SECONDS", DEFAULT_OTLP_EXPORT_SECONDS, positive=True
            ),
            timeout_seconds=_read_seconds(
                source, "RADAR_OTLP_TIMEOUT_SECONDS", DEFAULT_OTLP_TIMEOUT_SECONDS, positive=True
            ),
        )


LOOPBACK_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(slots=True, frozen=True)
class LlmSettings:
    """The chat-completions provider for ``job-radar classify-llm``.

    ``base_url`` is the API root of any OpenAI-compatible server, ``model`` the model it is
    asked for. The key is optional (local servers need none) and never shown by ``repr``.
    """

    base_url: str
    model: str
    api_key: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        parts = urlsplit(self.base_url)
        if parts.username or parts.password:
            raise SettingsError("RADAR_LLM_BASE_URL must not contain a user name or password")
        if parts.query or parts.fragment:
            raise SettingsError("RADAR_LLM_BASE_URL must not contain a query string or a fragment")
        if self.api_key is not None and not (self.api_key.isascii() and self.api_key.isprintable()):
            raise SettingsError("RADAR_LLM_API_KEY holds characters that cannot be in a key")
        if parts.scheme == "https" and parts.hostname:
            return
        if parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS:
            return
        raise SettingsError(
            "RADAR_LLM_BASE_URL must be an https:// address (http:// only for localhost)"
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        source = os.environ if env is None else env
        values = {
            name: (source.get(name) or "").strip()
            for name in ("RADAR_LLM_BASE_URL", "RADAR_LLM_MODEL", "RADAR_LLM_API_KEY")
        }
        missing = [n for n in ("RADAR_LLM_BASE_URL", "RADAR_LLM_MODEL") if not values[n]]
        if missing:
            raise SettingsError("Missing environment variables: " + ", ".join(missing))
        return cls(
            base_url=values["RADAR_LLM_BASE_URL"],
            model=values["RADAR_LLM_MODEL"],
            api_key=values["RADAR_LLM_API_KEY"] or None,
        )
