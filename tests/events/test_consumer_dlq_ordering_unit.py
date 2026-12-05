"""[Seaglass] Own unit tests for DLQ ordering + no auto retry + consumer continues.

No Docker/Kafka/Postgres; ``MagicMock(spec=Session)`` + recording fake
producer. Proves: final handler failure after 3 attempts / savepoint per
attempt; own write rolled back; ``<topic>.dlq`` original payload + error +
attempt info; no PII added; key preserved; DLQ NOT inside rolled-back txn;
robust ordering rollback -> produce DLQ -> verify delivery -> retire ->
commit; ``_produce_dlq`` ``KafkaException`` does not silently mark processed /
not dropped / ``KafkaException`` preserved; no auto retry after DLQ;
already-processed/retired skipped; consumer continues; no infinite loop;
at-least-once + idempotent; NOT exactly-once; duplicate-DLQ / redelivery on
commit-after-DLQ failure possible (documented); ``KafkaException``.

Acceptance tests are NOT edited; this is a separate implementer-owned test.
"""

from __future__ import annotations

import json
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from confluent_kafka import KafkaException, Producer
from sqlalchemy.orm import Session

from job_radar.events import consumer as consumer_module
from job_radar.events.consumer import _dlq_message, _produce_dlq, work

CONSUMER = "classifier"
TOPIC = "posting.discovered"
EVENT_ID = 4242
KEY = "posting:1"
PAYLOAD = {"posting_id": "posting:1"}

_PROCESSED_INSERT = "INSERT INTO ops.processed_event"
_PROCESSED_SELECT = "SELECT 1 FROM ops.processed_event"

PII_KEYS: frozenset[str] = frozenset(
    {"name", "email", "phone", "person", "person_ref", "name_enc", "body_text", "raw"}
)


# ----------------------------------------------------------------- fakes


class _RecordingProducer:
    def __init__(self, rec: list[tuple[Any, ...]], *, undelivered: int = 0) -> None:
        self._rec = rec
        self._undelivered = undelivered

    def produce(
        self, topic: str, value: bytes | None = None, key: bytes | None = None, **_kw: Any
    ) -> None:
        self._rec.append(("produce", topic, key, value))

    def flush(self, timeout: float | None = None) -> int:
        self._rec.append(("flush", timeout))
        return self._undelivered


def _exec_result(scalar: object = None) -> MagicMock:
    result = MagicMock()
    result.scalar.return_value = scalar
    return result


def _recording_session(rec: list[tuple[Any, ...]], *, processed: bool = False) -> MagicMock:
    session = MagicMock(spec=Session)

    def execute(stmt: object, params: object = None, **_kw: Any) -> MagicMock:
        sql = str(stmt)
        rec.append(("execute", sql, params))
        if sql.strip().startswith(_PROCESSED_SELECT):
            return _exec_result(1 if processed else None)
        return _exec_result(None)

    session.execute.side_effect = execute

    nested = MagicMock()
    nested.__enter__.return_value = None
    nested.__exit__.return_value = False
    session.begin_nested.return_value = nested

    def commit() -> None:
        rec.append(("commit",))

    def rollback() -> None:
        rec.append(("rollback",))

    session.commit.side_effect = commit
    session.rollback.side_effect = rollback
    return session


def _inserts_after(rec: list[tuple[Any, ...]], idx: int, marker: str) -> list[tuple[Any, ...]]:
    return [e for e in rec[idx + 1 :] if e[0] == "execute" and marker in str(e[1])]


# --------------------------------------------------------------- ordering


def test_final_failure_order_rollback_dlq_retire_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[tuple[Any, ...]] = []
    session = _recording_session(rec)
    producer = _RecordingProducer(rec)

    own_writes = {"n": 0}

    def failing() -> None:
        own_writes["n"] += 1
        rec.append(("own_write",))
        raise RuntimeError("handler boom")

    dlq_calls: list[tuple[str, bytes, bytes]] = []

    def fake_dlq(producer: object, topic: str, key: bytes, value: bytes) -> None:
        dlq_calls.append((topic, key, value))
        rec.append(("dlq", topic, key, value))

    monkeypatch.setattr(consumer_module, "_produce_dlq", fake_dlq)

    work(
        session=cast(Session, session),
        consumer=CONSUMER,
        event_id=EVENT_ID,
        topic=TOPIC,
        key=KEY,
        payload=PAYLOAD,
        handler=failing,
        producer=cast(Producer, producer),
        max_attempts=3,
    )

    # final handler failure after 3 attempts; savepoint per attempt
    assert own_writes["n"] == 3
    assert session.begin_nested.call_count == 3  # savepoint per attempt
    assert own_writes["n"] == 3

    # <topic>.dlq produced; original payload + error/attempt; no PII; key preserved
    assert len(dlq_calls) == 1
    dlq_topic, dlq_key, dlq_value = dlq_calls[0]
    assert dlq_topic == f"{TOPIC}.dlq"
    assert dlq_key == KEY.encode("utf-8")  # original key preserved; no PII key
    dead = json.loads(dlq_value.decode("utf-8"))
    assert isinstance(dead, dict)
    assert dead["payload"] == PAYLOAD  # original payload
    assert "boom" in dead["error"] or "error" in dead  # error info
    assert dead["attempts"] == 3 and dead["max_attempts"] == 3  # attempt info
    assert dead["event_id"] == EVENT_ID
    rendered = dlq_value.decode("utf-8").lower()
    for pii in PII_KEYS:
        assert pii not in rendered  # no PII added

    # robust ordering: rollback -> dlq -> retire -> commit
    rollback_idx = next(i for i, e in enumerate(rec) if e[0] == "rollback")
    dlq_idx = next(i for i, e in enumerate(rec) if e[0] == "dlq")
    retire = _inserts_after(rec, dlq_idx, _PROCESSED_INSERT)
    assert len(retire) == 1  # processed_event retired after DLQ delivered
    retire_idx = rec.index(retire[0])
    commit_idx = next(i for i, e in enumerate(rec) if e[0] == "commit" and i > retire_idx)
    assert rollback_idx < dlq_idx < retire_idx < commit_idx

    # own write rolled back; processed inserts inside attempts rolled back via
    # savepoint; only retire insert after dlq + commit persist.
    assert session.rollback.called


def test_own_write_rolled_back_on_final_failure() -> None:
    rec: list[tuple[Any, ...]] = []
    session = _recording_session(rec)
    work(
        session=cast(Session, session),
        consumer=CONSUMER,
        event_id=EVENT_ID,
        topic=TOPIC,
        key=KEY,
        payload=PAYLOAD,
        handler=lambda: (_ for _ in ()).throw(RuntimeError("x")),
        producer=cast(Producer, _RecordingProducer(rec)),
    )
    session.rollback.assert_called()  # own write rolled back before DLQ + retire


# ------------------------------------------- DLQ KafkaException handling


def test_produce_dlq_kafka_exception_not_silently_marked_processed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[tuple[Any, ...]] = []
    session = _recording_session(rec)

    def boom_dlq(producer: object, topic: str, key: bytes, value: bytes) -> None:
        rec.append(("dlq_attempt", topic))
        raise KafkaException("DLQ not delivered")  # _produce_dlq requirement preserved

    monkeypatch.setattr(consumer_module, "_produce_dlq", boom_dlq)

    with pytest.raises(KafkaException):  # KafkaException preserved/propagated
        work(
            session=cast(Session, session),
            consumer=CONSUMER,
            event_id=EVENT_ID,
            topic=TOPIC,
            key=KEY,
            payload=PAYLOAD,
            handler=lambda: (_ for _ in ()).throw(RuntimeError("x")),
            producer=cast(Producer, _RecordingProducer(rec)),
        )

    dlq_idx = next(i for i, e in enumerate(rec) if e[0] == "dlq_attempt")
    # NOT silently marked processed if DLQ not actually delivered
    assert _inserts_after(rec, dlq_idx, _PROCESSED_INSERT) == []
    session.commit.assert_not_called()  # nothing retired; not committed; not dropped
    # DB left clean after DLQ failure; event still unretired -> not lost
    assert session.rollback.called


def test_commit_after_dlq_failure_event_may_remain_unretired_documented(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If commit fails AFTER DLQ delivery, event not retired; duplicate DLQ possible.

    Kafka + Postgres cannot be atomic; at-least-once + idempotent; NOT
    exactly-once. This remaining window cannot be eliminated (documented).
    """
    rec: list[tuple[Any, ...]] = []
    session = _recording_session(rec)
    monkeypatch.setattr(consumer_module, "_produce_dlq", lambda *a, **k: rec.append(("dlq",)))
    session.commit.side_effect = RuntimeError("commit failed after DLQ")
    with pytest.raises(RuntimeError, match="commit failed after DLQ"):
        work(
            session=cast(Session, session),
            consumer=CONSUMER,
            event_id=EVENT_ID,
            topic=TOPIC,
            key=KEY,
            payload=PAYLOAD,
            handler=lambda: (_ for _ in ()).throw(RuntimeError("x")),
            producer=cast(Producer, _RecordingProducer(rec)),
        )
    assert ("dlq",) in rec  # DLQ already emitted; event may remain unretired -> redelivery
    # cannot eliminate cross-system atomicity; not claiming exactly-once


# ------------------------------------------- _produce_dlq real behaviour


def test_produce_dlq_real_produce_flush_undelivered_check_kafka_exception() -> None:
    rec: list[tuple[Any, ...]] = []
    ok = _RecordingProducer(rec)
    _produce_dlq(cast(Producer, ok), f"{TOPIC}.dlq", KEY.encode(), b"{}")
    assert any(e[0] == "produce" and e[1] == f"{TOPIC}.dlq" for e in rec)
    assert any(e[0] == "flush" for e in rec)  # flush(timeout=...)
    assert any(e[0] == "produce" and e[2] == KEY.encode() for e in rec)  # key preserved

    # undelivered != 0 -> KafkaException
    with pytest.raises(KafkaException):
        _produce_dlq(
            cast(Producer, _RecordingProducer(rec, undelivered=1)),
            f"{TOPIC}.dlq",
            KEY.encode(),
            b"{}",
        )


def test_dlq_message_original_payload_error_attempt_no_pii() -> None:
    msg = _dlq_message(
        payload={"posting_id": "posting:1", "company_id": "company:9"},
        error=RuntimeError("boom"),
        attempts=3,
        max_attempts=3,
        topic=TOPIC,
        consumer=CONSUMER,
        event_id=EVENT_ID,
        key=KEY.encode(),
    )
    assert msg["payload"] == {"posting_id": "posting:1", "company_id": "company:9"}  # original
    assert "boom" in msg["error"] and msg["error_type"] == "RuntimeError"
    assert msg["attempts"] == 3 and msg["attempt"] == 3 and msg["max_attempts"] == 3
    assert msg["key"] == KEY and msg["event_id"] == EVENT_ID
    rendered = json.dumps(msg).lower()
    for pii in PII_KEYS:
        assert pii not in rendered  # no PII added


# ------------------------------------------- no auto retry + consumer continues


def test_no_auto_retry_after_dlq_already_retired_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[tuple[Any, ...]] = []
    session = _recording_session(rec, processed=True)  # already processed/retired
    called = {"n": 0}

    def handler() -> None:
        called["n"] += 1
        raise RuntimeError("x")

    dlq = {"n": 0}
    monkeypatch.setattr(consumer_module, "_produce_dlq", lambda *a, **k: dlq.update(n=dlq["n"] + 1))

    work(
        session=cast(Session, session),
        consumer=CONSUMER,
        event_id=EVENT_ID,
        topic=TOPIC,
        key=KEY,
        payload=PAYLOAD,
        handler=handler,
        producer=cast(Producer, _RecordingProducer(rec)),
    )
    assert called["n"] == 0  # no auto retry; already retired skipped
    assert dlq["n"] == 0  # no second DLQ
    session.commit.assert_not_called()
    session.begin_nested.assert_not_called()


def test_consumer_continues_after_final_failure_and_dlq(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Consumer continues; no infinite loop; event N dies to DLQ, event N+1 processed."""
    rec: list[tuple[Any, ...]] = []
    monkeypatch.setattr(consumer_module, "_produce_dlq", lambda *a, **k: rec.append(("dlq",)))

    # event 1: always fails -> DLQ + retire; consumer continues
    session1 = _recording_session(rec)
    work(
        session=cast(Session, session1),
        consumer=CONSUMER,
        event_id=1,
        topic=TOPIC,
        key="posting:1",
        payload={"posting_id": "posting:1"},
        handler=lambda: (_ for _ in ()).throw(RuntimeError("x")),
        producer=cast(Producer, _RecordingProducer(rec)),
    )

    # event 2: succeeds -> consumer not stuck; no infinite loop
    session2 = _recording_session(rec)
    ok = {"n": 0}

    def good() -> None:
        ok["n"] += 1

    work(
        session=cast(Session, session2),
        consumer=CONSUMER,
        event_id=2,
        topic=TOPIC,
        key="posting:2",
        payload={"posting_id": "posting:2"},
        handler=good,
        producer=cast(Producer, _RecordingProducer(rec)),
    )
    assert ok["n"] == 1  # consumer continued to next event
    assert ("dlq",) in rec  # event 1 dead-lettered
    session2.commit.assert_called()  # event 2 committed


def test_success_path_commit_and_no_dlq() -> None:
    rec: list[tuple[Any, ...]] = []
    session = _recording_session(rec)
    work(
        session=cast(Session, session),
        consumer=CONSUMER,
        event_id=EVENT_ID,
        topic=TOPIC,
        key=KEY,
        payload=PAYLOAD,
        handler=lambda: None,
        producer=cast(Producer, _RecordingProducer(rec)),
    )
    session.commit.assert_called_once()
    session.rollback.assert_not_called()
    assert not any(e[0] == "produce" for e in rec)  # no DLQ on success
