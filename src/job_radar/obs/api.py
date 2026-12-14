"""Public surface of the obs module; other modules import only from here.

With no endpoint setting (``RADAR_OTLP_TRACES_ENDPOINT``, ``RADAR_OTLP_METRICS_ENDPOINT``)
``setup`` installs nothing: no OpenTelemetry module is imported, no thread starts, and every
function here returns at once. Nothing here raises: a failure in the telemetry is logged
once and the application goes on.
"""

from __future__ import annotations

import atexit
import logging
import threading
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any, Final, Protocol, Self

from job_radar.settings import ObsSettings, SettingsError

if TYPE_CHECKING:
    from fastapi import FastAPI
    from sqlalchemy import Engine

    from job_radar.obs._otel import Backend

__all__ = [
    "Span",
    "classified",
    "current_traceparent",
    "enabled",
    "events_handled",
    "events_published",
    "instrument_fastapi",
    "poll_finished",
    "prime_consumer",
    "setup",
    "shutdown",
    "span",
    "span_from",
    "unwatch_lag",
    "watch_database",
    "watch_lag",
]

log = logging.getLogger("job_radar.obs")

DEFAULT_SHUTDOWN_SECONDS: Final = 5.0

_lock = threading.Lock()
_backend: Backend | None = None
_exit_hook = False


class Span(Protocol):
    """What the application does with a span."""

    def __enter__(self) -> Self: ...
    def __exit__(self, *_: object) -> None: ...
    def set(self, key: str, value: str | int | float | bool) -> None:
        """Set one attribute. Only the attributes the application is allowed to use are kept."""


class _NoSpan:
    """The span used while tracing is off. One shared instance, no state."""

    __slots__ = ()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def set(self, key: str, value: str | int | float | bool) -> None:
        return None


_NO_SPAN: Final = _NoSpan()


def setup(service_name: str) -> None:
    """Start telemetry for this process when an endpoint is set; otherwise do nothing.

    Call it once per process, after any fork. A second call is ignored.
    """
    global _backend, _exit_hook
    with _lock:
        if _backend is not None:
            return
        try:
            settings = ObsSettings.from_env()
        except SettingsError as exc:
            log.warning("telemetry is off: %s", exc)
            return
        if not settings.enabled:
            return
        try:
            from job_radar.obs._otel import Backend

            _backend = Backend(service_name, settings)
        except Exception as exc:
            log.warning("telemetry is off: %s: %s", type(exc).__name__, exc)
            return
        if not _exit_hook:
            atexit.register(shutdown)
            _exit_hook = True
        log.info("telemetry is on for %s", service_name)


def shutdown(timeout_seconds: float = DEFAULT_SHUTDOWN_SECONDS) -> None:
    """Send what is waiting and stop; gives up after ``timeout_seconds``. Safe to call twice."""
    global _backend
    with _lock:
        backend, _backend = _backend, None
    if backend is None:
        return
    try:
        backend.shutdown(timeout_seconds)
    except Exception:
        log.debug("telemetry did not shut down cleanly", exc_info=True)


def enabled() -> bool:
    """Whether telemetry is on in this process (so work only done for it can be skipped)."""
    return _backend is not None


def span(name: str, /, **attributes: str | int | float | bool) -> Span:
    """A span for ``with``; it ends the span and becomes the current one inside the block."""
    backend = _backend
    if backend is None:
        return _NO_SPAN
    try:
        return backend.span(name, attributes, None, remote=False) or _NO_SPAN
    except Exception:
        log.debug("a span could not be created", exc_info=True)
        return _NO_SPAN


def span_from(
    traceparent: str | None, name: str, /, **attributes: str | int | float | bool
) -> Span:
    """Like ``span``, but the span continues the trace of ``traceparent``.

    A missing or malformed ``traceparent`` starts a new trace.
    """
    backend = _backend
    if backend is None:
        return _NO_SPAN
    try:
        return backend.span(name, attributes, traceparent, remote=True) or _NO_SPAN
    except Exception:
        log.debug("a span could not be created", exc_info=True)
        return _NO_SPAN


def current_traceparent() -> str | None:
    """The W3C traceparent of the current span, or None (tracing off or no span)."""
    backend = _backend
    if backend is None:
        return None
    try:
        return backend.traceparent()
    except Exception:
        return None


def _call(method: Callable[..., None], *args: Any) -> None:
    try:
        method(*args)
    except Exception:
        log.debug("a metric could not be recorded", exc_info=True)


def poll_finished(
    hiring_system: str,
    outcome: str,
    seconds: float,
    *,
    new: int = 0,
    changed: int = 0,
    closed: int = 0,
) -> None:
    """Count one board poll: its outcome, duration and postings new, changed and closed."""
    backend = _backend
    if backend is not None:
        _call(backend.poll, hiring_system, outcome, seconds, new, changed, closed)


def events_published(topic: str, count: int) -> None:
    """Count events the relay sent to one topic."""
    backend = _backend
    if backend is not None:
        _call(backend.published, topic, count)


def events_handled(consumer: str, outcome: str) -> None:
    """Count one event a consumer dealt with (``processed``, ``duplicate``, ...)."""
    backend = _backend
    if backend is not None:
        _call(backend.handled, consumer, outcome)


def classified(seconds: float, verdict: str) -> None:
    """Record the time to classify one posting and the verdict it got."""
    backend = _backend
    if backend is not None:
        _call(backend.classified, seconds, verdict)


def watch_database(engine: Engine) -> None:
    """Report the outbox backlog and the boards by status, read from the database.

    The reads happen on the exporter's thread, at most once per export interval, on their
    own connection with a short timeout.
    """
    backend = _backend
    if backend is not None:
        _call(backend.watch_database, engine)


def prime_consumer(name: str) -> None:
    """Start the handled-events counters of consumer ``name`` at zero, so a rate sees them all."""
    backend = _backend
    if backend is not None:
        _call(backend.prime_consumer, name)


def watch_lag(reader: Callable[[], Iterable[tuple[str, str, int]]]) -> None:
    """Report consumer lag: ``reader`` returns ``(consumer, topic, lag)`` tuples.

    It is called on the exporter's thread, once per export interval, and may raise.
    """
    backend = _backend
    if backend is not None:
        _call(backend.watch_lag, reader)


def unwatch_lag(reader: Callable[[], Iterable[tuple[str, str, int]]]) -> None:
    """Stop calling a reader given to ``watch_lag``."""
    backend = _backend
    if backend is not None:
        _call(backend.unwatch_lag, reader)


def instrument_fastapi(app: FastAPI) -> None:
    """Trace the app's requests and measure their duration by route template.

    The event stream and the web app's files are left out.
    """
    backend = _backend
    if backend is not None:
        _call(backend.instrument_fastapi, app)
