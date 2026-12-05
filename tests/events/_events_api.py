"""Typed access to the public ``job_radar.events`` interface.

Names are pinned by spec (package ``job_radar.events``; submodules ``.topics``,
``.outbox``, ``.relay``, ``.consumer``, ``__init__``; ``handle_event``,
``work``, ``bypass_idempotency``, ``Outbox``, ``ProcessedEvent``, consumers).

Exact callable *signatures* are NOT pinned in the spec. We therefore resolve
callables without reading implementation, and invoke them with keyword args.
Spec-pinned keyword: ``bypass_idempotency``. Assertions check *observable
effects* (Postgres rows + Kafka messages), not invented signatures. Gaps are
recorded in the test-suite blind-spot report.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from types import ModuleType
from typing import cast

EVENTS_PACKAGE = "job_radar.events"


def events_module(submodule: str | None = None) -> ModuleType:
    """Import ``job_radar.events`` or a public submodule."""
    name = EVENTS_PACKAGE if submodule is None else f"{EVENTS_PACKAGE}.{submodule}"
    return importlib.import_module(name)


def require_callable(module: ModuleType, name: str) -> Callable[..., None]:
    """Return ``module.name`` as a callable; fail if absent or not callable."""
    attribute = getattr(module, name, None)
    if not callable(attribute):
        raise AssertionError(f"{module.__name__}.{name} is not a callable (public API missing)")
    return cast("Callable[..., None]", attribute)


def require_attr(module: ModuleType, name: str) -> object:
    """Return ``module.name``; fail if absent."""
    attribute = getattr(module, name, None)
    if attribute is None:
        raise AssertionError(f"{module.__name__}.{name} is missing (public API missing)")
    return attribute


def handle_event() -> Callable[..., None]:
    """``handle_event`` consumer entrypoint (accepts keyword ``bypass_idempotency``)."""
    consumer_module = events_module("consumer")
    if callable(getattr(consumer_module, "handle_event", None)):
        return require_callable(consumer_module, "handle_event")
    return require_callable(events_module(), "handle_event")


def work() -> Callable[..., None]:
    """``work``: attempt a handler up to 3 times (savepoint per attempt); DLQ on 3rd failure."""
    return require_callable(events_module("consumer"), "work")


def relay_run() -> Callable[..., None]:
    """Run one relay pass (name not pinned by spec; resolve public callable)."""
    module = events_module("relay")
    candidates = (
        "relay_once",
        "run_once",
        "tick",
        "publish_pending",
        "publish_unpublished",
        "relay_unpublished",
        "drain",
        "flush_pending",
        "publish_outbox",
        "process_once",
        "relay",
        "run",
    )
    for name in candidates:
        attribute = getattr(module, name, None)
        if callable(attribute):
            return cast("Callable[..., None]", attribute)
    raise AssertionError(f"no relay callable found on job_radar.events.relay (tried {candidates})")


def bypass_idempotency() -> object:
    """``bypass_idempotency`` (spec-pinned name; used as keyword ``bypass_idempotency=True``)."""
    module = events_module("consumer")
    package = events_module()
    if hasattr(module, "bypass_idempotency"):
        return require_attr(module, "bypass_idempotency")
    return require_attr(package, "bypass_idempotency")
