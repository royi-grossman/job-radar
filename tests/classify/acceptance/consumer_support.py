"""Helpers for the classifier consumer and facts store tests."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from job_radar.classify.api import (
    Evidence,
    Facts,
    Field,
    PostingForClassify,
    RulesStage,
    run_chain,
)
from job_radar.events.api import Event, Topic

COMPANY_ID_KEY = "company_id"
ENVELOPE_KEYS = frozenset({"v", "replay"})


def add_company(owner: Engine, name: str = "Acme") -> int:
    with owner.begin() as conn:
        return int(
            conn.execute(
                text("INSERT INTO core.company (name) VALUES (:n) RETURNING id"), {"n": name}
            ).scalar_one()
        )


def add_posting(owner: Engine, title: str, body: str = "", company_id: int | None = None) -> int:
    with owner.begin() as conn:
        return int(
            conn.execute(
                text(
                    "INSERT INTO core.posting (company_id, title, url, body_text) "
                    "VALUES (:c, :t, :u, :b) RETURNING id"
                ),
                {"c": company_id, "t": title, "u": "https://example.test/job", "b": body},
            ).scalar_one()
        )


def set_body(owner: Engine, posting_id: int, body: str) -> None:
    with owner.begin() as conn:
        conn.execute(
            text("UPDATE core.posting SET body_text = :b WHERE id = :i"),
            {"b": body, "i": posting_id},
        )


def discovered(posting_id: int, company_id: int | None, event_id: int = 1) -> Event:
    return Event(
        event_id=event_id,
        topic=Topic.POSTING_DISCOVERED,
        key=str(posting_id),
        payload={"v": 1, "replay": False, "posting_id": posting_id, "company_id": company_id},
        timestamp_ms=0,
        replay=False,
    )


def expected_facts(title: str, body: str) -> Facts:
    return run_chain(PostingForClassify(title=title, body_text=body), [RulesStage()])


def run_handler(engine: Engine, handler: Any, event: Event) -> None:
    """Run a handler in its own transaction, committed (as the runner does)."""
    with Session(engine) as session:
        handler(session, event)
        session.commit()


def facts_rows(engine: Engine) -> list[Mapping[str, Any]]:
    with engine.connect() as conn:
        return [
            dict(row._mapping)
            for row in conn.execute(text("SELECT * FROM core.posting_facts ORDER BY posting_id"))
        ]


def facts_row(engine: Engine, posting_id: int) -> Mapping[str, Any]:
    (row,) = [r for r in facts_rows(engine) if r["posting_id"] == posting_id]
    return row


def classified_payloads(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT payload FROM ops.outbox WHERE topic = 'posting.classified' ORDER BY id")
        )
        return [dict(row[0]) for row in rows]


def classified_keys(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT key FROM ops.outbox WHERE topic = 'posting.classified' ORDER BY id")
        )
        return [str(row[0]) for row in rows]


def evidence_of(row: Mapping[str, Any]) -> tuple[Evidence, ...]:
    return tuple(
        Evidence(
            fact=item["fact"],
            field=Field(item["field"]),
            start=item["start"],
            end=item["end"],
            text=item["text"],
        )
        for item in row["evidence"]
    )


def assert_row_equals(row: Mapping[str, Any], facts: Facts) -> None:
    assert row["role_family"] == facts.role_family.value
    assert row["min_years"] == facts.min_years
    assert row["seniority"] == facts.seniority.value
    assert row["method"] == facts.method.value
    assert row["rules_version"] == facts.version
    assert evidence_of(row) == facts.evidence
