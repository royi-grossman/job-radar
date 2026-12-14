"""The OpenTelemetry side of ``obs``. Imported only when an endpoint is set.

Nothing here may slow the application down or break it: spans leave through a batch
processor, metrics through a periodic reader, every export has a short timeout, and after a
failed export the exporter rests for a while instead of trying again at once. Errors are
caught at the edge (``obs.api``), and the library's own log lines are rate-limited.
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    MetricExporter,
    MetricExportResult,
    MetricReader,
    MetricsData,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.metrics.view import DropAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.trace import SpanKind, Status
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from job_radar.obs import _labels
from job_radar.settings import ObsSettings

if TYPE_CHECKING:
    from fastapi import FastAPI

log = logging.getLogger("job_radar.obs")

# After a failed export the exporter drops what it is given for this long.
REST_SECONDS: Final = 30.0
# One log line per logger and this many seconds about failing exports.
LOG_EVERY_SECONDS: Final = 300.0
DB_TIMEOUT_MS: Final = 2000
LAG_TIMEOUT_SECONDS: Final = 1.0
# Not traced and not counted by the API's duration metric: the event stream (it never ends)
# and everything that is not under /api (the web app's files).
API_EXCLUDED_URLS: Final = r"^[a-z]+://[^/]+/(?!api(?:/|$))|/api/events(?:\?|$)"
_BACKLOG = text("SELECT count(*) FROM ops.outbox WHERE published_at IS NULL")
_BOARDS = text("SELECT status, count(*) AS n FROM core.ats_board GROUP BY status")
_PROPAGATOR = TraceContextTextMapPropagator()
_EMPTY_CONTEXT = Context()
_POLL_BUCKETS: Final = [0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0]
_CLASSIFY_BUCKETS: Final = [0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0]

LagReader = Callable[[], Iterable[tuple[str, str, int]]]


class _Rest:
    """Remembers a failed export, so that the exporter rests instead of trying at once."""

    __slots__ = ("_until",)

    def __init__(self) -> None:
        self._until = 0.0

    def resting(self) -> bool:
        return time.monotonic() < self._until

    def failed(self) -> None:
        self._until = time.monotonic() + REST_SECONDS


class _Throttle(logging.Filter):
    """Lets one record per logger through every ``LOG_EVERY_SECONDS``."""

    def __init__(self) -> None:
        super().__init__()
        self._last: dict[str, float] = {}

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno < logging.WARNING:
            return True
        now = time.monotonic()
        last = self._last.get(record.name)
        if last is not None and now - last < LOG_EVERY_SECONDS:
            return False
        self._last[record.name] = now
        return True


_THROTTLE = _Throttle()


def _clean_attributes(
    attributes: Mapping[str, Any] | None, allowed: frozenset[str]
) -> dict[str, str | int | float | bool]:
    """Only the allowed keys, with scalar values and strings cut to a short length."""
    clean: dict[str, str | int | float | bool] = {}
    for key, value in (attributes or {}).items():
        if key not in allowed:
            continue
        if isinstance(value, str):
            clean[key] = value[: _labels.MAX_VALUE_LENGTH]
        elif isinstance(value, bool | int | float):
            clean[key] = value
    return clean


def _own_attributes(attributes: Mapping[str, Any]) -> dict[str, str | int | float | bool]:
    """The application's own attributes (``topic``, ``event_id``...) as ``radar.*``."""
    return _clean_attributes(
        {f"radar.{key}": value for key, value in attributes.items()}, _labels.SPAN_ATTRIBUTES
    )


def _scrubbed(span: ReadableSpan) -> ReadableSpan:
    """A copy of the span with only allowed attributes, and with no events or links.

    Events carry exception messages, which can hold SQL and its parameters, so none is kept.
    """
    allowed = _labels.SPAN_ATTRIBUTES | _labels.LIBRARY_SPAN_ATTRIBUTES
    attributes = _clean_attributes(span.attributes, allowed)
    name = span.name
    if span.kind is SpanKind.SERVER:  # the name of an HTTP span may hold the raw path
        method = attributes.get("http.request.method", "")
        route = attributes.get("http.route")
        name = f"{method} {route}".strip() if route else str(method or "request")
    return ReadableSpan(
        name=name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=attributes,
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class _SafeSpanExporter(SpanExporter):
    """Scrubs spans, never raises, and rests after a failure."""

    def __init__(self, inner: SpanExporter) -> None:
        self._inner = inner
        self._rest = _Rest()

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        if self._rest.resting():
            return SpanExportResult.FAILURE
        try:
            result = self._inner.export([_scrubbed(span) for span in spans])
        except Exception:
            result = SpanExportResult.FAILURE
        if result is not SpanExportResult.SUCCESS:
            self._rest.failed()
        return result

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        try:
            return self._inner.force_flush(timeout_millis)
        except Exception:
            return False

    def shutdown(self) -> None:
        try:
            self._inner.shutdown()
        except Exception:
            log.debug("the span exporter did not shut down cleanly", exc_info=True)


class _SafeMetricExporter(MetricExporter):
    """Never raises and rests after a failure."""

    def __init__(self, inner: MetricExporter) -> None:
        super().__init__(
            preferred_temporality=inner._preferred_temporality,
            preferred_aggregation=inner._preferred_aggregation,
        )
        self._inner = inner
        self._rest = _Rest()

    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs: Any
    ) -> MetricExportResult:
        if self._rest.resting():
            return MetricExportResult.FAILURE
        try:
            result = self._inner.export(metrics_data, timeout_millis, **kwargs)
        except Exception:
            result = MetricExportResult.FAILURE
        if result is not MetricExportResult.SUCCESS:
            self._rest.failed()
        return result

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        try:
            return self._inner.force_flush(timeout_millis)
        except Exception:
            return False

    def shutdown(self, timeout_millis: float = 30_000, **kwargs: Any) -> None:
        try:
            self._inner.shutdown(timeout_millis, **kwargs)
        except Exception:
            log.debug("the metric exporter did not shut down cleanly", exc_info=True)


class LiveSpan:
    """A span as the application sees it: a context manager with ``set``."""

    __slots__ = ("_manager", "_span")

    def __init__(self, manager: Any) -> None:
        self._manager = manager
        self._span: trace.Span | None = None

    def __enter__(self) -> LiveSpan:
        try:
            self._span = self._manager.__enter__()
        except Exception:
            log.debug("a span could not be started", exc_info=True)
        return self

    def __exit__(self, *_: object) -> None:
        # The exception, if any, is not handed to the span: its message may hold SQL.
        try:
            self._manager.__exit__(None, None, None)
        except Exception:
            log.debug("a span could not be ended", exc_info=True)

    def set(self, key: str, value: str | int | float | bool) -> None:
        if self._span is None:
            return
        try:
            for name, clean in _own_attributes({key: value}).items():
                self._span.set_attribute(name, clean)
        except Exception:
            log.debug("a span attribute could not be set", exc_info=True)


class _DatabaseGauges:
    """Reads the outbox backlog and the board counts, at most once per export interval.

    It has its own one-connection engine with a short statement timeout, and it is only called
    from the metric reader's thread, so the relay and the consumers never wait for it.
    """

    def __init__(self, engine: Engine, min_gap_seconds: float) -> None:
        self._engine = create_engine(
            engine.url,
            pool_size=1,
            max_overflow=0,
            pool_timeout=2,
            pool_pre_ping=True,
            connect_args={
                "connect_timeout": 2,
                "options": f"-c statement_timeout={DB_TIMEOUT_MS}",
            },
        )
        self._min_gap = min_gap_seconds
        self._lock = threading.Lock()
        self._read_at = float("-inf")
        self._backlog: int | None = None
        self._boards: dict[str, int] = {}

    def _refresh(self) -> None:
        with self._lock:
            now = time.monotonic()
            if now - self._read_at < self._min_gap:
                return
            self._read_at = now
            try:
                with self._engine.connect() as conn:
                    self._backlog = int(conn.execute(_BACKLOG).scalar_one())
                    self._boards = {
                        _labels.pick(str(row.status), _labels.BOARD_STATUSES): int(row.n)
                        for row in conn.execute(_BOARDS)
                    }
            except SQLAlchemyError:
                self._backlog = None
                self._boards = {}
                log.warning("the database gauges could not be read")

    def backlog(self, _: CallbackOptions) -> Iterable[Observation]:
        self._refresh()
        return [] if self._backlog is None else [Observation(self._backlog)]

    def boards(self, _: CallbackOptions) -> Iterable[Observation]:
        self._refresh()
        # Every status is reported, so a status with no board shows 0 and not a gap.
        counts = dict.fromkeys(sorted(_labels.BOARD_STATUSES), 0) | self._boards
        return [Observation(count, {"status": status}) for status, count in counts.items()]

    def close(self) -> None:
        self._engine.dispose()


class Backend:
    """The tracer provider, the meter provider and the metric instruments of one process."""

    def __init__(
        self,
        service_name: str,
        settings: ObsSettings,
        *,
        span_exporter: SpanExporter | None = None,
        metric_reader: MetricReader | None = None,
    ) -> None:
        self._settings = settings
        resource = Resource.create(
            {
                "service.name": service_name,
                "service.instance.id": f"{socket.gethostname()}-{os.getpid()}",
            }
        )
        self._tracer_provider: TracerProvider | None = None
        self._meter_provider: MeterProvider | None = None
        self._tracer: trace.Tracer | None = None
        self._database: _DatabaseGauges | None = None
        self._lag_readers: list[LagReader] = []
        # The stable HTTP conventions name the route template; the old ones label by raw path.
        os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http")
        timeout = settings.timeout_seconds
        if span_exporter is not None or settings.traces_endpoint:
            self._start_tracing(resource, span_exporter, timeout)
        if metric_reader is not None or settings.metrics_endpoint:
            self._start_metrics(resource, metric_reader, timeout)
        log.addFilter(_THROTTLE)
        for name in list(logging.root.manager.loggerDict):
            if name.startswith("opentelemetry"):
                logging.getLogger(name).addFilter(_THROTTLE)
        if self.metrics:
            self._prime(service_name)

    def _start_tracing(
        self, resource: Resource, exporter: SpanExporter | None, timeout: float
    ) -> None:
        provider = TracerProvider(resource=resource)
        if exporter is None:
            wrapped = _SafeSpanExporter(
                OTLPSpanExporter(endpoint=self._settings.traces_endpoint, timeout=timeout)
            )
            provider.add_span_processor(
                BatchSpanProcessor(
                    wrapped,
                    max_queue_size=2048,
                    schedule_delay_millis=2000,
                    max_export_batch_size=512,
                    export_timeout_millis=timeout * 1000,
                )
            )
        else:
            provider.add_span_processor(SimpleSpanProcessor(_SafeSpanExporter(exporter)))
        self._tracer_provider = provider
        self._tracer = provider.get_tracer("job_radar")

    def _start_metrics(
        self, resource: Resource, reader: MetricReader | None, timeout: float
    ) -> None:
        if reader is None:
            exporter = _SafeMetricExporter(
                OTLPMetricExporter(endpoint=self._settings.metrics_endpoint, timeout=timeout)
            )
            reader = PeriodicExportingMetricReader(
                exporter,
                export_interval_millis=self._settings.export_seconds * 1000,
                export_timeout_millis=timeout * 1000,
            )
        # The request body sizes are not on the dashboard.
        views = [
            View(instrument_name="http.server.request.body.size", aggregation=DropAggregation()),
            View(instrument_name="http.server.response.body.size", aggregation=DropAggregation()),
        ]
        provider = MeterProvider(resource=resource, metric_readers=[reader], views=views)
        self._meter_provider = provider
        meter = provider.get_meter("job_radar")
        self._polls = meter.create_counter(
            "radar.polls", unit="{poll}", description="Polls of one board, by outcome."
        )
        self._poll_seconds = meter.create_histogram(
            "radar.poll.duration",
            unit="s",
            description="Time from the start of a board's poll to its end.",
            explicit_bucket_boundaries_advisory=_POLL_BUCKETS,
        )
        self._postings = meter.create_counter(
            "radar.postings", unit="{posting}", description="Postings found by polls, by change."
        )
        self._published = meter.create_counter(
            "radar.events.published", unit="{event}", description="Events the relay sent to Kafka."
        )
        self._handled = meter.create_counter(
            "radar.events.handled", unit="{event}", description="Events a consumer dealt with."
        )
        self._classify_seconds = meter.create_histogram(
            "radar.classify.duration",
            unit="s",
            description="Time to classify one posting.",
            explicit_bucket_boundaries_advisory=_CLASSIFY_BUCKETS,
        )
        self._verdicts = meter.create_counter(
            "radar.verdicts", unit="{posting}", description="Classified postings, by verdict."
        )
        meter.create_observable_gauge(
            "radar.consumer.lag",
            callbacks=[self._observe_lag],
            unit="{event}",
            description="Events waiting in a topic for a consumer.",
        )

    def _prime(self, service_name: str) -> None:
        """Start the counters this kind of process writes at zero.

        A counter that first shows up with a value of 40 has no earlier sample, so its rate
        and increase would miss those 40; and a panel would show no data instead of 0.
        """
        if service_name in ("cli", "worker"):
            for system in sorted(_labels.HIRING_SYSTEMS):
                for outcome in sorted(_labels.POLL_OUTCOMES):
                    self._polls.add(0, {"hiring_system": system, "outcome": outcome})
                for change in _labels.POSTING_CHANGES:
                    self._postings.add(0, {"hiring_system": system, "change": change})
        elif service_name == "relay":
            for topic in sorted(_labels.TOPICS):
                self._published.add(0, {"topic": topic})
        elif service_name == "classifier":
            for verdict in sorted(_labels.VERDICTS):
                self._verdicts.add(0, {"value": verdict})

    def prime_consumer(self, name: str) -> None:
        """Start the handled-events counters of a consumer at zero (see ``_prime``)."""
        if self.metrics:
            for outcome in sorted(_labels.HANDLE_OUTCOMES):
                self._handled.add(0, {"consumer": _consumer_label(name), "outcome": outcome})

    @property
    def tracing(self) -> bool:
        return self._tracer is not None

    @property
    def metrics(self) -> bool:
        return self._meter_provider is not None

    def span(
        self, name: str, attributes: Mapping[str, Any], traceparent: str | None, remote: bool
    ) -> LiveSpan | None:
        """A span (not yet entered); None when tracing is off."""
        if self._tracer is None:
            return None
        context: Context | None = None
        if remote:
            carrier = {"traceparent": traceparent} if traceparent else {}
            context = _PROPAGATOR.extract(carrier, context=_EMPTY_CONTEXT)
        manager = self._tracer.start_as_current_span(
            name,
            context=context,
            attributes=_own_attributes(attributes),
            record_exception=False,
            set_status_on_exception=False,
        )
        return LiveSpan(manager)

    def traceparent(self) -> str | None:
        """The W3C traceparent of the current span, or None when there is none."""
        if self._tracer is None:
            return None
        ctx = trace.get_current_span().get_span_context()
        if not ctx.is_valid:
            return None
        return f"00-{ctx.trace_id:032x}-{ctx.span_id:016x}-{int(ctx.trace_flags):02x}"

    def poll(
        self,
        hiring_system: str,
        outcome: str,
        seconds: float,
        new: int,
        changed: int,
        closed: int,
    ) -> None:
        if not self.metrics:
            return
        system = _labels.pick(hiring_system, _labels.HIRING_SYSTEMS)
        result = _labels.pick(outcome, _labels.POLL_OUTCOMES)
        self._polls.add(1, {"hiring_system": system, "outcome": result})
        self._poll_seconds.record(seconds, {"hiring_system": system})
        for change, count in zip(_labels.POSTING_CHANGES, (new, changed, closed), strict=True):
            if count > 0:
                self._postings.add(count, {"hiring_system": system, "change": change})

    def published(self, topic: str, count: int) -> None:
        if self.metrics and count > 0:
            self._published.add(count, {"topic": _labels.pick(topic, _labels.TOPICS)})

    def handled(self, consumer: str, outcome: str) -> None:
        if self.metrics:
            self._handled.add(
                1,
                {
                    "consumer": _consumer_label(consumer),
                    "outcome": _labels.pick(outcome, _labels.HANDLE_OUTCOMES),
                },
            )

    def classified(self, seconds: float, verdict: str) -> None:
        if self.metrics:
            self._classify_seconds.record(seconds)
            self._verdicts.add(1, {"value": _labels.pick(verdict, _labels.VERDICTS)})

    def watch_database(self, engine: Engine) -> None:
        if self._meter_provider is None or self._database is not None:
            return
        gauges = _DatabaseGauges(engine, self._settings.export_seconds * 0.9)
        meter = self._meter_provider.get_meter("job_radar")
        meter.create_observable_gauge(
            "radar.outbox.backlog",
            callbacks=[gauges.backlog],
            unit="{event}",
            description="Outbox rows not yet sent to Kafka.",
        )
        meter.create_observable_gauge(
            "radar.boards",
            callbacks=[gauges.boards],
            unit="{board}",
            description="Boards, by status.",
        )
        self._database = gauges

    def watch_lag(self, reader: LagReader) -> None:
        self._lag_readers.append(reader)

    def unwatch_lag(self, reader: LagReader) -> None:
        if reader in self._lag_readers:
            self._lag_readers.remove(reader)

    def _observe_lag(self, _: CallbackOptions) -> Iterable[Observation]:
        observations: list[Observation] = []
        for reader in list(self._lag_readers):
            try:
                for consumer, topic, lag in reader():
                    attributes = {
                        "consumer": _consumer_label(consumer),
                        "topic": _labels.pick(topic, _labels.TOPICS),
                    }
                    observations.append(Observation(lag, attributes))
            except Exception:
                log.debug("a consumer lag could not be read", exc_info=True)
        return observations

    def instrument_fastapi(self, app: FastAPI) -> None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(
            app,
            tracer_provider=self._tracer_provider,
            meter_provider=self._meter_provider,
            excluded_urls=API_EXCLUDED_URLS,
            exclude_spans=["receive", "send"],
        )

    def flush(self, timeout_seconds: float) -> None:
        """Send what is waiting now (for tests and for the end of a short command)."""
        millis = timeout_seconds * 1000
        if self._tracer_provider is not None:
            self._tracer_provider.force_flush(int(millis))
        if self._meter_provider is not None:
            self._meter_provider.force_flush(millis)

    def shutdown(self, timeout_seconds: float) -> None:
        """Flush and stop, in a thread that is given up on after ``timeout_seconds``."""

        def work() -> None:
            millis = timeout_seconds * 1000
            if self._tracer_provider is not None:
                self._tracer_provider.shutdown()
            if self._meter_provider is not None:
                self._meter_provider.shutdown(timeout_millis=millis)
            if self._database is not None:
                self._database.close()

        worker = threading.Thread(target=work, name="obs-shutdown", daemon=True)
        worker.start()
        worker.join(timeout_seconds)
        if worker.is_alive():
            log.warning("the telemetry did not flush within %s s; given up", timeout_seconds)


def _consumer_label(name: str) -> str:
    """A consumer version name such as ``classifier-v1``; anything else is ``other``."""
    head, _, tail = name.rpartition("-v")
    return name if head.isidentifier() and tail.isdigit() else "other"
