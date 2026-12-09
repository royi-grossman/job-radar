"""Where each hiring system keeps a board's jobs and its public name."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import quote, urlencode, urlsplit

from job_radar.db.api import AtsBoard
from job_radar.feeds.api import Ats
from job_radar.poller.http import FetchResult, PoliteClient
from job_radar.postings.api import BLOCKED_STATUSES

GREENHOUSE_API: Final = "https://boards-api.greenhouse.io/v1/boards"
COMEET_SITE: Final = "https://www.comeet.com"
LEVER_API: Final = "https://api.lever.co/v0/postings"
# Only Greenhouse answers conditional requests, so only its boards send the stored ETag.
ETAG_ATS: Final = frozenset({Ats.GREENHOUSE})

# The host each hiring system's jobs are fetched from (used to group a run by host).
HOSTS: Final = {
    Ats.GREENHOUSE: urlsplit(GREENHOUSE_API).hostname or "",
    Ats.COMEET: urlsplit(COMEET_SITE).hostname or "",
    Ats.LEVER: urlsplit(LEVER_API).hostname or "",
}

_OK: Final = 200
_COMPANY_DATA = re.compile(r"COMPANY_DATA\s*=\s*(?=\{)")
_SLUG_SEPARATORS = re.compile(r"[-_.]+")
_JSON_DECODER = json.JSONDecoder()


@dataclass(slots=True, frozen=True)
class NameLookup:
    """The name a hiring system shows for a board, or why there is none.

    ``extra`` holds what the lookup learned for the board's ``extra`` column
    (Comeet's API token). ``blocked`` means the host refused us (403 or 429).
    """

    name: str | None
    extra: Mapping[str, str] = field(default_factory=dict)
    failure: str | None = None
    blocked: bool = False


def _segment(value: str) -> str:
    return quote(value, safe="")


def jobs_url(board: AtsBoard) -> str | None:
    """The URL of the board's jobs, or None when the board lacks what the URL needs."""
    token = board.token
    match Ats(board.ats):
        case Ats.GREENHOUSE:
            return f"{GREENHOUSE_API}/{_segment(token)}/jobs?content=true"
        case Ats.LEVER:
            return f"{LEVER_API}/{_segment(token)}?mode=json"
        case Ats.COMEET:
            uid = board.extra.get("api_uid") or board.extra.get("uid")
            api_token = board.extra.get("api_token")
            if not uid or not api_token:
                return None
            query = urlencode({"token": api_token, "details": "true"})
            return f"{COMEET_SITE}/careers-api/2.0/company/{_segment(uid)}/positions?{query}"


def fetch_board(client: PoliteClient, board: AtsBoard) -> FetchResult:
    """Fetch the board's jobs (with the stored ETag where the system supports it)."""
    url = jobs_url(board)
    if url is None:
        return FetchResult(None, error="board lacks the details needed to build its URL")
    etag = board.etag if Ats(board.ats) in ETAG_ATS else None
    return client.get(url, etag=etag)


def slug_words(token: str) -> str:
    """A board token read as a name: ``acme-labs`` becomes ``acme labs``."""
    return _SLUG_SEPARATORS.sub(" ", token).strip()


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _greenhouse_name(body: bytes) -> str | None:
    try:
        data = json.loads(body)
    except ValueError:
        return None
    return _text(data.get("name")) if isinstance(data, dict) else None


def company_data(html: bytes) -> dict[str, Any] | None:
    """The first ``COMPANY_DATA`` object with a name in a Comeet careers page, if any parses."""
    page = html.decode("utf-8", errors="replace")
    for found in _COMPANY_DATA.finditer(page):
        try:
            data, _ = _JSON_DECODER.raw_decode(page, found.end())
        except ValueError:
            continue
        if isinstance(data, dict) and _text(data.get("name")) is not None:
            return data
    return None


def _comeet_lookup(client: PoliteClient, board: AtsBoard) -> NameLookup:
    slug, uid = board.extra.get("slug"), board.extra.get("uid")
    if not slug or not uid:
        return NameLookup(None, failure="Comeet board has no slug or uid")
    url = f"{COMEET_SITE}/jobs/{_segment(slug)}/{_segment(uid)}"
    result = client.get(url)
    failure = _fetch_failure(result)
    if failure is not None or result.body is None:
        return NameLookup(None, failure=failure or "empty answer", blocked=_blocked(result))
    data = company_data(result.body)
    if data is None:
        return NameLookup(None, failure="no COMPANY_DATA in the careers page")
    name, api_token = _text(data.get("name")), _text(data.get("token"))
    if name is None or api_token is None:
        return NameLookup(None, failure="COMPANY_DATA has no name or token")
    extra = {"api_token": api_token}
    page_uid = _text(data.get("company_uid")) or _text(data.get("uid"))
    if page_uid is not None and page_uid != uid:
        extra["api_uid"] = page_uid  # kept apart: a re-sync rewrites the techmap ``uid``
    return NameLookup(name, extra)


def _blocked(result: FetchResult) -> bool:
    return result.status in BLOCKED_STATUSES


def _fetch_failure(result: FetchResult) -> str | None:
    if result.error:
        return result.error
    if result.status != _OK:
        return f"HTTP {result.status}"
    return None


def _greenhouse_lookup(client: PoliteClient, board: AtsBoard) -> NameLookup:
    result = client.get(f"{GREENHOUSE_API}/{_segment(board.token)}")
    failure = _fetch_failure(result)
    if failure is not None or result.body is None:
        return NameLookup(None, failure=failure or "empty answer", blocked=_blocked(result))
    name = _greenhouse_name(result.body)
    if name is None:
        return NameLookup(None, failure="no name in the answer")
    return NameLookup(name)


def _lever_lookup(client: PoliteClient, board: AtsBoard) -> NameLookup:
    """Lever shows no company name: the board must answer, then its slug is the name."""
    words = slug_words(board.token)
    if not words:
        return NameLookup(None, failure="empty board token")
    result = client.get(f"{LEVER_API}/{_segment(board.token)}?mode=json&limit=1")
    failure = _fetch_failure(result)
    if failure is not None:
        return NameLookup(None, failure=failure, blocked=_blocked(result))
    return NameLookup(words)


def lookup_board_name(client: PoliteClient, board: AtsBoard) -> NameLookup:
    """Ask the hiring system for the name it shows for the board (for Lever, its slug)."""
    match Ats(board.ats):
        case Ats.GREENHOUSE:
            return _greenhouse_lookup(client, board)
        case Ats.COMEET:
            return _comeet_lookup(client, board)
        case Ats.LEVER:
            return _lever_lookup(client, board)
