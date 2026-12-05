"""[Seaglass] Implementer's own unit tests (no Docker/Kafka; pure logic).

Separate from SA-1 acceptance tests under tests/events/** (not edited).
"""

from __future__ import annotations

from job_radar.events import topics
from job_radar.events.consumer import _resolve_callback
from job_radar.events.topics import DLQ_SUFFIX, TOPICS, Consumer, Topic, dlq_topic


def test_five_topics_exactly() -> None:
    assert len(TOPICS) == 5
    assert {t.value for t in TOPICS} == {
        "company.changed",
        "posting.discovered",
        "posting.classified",
        "lead.ranked",
        "source.run",
    }


def test_dlq_suffix_and_dlq_topic() -> None:
    assert DLQ_SUFFIX == ".dlq"
    assert dlq_topic(Topic.POSTING_DISCOVERED) == "posting.discovered.dlq"
    assert dlq_topic("x") == "x.dlq"
    assert dlq_topic(Topic.POSTING_DISCOVERED).endswith(DLQ_SUFFIX)


def test_consumers_registry() -> None:
    assert {c.value for c in Consumer} == {"classifier", "embedder", "scorer", "api_sse"}
    assert topics.consumers == frozenset(Consumer)


def test_resolve_callback_alias_order() -> None:
    def a() -> None: ...

    def b() -> None: ...

    def c() -> None: ...

    assert _resolve_callback(a, b, c) is a  # own_write or handler or apply
    assert _resolve_callback(None, b, c) is b
    assert _resolve_callback(None, None, c) is c
    assert _resolve_callback(None, None, None) is None


def test_bypass_idempotency_name_and_keyword() -> None:
    import inspect

    from job_radar.events import bypass_idempotency, handle_event

    assert bypass_idempotency is False
    params = inspect.signature(handle_event).parameters
    assert "bypass_idempotency" in params
    assert params["bypass_idempotency"].default is False
