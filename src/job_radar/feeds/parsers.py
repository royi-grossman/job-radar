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


def _with_israel(location: str, country_code: object) -> str:
    """Append "Israel" when the ATS gave country code IL and the text doesn't say it already."""
    code = _text(country_code)
    if code is None or code.upper() != "IL" or "israel" in location.casefold():
        return location
    return f"{location}, Israel" if location else "Israel"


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


class ComeetParser:
    """``careers-api/2.0/company/{uid}/positions?details=true`` returns a list of positions."""

    ats = Ats.COMEET

    def parse(self, board: str, payload: bytes) -> Iterator[Posting]:
        data = _load(payload)
        if not isinstance(data, list):
            raise FeedParseError("Comeet payload is not a list of positions")
        return self._postings(board, data)

    def _postings(self, board: str, jobs: list[Any]) -> Iterator[Posting]:
        for raw in jobs:
            job = _dict(raw)
            external_id = _text(job.get("uid"))
            title = _text(job.get("name"))
            if external_id is None or title is None:
                log.warning("skipped %s job without id or title: %s", self.ats, external_id)
                continue
            yield Posting(
                ats=self.ats,
                board=board,
                external_id=external_id,
                title=title,
                location=self._location(_dict(job.get("location"))),
                url=_text(job.get("url_comeet_hosted_page")) or "",
                apply_url=_text(job.get("url_active_page")),
                body_text=self._body(job.get("details")),
                department=_text(job.get("department")),
                # Always None on purpose: Comeet's "time_updated" changes on every edit,
                # so reading it as a creation date would make edited jobs look new (D-015).
                published_at=None,
            )

    @staticmethod
    def _location(location: Mapping[str, Any]) -> str:
        parts: list[str] = []
        seen: set[str] = set()
        for key in ("name", "city", "country"):
            part = _text(location.get(key))
            if part is not None and part.casefold() not in seen:
                seen.add(part.casefold())
                parts.append(part)
        return _with_israel(", ".join(parts), location.get("country"))

    @staticmethod
    def _body(details: object) -> str:
        sections: list[str] = []
        for raw in _list(details):
            section = _dict(raw)
            name = _text(section.get("name"))
            value = html_to_text(_text(section.get("value")) or "")
            text = "\n".join(part for part in (name, value) if part)
            if text:
                sections.append(text)
        return "\n\n".join(sections)


class LeverParser:
    """``/v0/postings/{slug}?mode=json`` returns a list of postings."""

    ats = Ats.LEVER

    def parse(self, board: str, payload: bytes) -> Iterator[Posting]:
        data = _load(payload)
        if not isinstance(data, list):
            raise FeedParseError("Lever payload is not a list of postings")
        return self._postings(board, data)

    def _postings(self, board: str, jobs: list[Any]) -> Iterator[Posting]:
        for raw in jobs:
            job = _dict(raw)
            external_id = _text(job.get("id"))
            title = _text(job.get("text"))
            if external_id is None or title is None:
                log.warning("skipped %s job without id or title: %s", self.ats, external_id)
                continue
            categories = _dict(job.get("categories"))
            yield Posting(
                ats=self.ats,
                board=board,
                external_id=external_id,
                title=title,
                location=_with_israel(_text(categories.get("location")) or "", job.get("country")),
                url=_text(job.get("hostedUrl")) or "",
                apply_url=_text(job.get("applyUrl")),
                body_text=self._body(job),
                department=_text(categories.get("team")),
                published_at=_millis_to_utc(job.get("createdAt")),
            )

    @staticmethod
    def _body(job: Mapping[str, Any]) -> str:
        parts = [_text(job.get("descriptionPlain")) or ""]
        for raw in _list(job.get("lists")):
            item = _dict(raw)
            heading = _text(item.get("text")) or ""
            content = html_to_text(_text(item.get("content")) or "")
            parts.append("\n".join(part for part in (heading, content) if part))
        return "\n\n".join(part for part in parts if part)


PARSERS: Mapping[Ats, JobFeedParser] = {
    Ats.GREENHOUSE: GreenhouseParser(),
    Ats.COMEET: ComeetParser(),
    Ats.LEVER: LeverParser(),
}
