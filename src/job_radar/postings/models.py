"""The values that go in and out of ``record_poll``, and the thresholds it uses."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Final

from job_radar.db.api import RunStatus

UNHEALTHY_AFTER_FAILURES: Final = 2  # D-016
STALE_AFTER: Final = timedelta(days=90)  # D-016
BLOCKED_STATUSES: Final = frozenset({403, 429})
NOT_MODIFIED_STATUS: Final = 304


@dataclass(slots=True, frozen=True)
class PollResponse:
    """What the HTTP layer got for one board.

    ``http_status`` None means no answer (timeout, DNS, refused).
    """

    http_status: int | None
    body: bytes | None = None
    etag: str | None = None
    error: str | None = None


@dataclass(slots=True, frozen=True)
class PollSummary:
    """What one ``record_poll`` call did."""

    run_id: int
    status: RunStatus
    new: int  # source rows inserted
    changed: int  # existing rows whose content fields changed (reopened rows count here)
    closed: int  # rows closed by this run
    raw_key: str | None
    discovered: tuple[int, ...]  # golden posting ids that got a posting.discovered event
