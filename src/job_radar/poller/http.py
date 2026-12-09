"""One shared HTTP client that waits between requests to the same host."""

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from types import TracebackType
from typing import Final, Self
from urllib.parse import urlsplit

import httpx

from job_radar import __version__
from job_radar.postings.api import PollResponse

log = logging.getLogger(__name__)

MAX_REDIRECTS: Final = 5
TOO_LARGE: Final = "response too large"
NOT_MODIFIED: Final = 304
TOO_MANY_REQUESTS: Final = 429
MIN_BACKOFF_S: Final = 60.0
MAX_BACKOFF_S: Final = 300.0
_SECONDS = re.compile(r"\d{1,9}")

# httpx logs every request URL at INFO, and a Comeet URL carries a token in its query string.
_URL_LOGGERS: Final = ("httpx", "httpcore")
TIMED_OUT: Final = "timed out"


@dataclass(slots=True, frozen=True)
class HttpSettings:
    """How the client behaves: time limit, pause per host, body size cap, User-Agent."""

    timeout_s: float = 20
    min_interval_s: float = 1.0
    max_bytes: int = 20_000_000
    user_agent: str = f"job-radar/{__version__}"


@dataclass(slots=True, frozen=True)
class FetchResult:
    """The outcome of one request. ``status`` None means no answer at all."""

    status: int | None
    body: bytes | None = None
    etag: str | None = None
    error: str | None = None

    def to_poll_response(self) -> PollResponse:
        return PollResponse(
            http_status=self.status, body=self.body, etag=self.etag, error=self.error
        )


def safe_url(url: str) -> str:
    """Host and path only, for logs: the query string may hold a token."""
    parts = urlsplit(url)
    return f"{parts.hostname or ''}{parts.path}"


def _backoff_seconds(retry_after: str | None) -> float:
    """How long to stay away from a host after a 429: ``Retry-After`` seconds, from a minute to
    five minutes.

    Only a whole number of seconds is understood (spaces are trimmed); an HTTP date, a decimal,
    a negative number or anything else counts as none. The cap keeps the wait well inside a
    worker task's time limit.
    """
    text = (retry_after or "").strip()
    seconds = float(text) if _SECONDS.fullmatch(text) else 0.0
    return min(max(seconds, MIN_BACKOFF_S), MAX_BACKOFF_S)


def _error_text(exc: httpx.HTTPError) -> str:
    """A short message that never contains the URL (some httpx messages do)."""
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.TooManyRedirects):
        return "too many redirects"
    if isinstance(exc, httpx.TransportError):
        return f"network error ({type(exc).__name__})"
    return f"request failed ({type(exc).__name__})"


class PoliteClient:
    """A single ``httpx.Client`` with a pause between requests to one host.

    The pause counts from the start of the previous request to that host. Hosts reached
    only through a redirect are not paced. A request must finish within ``timeout_s`` in
    total, not only between reads. A 429 answer makes the client leave that host alone for at
    least a minute (longer if ``Retry-After`` says so, at most five minutes); other hosts are
    not affected. No automatic retries; ``get`` never raises for network trouble.
    """

    __slots__ = ("_client", "_clock", "_last_start", "_not_before", "_settings", "_sleep")

    def __init__(
        self,
        settings: HttpSettings,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        for name in _URL_LOGGERS:
            url_log = logging.getLogger(name)
            url_log.setLevel(max(url_log.level, logging.WARNING))
        self._settings = settings
        self._clock = clock
        self._sleep = sleep
        self._last_start: dict[str, float] = {}
        self._not_before: dict[str, float] = {}
        self._client = httpx.Client(
            timeout=settings.timeout_s,
            follow_redirects=True,
            max_redirects=MAX_REDIRECTS,
            headers={"User-Agent": settings.user_agent},
            transport=transport,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _wait_for_host(self, host: str) -> None:
        now = self._clock()
        wait = 0.0
        last = self._last_start.get(host)
        if last is not None:
            wait = self._settings.min_interval_s - (now - last)
        blocked_until = self._not_before.get(host)
        if blocked_until is not None:
            wait = max(wait, blocked_until - now)
        if wait > 0:
            self._sleep(wait)
        self._last_start[host] = self._clock()

    def get(self, url: str, *, etag: str | None = None) -> FetchResult:
        host = urlsplit(url).hostname or ""
        self._wait_for_host(host)
        headers = {"If-None-Match": etag} if etag else None
        started = self._clock()
        try:
            with self._client.stream("GET", url, headers=headers) as response:
                status = response.status_code
                response_etag = response.headers.get("etag")
                if status == TOO_MANY_REQUESTS:
                    backoff = _backoff_seconds(response.headers.get("retry-after"))
                    self._not_before[host] = self._clock() + backoff
                    log.warning("%s answered 429, backing off %.0f s", host, backoff)
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > self._settings.max_bytes:
                        log.warning("response from %s is over the size cap", safe_url(url))
                        return FetchResult(status, None, response_etag, TOO_LARGE)
                    chunks.append(chunk)
                    if self._clock() - started > self._settings.timeout_s:
                        log.warning("response from %s took too long", safe_url(url))
                        return FetchResult(None, None, None, TIMED_OUT)
        except httpx.HTTPError as exc:
            message = _error_text(exc)
            log.warning("request to %s failed: %s", safe_url(url), message)
            return FetchResult(None, None, None, message)
        body = None if status == NOT_MODIFIED else b"".join(chunks)
        return FetchResult(status, body, response_etag, None)
