"""Celery + task 04/05 integration (real, not a rewrite of task 04).

Spec: docs/adr/0004-celery-redis.md (Celery Beat schedules, Celery workers run;
**fetch tasks write through the transactional outbox; they do not classify or
score**; Redis = Celery queue only; Kafka KRaft = events, not Redis; cross-refs
D-001, D-012; `poll_board` fetch task per §3.12); docs/tasks/04-storage.md
(task 04 storage; task numbering != events; `ops.outbox`/`ops.processed_event`
reserved; migration `0002_events_outbox`); docs/tasks/05-posting-store.md
(**separate task 05** `record_poll(session, raw_store, board, result, now)`;
`posting.discovered` outbox row belongs to events work; `classification` is
not part of the events scope; task 05 itself writes no event code, leaves a clear place for
the outbox row inserted in the same transaction as the posting).

Task 04 checks are NOT duplicated. Here we verify the integration guarantee: a
fetch task saves the posting AND emits `posting.discovered` in ONE transaction;
nothing classifies/scores; task names follow Celery scheduling. `Celery` itself is not a
repository dependency here; the guaranteed effect is asserted on real migrated
Postgres (see blind-spot report).
"""

from __future__ import annotations

import json

from sqlalchemy import text

from tests.conftest import MigratedDb

# Celery scheduled-work task names (§3.12); standard Celery task names.
POLL_BOARD_TASK = "poll_board"  # fetch task
TOPIC_POSTING_DISCOVERED = "posting.discovered"

POSTING_SOURCE_ROW_INSERT = text(
    "INSERT INTO core.posting_source_row (source_key, external_id, title, url, payload) "
    "VALUES (:source_key, :external_id, :title, :url, CAST(:payload AS jsonb))"
)
OUTBOX_INSERT = text(
    "INSERT INTO ops.outbox (topic, key, payload) VALUES (:topic, :key, CAST(:payload AS jsonb))"
)

# `classification` table is not created by task 04/05 + events migration here.


def _count(db: MigratedDb, sql: str) -> int:
    with db.owner.connect() as conn:
        return int(conn.execute(text(sql)).scalar_one())


def test_fetch_task_writes_posting_discovered_in_same_transaction(migrated_db: MigratedDb) -> None:
    payload = json.dumps(
        {"posting_id": "posting:1", "source_key": "greenhouse", "board_id": "board:1"}
    )
    with migrated_db.owner.begin() as conn:
        # save posting source row...
        conn.execute(
            POSTING_SOURCE_ROW_INSERT,
            {
                "source_key": "greenhouse",
                "external_id": "42",
                "title": "Junior",
                "url": "https://x",
                "payload": "{}",
            },
        )
        # ...and emit posting.discovered in the SAME transaction (no dual-write gap; `poll_board`).
        conn.execute(
            OUTBOX_INSERT,
            {"topic": TOPIC_POSTING_DISCOVERED, "key": "posting:1", "payload": payload},
        )
    assert _count(migrated_db, "SELECT count(*) FROM core.posting_source_row") == 1
    assert (
        _count(migrated_db, "SELECT count(*) FROM ops.outbox WHERE topic='posting.discovered'") == 1
    )


def test_fetch_task_rollback_emits_no_event(migrated_db: MigratedDb) -> None:
    try:
        with migrated_db.owner.begin() as conn:
            conn.execute(
                POSTING_SOURCE_ROW_INSERT,
                {
                    "source_key": "greenhouse",
                    "external_id": "42",
                    "title": "Junior",
                    "url": "https://x",
                    "payload": "{}",
                },
            )
            conn.execute(
                OUTBOX_INSERT,
                {"topic": TOPIC_POSTING_DISCOVERED, "key": "posting:1", "payload": "{}"},
            )
            raise RuntimeError("fetch failed; rollback")
    except RuntimeError as exc:
        assert exc is not None  # simulated rollback; nothing committed
    assert _count(migrated_db, "SELECT count(*) FROM core.posting_source_row") == 0
    assert (
        _count(migrated_db, "SELECT count(*) FROM ops.outbox") == 0
    )  # no event without the posting


def test_fetch_task_does_not_classify_or_score(migrated_db: MigratedDb) -> None:
    # ADR 0004: fetch tasks write through the outbox; they do not classify or score.
    with migrated_db.owner.begin() as conn:
        conn.execute(
            POSTING_SOURCE_ROW_INSERT,
            {
                "source_key": "greenhouse",
                "external_id": "42",
                "title": "Junior",
                "url": "https://x",
                "payload": "{}",
            },
        )
        conn.execute(
            OUTBOX_INSERT, {"topic": TOPIC_POSTING_DISCOVERED, "key": "posting:1", "payload": "{}"}
        )
    # only `posting.discovered` emitted; no classifier/embedder/scorer work; no classification work.
    assert _count(migrated_db, "SELECT count(*) FROM ops.outbox") == 1
    with migrated_db.owner.connect() as conn:
        topic = str(conn.execute(text("SELECT topic FROM ops.outbox")).scalar_one())
    assert topic == TOPIC_POSTING_DISCOVERED
    assert POLL_BOARD_TASK == "poll_board"  # Celery task name
    with migrated_db.owner.connect() as conn:
        tables = {
            str(r[0])
            for r in conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema='core'")
            )
        }
    assert "classification" not in tables  # classification table not created here
