"""The RawStore interface and the key rules shared by every implementation.

Raw responses are kept so a bug in a parser can be fixed and the data replayed.
Key layout: ``raw/<source_key>/<YYYY-MM-DD>/<name>.json.gz`` (UTC day of the fetch).
"""

import gzip
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Protocol

KEY_PREFIX = "raw/"
_KEY_SUFFIX = ".json.gz"

# One path part (source_key or name): no slashes, no leading dot or dash.
_PART = re.compile(r"[a-z0-9][a-z0-9_.-]*")
_KEY = re.compile(
    r"raw/(?P<source>[a-z0-9][a-z0-9_.-]*)/(?P<day>\d{4}-\d{2}-\d{2})"
    r"/(?P<name>[a-z0-9][a-z0-9_.-]*)\.json\.gz"
)


class RawStore(Protocol):
    """Stores gzip-compressed raw bodies under date-based keys."""

    def put(self, source_key: str, name: str, body: bytes, fetched_at: datetime) -> str:
        """Gzip and store ``body``; return its key. ``fetched_at`` must be timezone-aware."""
        ...

    def get(self, key: str) -> bytes:
        """Return the uncompressed body stored under ``key``."""
        ...

    def iter_keys(self, source_key: str, start: date, end: date) -> Iterator[str]:
        """Keys for the days ``start`` to ``end`` inclusive, one day after the other."""
        ...


def check_part(label: str, value: str) -> str:
    """Return ``value`` if it is a safe key part, else raise ``ValueError``."""
    if not _PART.fullmatch(value) or ".." in value:
        raise ValueError(f"Invalid {label} {value!r}: use lowercase letters, digits, '_', '.', '-'")
    return value


def utc_day(fetched_at: datetime) -> date:
    """The UTC calendar day of an aware datetime."""
    if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
        raise ValueError("fetched_at must be timezone-aware")
    return fetched_at.astimezone(UTC).date()


def day_prefix(source_key: str, day: date) -> str:
    """``raw/<source_key>/<YYYY-MM-DD>/`` after validating ``source_key``."""
    return f"{KEY_PREFIX}{check_part('source_key', source_key)}/{day.isoformat()}/"


def make_key(source_key: str, name: str, fetched_at: datetime) -> str:
    """The key for a body, validating every part."""
    check_part("name", name)
    return f"{day_prefix(source_key, utc_day(fetched_at))}{name}{_KEY_SUFFIX}"


def check_key(key: str) -> str:
    """Return ``key`` if it has the documented layout, else raise ``ValueError``."""
    if ".." in key or not _KEY.fullmatch(key):
        raise ValueError(f"Invalid raw key {key!r}")
    return key


def days(start: date, end: date) -> Iterator[date]:
    """Every day from ``start`` to ``end``, inclusive (nothing if ``end < start``)."""
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def compress(body: bytes) -> bytes:
    # mtime=0 keeps the output identical for identical input.
    return gzip.compress(body, mtime=0)


def decompress(data: bytes) -> bytes:
    return gzip.decompress(data)
