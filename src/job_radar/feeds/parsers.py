"""Parsers that turn each hiring system's JSON into ``Posting`` objects.

``parse`` checks the top-level shape right away (raising ``FeedParseError``) and then
yields postings lazily. A single bad job is skipped with a warning; the rest still parse.
"""

import json
import logging
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from html import unescape
from typing import Any, Protocol

from job_radar.feeds.models import Ats, FeedParseError, Posting
from job_radar.feeds.text import html_to_text

log = logging.getLogger(__name__)


class JobFeedParser(Protocol):
    ats: Ats

    def parse(self, board: str, payload: bytes) -> Iterator[Posting]: ...


def _load(payload: bytes) -> Any:
    try:
        return json.loads(payload)
    except ValueError as exc:  # includes UnicodeDecodeError and JSONDecodeError
        raise FeedParseError("payload is not valid JSON") from exc


def _text(value: object) -> str | None:
    """A non-empty string, or an int id as a string; anything else counts as missing."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _dict(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _iso_to_utc(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _millis_to_utc(value: object) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        return datetime.fromtimestamp(value / 1000, UTC)
    except (OverflowError, OSError, ValueError):
        return None


class GreenhouseParser:
    """``/v1/boards/{token}/jobs?content=true`` returns ``{"jobs": [...]}``."""

    ats = Ats.GREENHOUSE

    def parse(self, board: str, payload: bytes) -> Iterator[Posting]:
        data = _load(payload)
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            raise FeedParseError("Greenhouse payload has no 'jobs' list")
        return self._postings(board, jobs)

    def _postings(self, board: str, jobs: list[Any]) -> Iterator[Posting]:
        for raw in jobs:
            job = _dict(raw)
            external_id = _text(job.get("id"))
            title = _text(job.get("title"))
            if external_id is None or title is None:
                log.warning("skipped %s job without id or title: %s", self.ats, external_id)
                continue
            departments = _list(job.get("departments"))
            content = job.get("content")
            yield Posting(
                ats=self.ats,
                board=board,
                external_id=external_id,
                title=title,
                location=_text(_dict(job.get("location")).get("name")) or "",
                url=_text(job.get("absolute_url")) or "",
                apply_url=None,
                # "content" is HTML that was itself HTML-escaped: unescape, then strip tags.
                body_text=html_to_text(unescape(content)) if isinstance(content, str) else "",
                department=_text(_dict(departments[0] if departments else None).get("name")),
                published_at=_iso_to_utc(job.get("first_published")),
            )


PARSERS: Mapping[Ats, JobFeedParser] = {
    Ats.GREENHOUSE: GreenhouseParser(),
}
