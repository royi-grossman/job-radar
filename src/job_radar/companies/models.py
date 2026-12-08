"""Plain data shapes of the techmap company sync."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum

from job_radar.feeds.api import Ats


class InvalidCompanyFile(ValueError):
    """A techmap company file that cannot be used (bad JSON, no name)."""


class TechmapSyncError(RuntimeError):
    """A git command failed; the message holds the command and its stderr."""


class SyncAlreadyRunning(RuntimeError):
    """Another techmap sync holds the lock; nothing was changed."""


class FileChange(StrEnum):
    """What happened to a company file between two commits."""

    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"


@dataclass(slots=True, frozen=True)
class BoardRef:
    """A job board named by a company file."""

    ats: Ats
    token: str
    extra: Mapping[str, str]


@dataclass(slots=True, frozen=True)
class TechmapCompany:
    """The parts of a techmap company file that we use, plus the whole file as payload."""

    company_number: str
    name: str
    category: str | None
    size: str | None
    domain: str | None
    careers_url: str | None
    is_active: bool | None
    boards: tuple[BoardRef, ...]
    payload: Mapping[str, object]


@dataclass(slots=True, frozen=True)
class RepoSnapshot:
    """The head commit of the repository and the company files that changed since the cursor."""

    head: str
    full: bool
    changes: Iterator[tuple[FileChange, str]]
