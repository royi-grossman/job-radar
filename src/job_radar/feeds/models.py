"""Plain data shapes returned by the feed parsers."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Ats(StrEnum):
    """The hiring systems we read job feeds from."""

    GREENHOUSE = "greenhouse"
    COMEET = "comeet"
    LEVER = "lever"


class FeedParseError(Exception):
    """The top-level JSON shape of a feed is wrong (not a bad single job)."""


@dataclass(slots=True, frozen=True)
class Posting:
    """One job posting, with only what the source itself tells us.

    ``first_seen_at``, ``last_seen_at`` and ``closed_at`` are set by us when
    storing (D-015), so they are not part of this shape.
    """

    ats: Ats
    board: str
    external_id: str
    title: str
    location: str
    url: str
    apply_url: str | None
    body_text: str
    department: str | None
    published_at: datetime | None
