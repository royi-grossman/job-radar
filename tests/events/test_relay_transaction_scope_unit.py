"""[Seaglass] Own unit tests for relay transaction scope (no Docker/Kafka/Postgres).

Proves, with a recording fake connection + ``MagicMock(spec=Session)``:
caller session is NOT committed / rolled back / read inside its transaction;
each relay DB effect runs in its own short scoped transaction on a separate
connection; read committed applied where safe; ``engine`` honored
(``engine or session``); ``session`` path preserved; ``limit``; ORDER BY id;
``published_at`` set only AFTER ``_produce`` success; publish failure leaves
NULL (no loss; at-least-once); ``_produce`` correct event_id/topic/key/payload.
Not an acceptance test; acceptance tests are not edited.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from confluent_kafka import KafkaException, Producer
from sqlalchemy import create_engine
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from job_radar.events import relay

# ----------------------------------------------------------------- fakes


class _FakeResult:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self) -> list[object]:
        return self._rows


class _FakeTxn:
    def __init__(self, rec: list[str]) -> None:
        self._rec = rec

    def __enter__(self) -> None:
        self._rec.append("scope:begin")

    def __exit__(self, *exc: object) -> None:
        self._rec.append("scope:commit")


class _FakeConn:
    """Records calls; never a real DB; context-manager; own short scope."""

    def __init__(self, rec: list[str], rows: list[object], dialect_name: str) -> None:
        self._rec = rec
        self._rows = rows
        self.dialect = SimpleNamespace(name=dialect_name)

    def __enter__(self) -> _FakeConn:
        self._rec.append("conn:open")
        return self

    def __exit__(self, *exc: object) -> None:
        self._rec.append("conn:close")

    def execution_options(self, **kw: object) -> _FakeConn:
        self._rec.append(f"execution_options:{kw}")
        return self

    def begin(self) -> _FakeTxn:
        return _FakeTxn(self._rec)

    def execute(self, stmt: object, params: object = None) -> _FakeResult:
        self._rec.append(f"execute:{stmt!s}|{params}")
        return _FakeResult(self._rows)


class _FakeRow:
    def __init__(self, mapping: dict[str, object]) -> None:
        self._mapping = mapping


class _FakeProducer:
    def __init__(self, rec: list[str]) -> None:
        self._rec = rec

    def produce(
        self,
        topic: str,
        value: bytes | None = None,
        key: bytes | None = None,
        headers: object = None,
        **_kw: object,
    ) -> None:
        self._rec.append(f"produce:{topic}|{key!r}|{value!r}")

    def flush(self, timeout: float | None = None) -> int:
        self._rec.append(f"flush:{timeout}")
        return 0


def _fake_engine(
    monkeypatch: pytest.MonkeyPatch,
    rec: list[str],
    rows: list[object],
    *,
    dialect_name: str = "postgresql",
) -> Engine:
    eng = create_engine("sqlite://")  # real Engine; connect patched; no real DB touched
    conn = _FakeConn(rec, rows, dialect_name)
    monkeypatch.setattr(eng, "connect", lambda *a: conn)
    return eng


def _row(oid: int, topic: str = "posting.discovered", key: str = "posting:1") -> _FakeRow:
    return _FakeRow(
        {
            "id": oid,
            "topic": topic,
            "key": key,
            "payload_json": f'{{"posting_id": "posting:{oid}"}}',
        }
    )


def _session(eng: Engine) -> MagicMock:
    session = MagicMock(spec=Session)
    session.get_bind.return_value = eng
    return session


# ------------------------------------------------- scoped txn / read committed


def test_fetch_unpublished_read_committed_short_scope_ordered_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [_row(1)])
    rows = relay._fetch_unpublished(eng, 7)
    assert len(rows) == 1
    sql_events = [e for e in rec if e.startswith("execute:")]
    assert any("published_at IS NULL ORDER BY id" in e for e in sql_events)
    assert any("FROM ops.outbox" in e for e in sql_events)
    assert any("LIMIT 7" in e for e in sql_events)
    assert any("READ COMMITTED" in e for e in rec)  # read committed explicit on postgresql
    assert rec.index("scope:begin") < rec.index("scope:commit")  # short scoped read txn
    assert rec[0] == "conn:open" and rec[-1] == "conn:close"


def test_fetch_unpublished_no_limit_when_none(monkeypatch: pytest.MonkeyPatch) -> None:
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [])
    relay._fetch_unpublished(eng, None)
    assert not any("LIMIT" in e for e in rec if e.startswith("execute:"))


def test_apply_read_committed_postgresql_explicit() -> None:
    rec: list[str] = []
    conn = _FakeConn(rec, [], "postgresql")
    relay._apply_read_committed(cast(Connection, conn))
    assert any("READ COMMITTED" in e for e in rec)


def test_apply_read_committed_not_forced_on_unsupported_dialect() -> None:
    rec: list[str] = []
    conn = _FakeConn(rec, [], "sqlite")
    relay._apply_read_committed(cast(Connection, conn))
    assert rec == []  # not forced where backend rejects it; default left in place


def test_mark_published_own_short_txn_separate_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [])
    relay._mark_published(eng, 42)
    sql_events = [e for e in rec if e.startswith("execute:")]
    assert any("UPDATE ops.outbox SET published_at = now()" in e for e in sql_events)
    assert any("{'id': 42}" in e for e in sql_events)
    assert rec.index("scope:begin") < rec.index("scope:commit")
    assert rec[0] == "conn:open" and rec[-1] == "conn:close"


# ------------------------------------------------------------- source resolution


def test_source_engine_preserves_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = create_engine("sqlite://")
    assert relay._source_engine(eng) is eng


def test_source_engine_unwraps_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = create_engine("sqlite://")
    conn = MagicMock(spec=Connection)
    conn.engine = eng
    assert relay._source_engine(cast(Connection, conn)) is eng


def test_source_engine_unwraps_session_bind(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = create_engine("sqlite://")
    session = _session(eng)
    assert relay._source_engine(cast(Session, session)) is eng


def test_source_engine_session_bound_to_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = create_engine("sqlite://")
    conn = MagicMock(spec=Connection)
    conn.engine = eng
    session = MagicMock(spec=Session)
    session.get_bind.return_value = conn
    assert relay._source_engine(cast(Session, session)) is eng


# ----------------------------------------------------- relay_once behaviour


def test_relay_once_engine_honored_over_session(monkeypatch: pytest.MonkeyPatch) -> None:
    rec: list[str] = []
    session_eng = _fake_engine(monkeypatch, rec, [])
    explicit_eng = _fake_engine(monkeypatch, rec, [])
    seen: dict[str, object] = {}

    def spy_fetch(source: object, limit: object) -> list[object]:
        seen["source"] = source
        seen["limit"] = limit
        return []

    monkeypatch.setattr(relay, "_fetch_unpublished", spy_fetch)
    n = relay.relay_once(
        cast(Session, _session(session_eng)),
        engine=explicit_eng,  # honored, not ignored
        producer=cast(Producer, _FakeProducer(rec)),
        limit=5,
        some_extra_kwarg="tolerated",  # **_extra
    )
    assert n == 0
    assert seen["source"] is explicit_eng  # engine or session
    assert seen["limit"] == 5


def test_relay_once_session_path_preserved_when_no_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [])
    session = _session(eng)
    seen: dict[str, object] = {}

    def spy_fetch(source: object, limit: object) -> list[object]:
        seen["source"] = source
        return []

    monkeypatch.setattr(relay, "_fetch_unpublished", spy_fetch)
    relay.relay_once(cast(Session, session), producer=cast(Producer, _FakeProducer(rec)))
    assert seen["source"] is session  # session preserved; source=session


def test_relay_once_does_not_commit_or_touch_caller_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [_row(1)])
    session = _session(eng)
    monkeypatch.setattr(relay, "_produce", lambda *a, **k: None)
    n = relay.relay_once(cast(Session, session), producer=cast(Producer, _FakeProducer(rec)))
    assert n == 1
    session.commit.assert_not_called()  # no commit on caller
    session.rollback.assert_not_called()  # no rollback on caller
    session.execute.assert_not_called()  # reads/marks on own connections, not caller-uncommitted
    session.flush.assert_not_called()


def test_relay_once_published_at_only_after_produce_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [_row(1), _row(2)])
    session = _session(eng)
    marked: list[int] = []

    def fake_produce(producer: object, topic: str, key: bytes, value: bytes, event_id: int) -> None:
        rec.append(f"produce:{event_id}")
        if event_id == 1:
            raise KafkaException("broker down")  # publish failure for row 1

    def fake_mark(source: object, oid: object) -> None:
        marked.append(int(cast(int, oid)))
        rec.append(f"mark_published:{oid}")

    monkeypatch.setattr(relay, "_produce", fake_produce)
    monkeypatch.setattr(relay, "_mark_published", fake_mark)

    n = relay.relay_once(cast(Session, session), producer=cast(Producer, _FakeProducer(rec)))

    assert marked == [2]  # row 1 publish failed -> published_at stays NULL; not marked
    assert n == 1  # row 1 not counted; no loss (retryable next pass); row 2 ok
    # published_at set only AFTER produce success for that row
    assert rec.index("produce:2") < rec.index("mark_published:2")
    assert "mark_published:1" not in rec  # failed publish -> not marked
    assert "produce:1" in rec  # attempted


def test_relay_once_produce_correct_event_id_topic_key_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [_row(11, topic="company.changed", key="company:9")])
    session = _session(eng)
    captured: dict[str, Any] = {}

    def fake_produce(producer: object, topic: str, key: bytes, value: bytes, event_id: int) -> None:
        captured.update(topic=topic, key=key, value=value, event_id=event_id)

    monkeypatch.setattr(relay, "_produce", fake_produce)
    monkeypatch.setattr(relay, "_mark_published", lambda source, oid: None)
    relay.relay_once(cast(Session, session), producer=cast(Producer, _FakeProducer(rec)))

    assert captured["event_id"] == 11  # event_id == ops.outbox.id
    assert captured["topic"] == "company.changed"
    assert captured["key"] == b"company:9"  # key id bytes
    assert captured["value"] == b'{"posting_id": "posting:11"}'  # valid JSON, not double-encoded
    # no PII added
    assert b"email" not in captured["value"] and b"name" not in captured["value"]


def test_relay_once_produce_failure_leaves_row_unpublished_no_loss(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [_row(1)])
    session = _session(eng)
    marked: list[int] = []
    monkeypatch.setattr(
        relay, "_produce", lambda *a, **k: (_ for _ in ()).throw(KafkaException("x"))
    )
    monkeypatch.setattr(relay, "_mark_published", lambda source, oid: marked.append(int(oid)))
    n = relay.relay_once(cast(Session, session), producer=cast(Producer, _FakeProducer(rec)))
    assert n == 0 and marked == []  # published_at stays NULL; no loss; not marked


def test_relay_once_already_published_skipped_and_ordered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [])  # query filters published_at IS NULL
    session = _session(eng)
    monkeypatch.setattr(relay, "_produce", lambda *a, **k: None)
    n = relay.relay_once(cast(Session, session), producer=cast(Producer, _FakeProducer(rec)))
    assert n == 0
    assert any("published_at IS NULL ORDER BY id" in e for e in rec if e.startswith("execute:"))


def test_relay_once_limit_honored(monkeypatch: pytest.MonkeyPatch) -> None:
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [])
    session = _session(eng)
    relay.relay_once(cast(Session, session), producer=cast(Producer, _FakeProducer(rec)), limit=3)
    assert any("LIMIT 3" in e for e in rec if e.startswith("execute:"))


def test_relay_once_real_produce_flush_undelivered_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_produce requires flush(timeout) + undelivered == 0 before marking."""
    rec: list[str] = []
    eng = _fake_engine(monkeypatch, rec, [_row(1)])
    session = _session(eng)
    marked: list[int] = []
    monkeypatch.setattr(relay, "_mark_published", lambda source, oid: marked.append(int(oid)))
    producer = _FakeProducer(rec)  # real _produce used
    n = relay.relay_once(cast(Session, session), producer=cast(Producer, producer))
    assert n == 1 and marked == [1]
    assert any(e.startswith("flush:") for e in rec)  # flush(timeout=...) called
    assert any(e.startswith("produce:posting.discovered") for e in rec)
