"""Public interface names pinned by spec exist; behavior is tested elsewhere.

Package ``job_radar.events`` with submodules ``topics``/``outbox``/``relay``/
``consumer`` and ``__init__``; ``handle_event``; ``bypass_idempotency``;
``Outbox``; ``ProcessedEvent``; consumers; ``work``. Spec does not pin exact
signatures (see blind-spot report); no implementation is read here.
"""

from __future__ import annotations

import inspect

from tests.events import _events_api

PUBLIC_SUBMODULES: tuple[str, ...] = ("topics", "outbox", "relay", "consumer")


def test_events_package_is_importable() -> None:
    module = _events_api.events_module()
    assert module.__name__ == "job_radar.events"


def test_public_submodules_are_importable() -> None:
    for submodule in PUBLIC_SUBMODULES:
        module = _events_api.events_module(submodule)
        assert module.__name__ == f"job_radar.events.{submodule}"


def test_handle_event_is_callable() -> None:
    assert callable(_events_api.handle_event())


def test_handle_event_accepts_bypass_idempotency_keyword() -> None:
    handle_event = _events_api.handle_event()
    parameters = inspect.signature(handle_event).parameters
    named = parameters.get("bypass_idempotency")
    accepts_varkw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values())
    assert named is not None or accepts_varkw, "handle_event must accept keyword bypass_idempotency"
    if named is not None:
        assert named.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        )


def test_bypass_idempotency_name_exists() -> None:
    # `bypass_idempotency` pinned name; used as keyword `bypass_idempotency=True` on handle_event.
    consumer_module = _events_api.events_module("consumer")
    package = _events_api.events_module()
    parameters = inspect.signature(_events_api.handle_event()).parameters
    keyword = "bypass_idempotency" in parameters or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()
    )
    attr = hasattr(consumer_module, "bypass_idempotency") or hasattr(package, "bypass_idempotency")
    assert keyword or attr


def test_outbox_and_processed_event_types_exist() -> None:
    outbox_module = _events_api.events_module("outbox")
    outbox_type = _events_api.require_attr(outbox_module, "Outbox")
    processed_type = _events_api.require_attr(outbox_module, "ProcessedEvent")
    assert isinstance(outbox_type, type)
    assert isinstance(processed_type, type)


def test_work_is_callable() -> None:
    assert callable(_events_api.work())


def test_consumers_namespace_present() -> None:
    consumer_module = _events_api.events_module("consumer")
    package = _events_api.events_module()
    # Consumer entrypoints live in job_radar.events.consumer; package re-exports (spec __init__).
    assert callable(_events_api.require_callable(consumer_module, "handle_event"))
    assert callable(_events_api.require_callable(consumer_module, "work"))
    assert consumer_module.__name__.endswith("consumer")
    assert package.__name__ == "job_radar.events"
