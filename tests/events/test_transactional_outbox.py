"""Transactional outbox: dual-write safety, payload, event_id, no PII.

Spec: docs/03-architecture.md §3.11 "The fix — the transactional outbox" + "The
cost" + §4.1 `ops.outbox`; docs/adr/0003-kafka-outbox.md; acceptance items 1,3.
Atomicity lives in Postgres; Kafka is never part of the transaction. No personal
data in events (ids only; no raw posting body; no personal-data keys); keys are
ids; payload jsonb is always json.dumps-able / valid JSON.
"""

from __future__ import annotations

import json

from sqlalchemy import text

from tests.conftest import MigratedDb

TOPIC_POSTING_DISCOVERED = "posting.discovered"

COMPANY_INSERT = text("INSERT INTO core.company (name) VALUES (:name)")
OUTBOX_INSERT = text(
    "INSERT INTO ops.outbox (topic, key, payload) VALUES (:topic, :key, CAST(:payload AS jsonb))"
)

# No personal data in events. PII / raw-body keys are forbidden.
FORBIDDEN_PII_KEYS: frozenset[str] = frozenset(
    {
        "name",
        "name_he",
        "legal_name_he",
        "email",
        "phone",
        "person",
        "person_ref",
        "name_enc",
        "profile_url_enc",
        "profile_url",
        "cv",
        "body",
        "body_text",
        "raw",
        "raw_body",
        "payload_body",
        "draft",
        "note",
        "note_used",
        "message_body",
        "apply_url",  # not needed; ids only
    }
)

OUTBOX_COLUMNS: frozenset[str] = frozenset(
    {"id", "topic", "key", "payload", "created_at", "published_at"}
)


def _outbox_count(db: MigratedDb) -> int:
    with db.owner.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM ops.outbox")).scalar_one())


def _company_count(db: MigratedDb) -> int:
    with db.owner.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM core.company")).scalar_one())


def test_business_write_and_outbox_row_commit_together(migrated_db: MigratedDb) -> None:
    payload = json.dumps({"posting_id": "posting:1", "company_id": "company:1"})
    with migrated_db.owner.begin() as conn:
        conn.execute(COMPANY_INSERT, {"name": "Acme"})
        conn.execute(
            OUTBOX_INSERT,
            {"topic": TOPIC_POSTING_DISCOVERED, "key": "posting:1", "payload": payload},
        )
    assert _company_count(migrated_db) == 1
    assert _outbox_count(migrated_db) == 1


def test_rollback_removes_outbox_row_and_business_write(migrated_db: MigratedDb) -> None:
    payload = json.dumps({"posting_id": "posting:1"})
    try:
        with migrated_db.owner.begin() as conn:
            conn.execute(COMPANY_INSERT, {"name": "Acme"})
            conn.execute(
                OUTBOX_INSERT,
                {"topic": TOPIC_POSTING_DISCOVERED, "key": "posting:1", "payload": payload},
            )
            raise RuntimeError("simulate failure before commit")
    except RuntimeError as exc:
        assert exc is not None  # simulated rollback; nothing committed
    # If the transaction rolls back, there is no row and no event.
    assert _company_count(migrated_db) == 0
    assert _outbox_count(migrated_db) == 0


def test_outbox_write_alone_in_transaction_rolls_back(migrated_db: MigratedDb) -> None:
    payload = json.dumps({"posting_id": "posting:1"})
    try:
        with migrated_db.owner.begin() as conn:
            conn.execute(
                OUTBOX_INSERT,
                {"topic": TOPIC_POSTING_DISCOVERED, "key": "posting:1", "payload": payload},
            )
            raise RuntimeError("rollback")
    except RuntimeError as exc:
        assert exc is not None  # simulated rollback; nothing committed
    assert _outbox_count(migrated_db) == 0


def test_event_id_equals_outbox_id_and_payload_is_jsonb(migrated_db: MigratedDb) -> None:
    event = {"posting_id": "posting:1", "company_id": "company:1", "source_key": "greenhouse"}
    payload_json = json.dumps(event)  # always json.dumps-able
    with migrated_db.owner.begin() as conn:
        returned_id = int(
            conn.execute(
                text(
                    "INSERT INTO ops.outbox (topic, key, payload) "
                    "VALUES (:topic, :key, CAST(:payload AS jsonb)) RETURNING id"
                ),
                {"topic": TOPIC_POSTING_DISCOVERED, "key": "posting:1", "payload": payload_json},
            ).scalar_one()
        )
        # payload jsonb round-trips; producer gets valid JSON.
        stored_text = str(
            conn.execute(
                text("SELECT payload::text FROM ops.outbox WHERE id = :id"), {"id": returned_id}
            ).scalar_one()
        )
        stored_type = str(
            conn.execute(
                text("SELECT jsonb_typeof(payload) FROM ops.outbox WHERE id = :id"),
                {"id": returned_id},
            ).scalar_one()
        )
    assert stored_type == "object"
    assert json.loads(stored_text) == event
    # re-dumping the stored value produces valid JSON
    assert json.dumps(json.loads(stored_text)) is not None
    assert json.loads(json.dumps(json.loads(stored_text))) == event
    assert returned_id > 0


def test_published_at_starts_null_and_key_is_an_id(migrated_db: MigratedDb) -> None:
    payload = json.dumps({"company_id": "company:1"})
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.outbox (topic, key, payload) "
                "VALUES ('company.changed', 'company:1', CAST(:p AS jsonb))"
            ),
            {"p": payload},
        )
    with migrated_db.owner.connect() as conn:
        published_at = conn.execute(
            text("SELECT published_at FROM ops.outbox ORDER BY id DESC LIMIT 1")
        ).scalar_one()
        key = str(
            conn.execute(text("SELECT key FROM ops.outbox ORDER BY id DESC LIMIT 1")).scalar_one()
        )
    assert published_at is None  # nullable; set only after successful publish by relay
    assert key == "company:1"  # key is the company or posting id


def test_no_personal_data_in_events(migrated_db: MigratedDb) -> None:
    # ids-only payloads: no PII keys, no raw posting body, no personal data; keys are ids.
    payloads: list[dict[str, str]] = [
        {"company_id": "company:1"},
        {"posting_id": "posting:1"},
        {"posting_id": "posting:1"},
        {"lead_id": "lead:1"},
        {"source_key": "greenhouse", "board_id": "board:1"},
    ]
    with migrated_db.owner.begin() as conn:
        for i, event in enumerate(payloads):
            conn.execute(
                OUTBOX_INSERT,
                {"topic": TOPIC_POSTING_DISCOVERED, "key": f"k:{i}", "payload": json.dumps(event)},
            )
    with migrated_db.owner.connect() as conn:
        rows = conn.execute(text("SELECT payload::text, key FROM ops.outbox")).all()
    assert rows
    for payload_text, key in rows:
        event = json.loads(str(payload_text))
        assert isinstance(event, dict)
        lowered = {str(k).lower() for k in event}
        assert not (lowered & FORBIDDEN_PII_KEYS), f"personal data in event payload keys: {lowered}"
        # keys are ids (no names / no free text / no raw body)
        key_text = str(key)
        assert "\n" not in key_text
        for forbidden in FORBIDDEN_PII_KEYS:
            assert forbidden not in key_text.lower()


def test_outbox_has_no_personal_data_columns(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.connect() as conn:
        columns = {
            str(row[0])
            for row in conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema='ops' AND table_name='outbox'"
                )
            )
        }
    assert columns == OUTBOX_COLUMNS
