"""One HTTP client for the OpenAI-compatible chat completions format."""

import logging
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Final

import httpx

from job_radar.settings import LlmSettings

__all__ = ["ChatClient", "LlmFailed", "LlmUnavailable"]

log = logging.getLogger("job_radar.classify.llm")

MAX_TRIES: Final = 3
TIMEOUT_SECONDS: Final = 60.0
BACKOFF_SECONDS: Final = 2.0
MAX_WAIT_SECONDS: Final = 30.0
MAX_TOKENS: Final = 600
_RETRY_STATUSES: Final = frozenset({408, 429, 500, 502, 503, 504})
_STOP_STATUSES: Final = frozenset({401, 403})


class LlmUnavailable(Exception):
    """The provider cannot be used (no access, a redirect, a misconfiguration): stop the run."""


class LlmFailed(Exception):
    """This one request failed after its tries; the posting is skipped and the run goes on."""


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _retry_after(value: str | None) -> float | None:
    """Seconds from a ``Retry-After`` header (a number or an HTTP date), or None."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0.0, (moment - datetime.now(UTC)).total_seconds())


def _wait(attempt: int, retry_after: str | None) -> float:
    asked = _retry_after(retry_after)
    seconds = BACKOFF_SECONDS * 2**attempt if asked is None else asked
    return min(seconds, MAX_WAIT_SECONDS)


class ChatClient:
    """Sends a list of messages to the configured model and returns the reply text.

    The key goes only in the ``Authorization`` header. Redirects are never followed, and no
    message, log line or ``repr`` carries the key or the response body.
    """

    __slots__ = ("_client", "_headers", "_model", "_url")

    def __init__(self, settings: LlmSettings, transport: httpx.BaseTransport | None = None) -> None:
        self._url = settings.base_url.rstrip("/") + "/chat/completions"
        self._model = settings.model
        self._headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if settings.api_key:
            self._headers["Authorization"] = f"Bearer {settings.api_key}"
        self._client = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(TIMEOUT_SECONDS),
            follow_redirects=False,
            trust_env=False,
        )

    def __repr__(self) -> str:
        return f"ChatClient(model={self._model!r})"

    def close(self) -> None:
        self._client.close()

    def complete(self, messages: list[dict[str, str]]) -> str:
        """The model's reply to ``messages``.

        Retries rate limits, server errors and timeouts up to ``MAX_TRIES`` tries in all.
        """
        body = {
            "model": self._model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": MAX_TOKENS,
        }
        reason = "no attempt"
        for attempt in range(MAX_TRIES):
            retry_after: str | None = None
            try:
                response = self._client.post(self._url, json=body, headers=self._headers)
            except httpx.TimeoutException:
                reason = "timeout"
            except httpx.HTTPError as exc:
                reason = type(exc).__name__
            else:
                status = response.status_code
                if status in _STOP_STATUSES:
                    raise LlmUnavailable(f"the provider refused access (HTTP {status})")
                if 300 <= status < 400:
                    raise LlmUnavailable(
                        f"the provider answered with a redirect (HTTP {status}); "
                        "check RADAR_LLM_BASE_URL"
                    )
                if status == 200:
                    return self._reply(response)
                reason = f"HTTP {status}"
                if status not in _RETRY_STATUSES:
                    raise LlmFailed(reason)
                retry_after = response.headers.get("Retry-After")
            if attempt + 1 < MAX_TRIES:
                wait = _wait(attempt, retry_after)
                log.warning("model request failed (%s); trying again in %.0f s", reason, wait)
                _sleep(wait)
        raise LlmFailed(f"{reason} after {MAX_TRIES} tries")

    @staticmethod
    def _reply(response: httpx.Response) -> str:
        try:
            data: Any = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LlmFailed("the reply is not in the chat completions format") from None
        if not isinstance(content, str) or not content.strip():
            raise LlmFailed("the reply has no text")
        return content
