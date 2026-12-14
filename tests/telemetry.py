"""Telemetry for tests: the real backend with in-memory exporters installed in ``obs.api``."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from job_radar.obs import api
from job_radar.obs._otel import Backend
from job_radar.settings import ObsSettings


@dataclass(slots=True, frozen=True)
class Telemetry:
    backend: Backend
    exporter: InMemorySpanExporter
    reader: InMemoryMetricReader

    def spans(self, name: str | None = None) -> list[ReadableSpan]:
        found = self.exporter.get_finished_spans()
        return [s for s in found if name is None or s.name == name]

    def trace_ids(self, name: str) -> set[int]:
        return {s.context.trace_id for s in self.spans(name)}

    def points(self, metric: str) -> list[tuple[dict[str, Any], float]]:
        """The (attributes, value or sum) of every data point of one metric."""
        data = self.reader.get_metrics_data()
        found: list[tuple[dict[str, Any], float]] = []
        for resource in data.resource_metrics if data else ():
            for scope in resource.scope_metrics:
                for item in scope.metrics:
                    if item.name != metric:
                        continue
                    for point in item.data.data_points:
                        value: Any = getattr(point, "value", None)
                        if value is None:
                            value = getattr(point, "sum", 0)
                        found.append((dict(point.attributes or {}), value))
        return found


@contextmanager
def installed(settings: ObsSettings | None = None) -> Iterator[Telemetry]:
    """Install a backend with in-memory exporters; uninstall it afterwards."""
    exporter = InMemorySpanExporter()
    reader = InMemoryMetricReader()
    backend = Backend(
        "test", settings or ObsSettings(), span_exporter=exporter, metric_reader=reader
    )
    previous = api._backend
    api._backend = backend
    try:
        yield Telemetry(backend, exporter, reader)
    finally:
        api._backend = previous
        backend.shutdown(2.0)
