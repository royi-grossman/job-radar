"""Reads postings for the classifier and writes their facts to ``core.posting_facts``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import bindparam, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.sql import func

from job_radar.classify.models import (
    Evidence,
    Facts,
    Field,
    Method,
    PostingForClassify,
    RoleFamily,
    Seniority,
)
from job_radar.db.api import Posting, PostingFacts

__all__ = ["StoredPosting", "load_facts", "load_posting", "load_stored_posting", "save_facts"]

_FACTS: Final = PostingFacts.__table__
_COMPARED: Final = ("role_family", "min_years", "seniority", "method", "evidence", "rules_version")

_SELECT_POSTING: Final = select(Posting.title, Posting.body_text, Posting.company_id).where(
    Posting.id == bindparam("posting_id")
)
_SELECT_FACTS: Final = select(
    _FACTS.c.role_family,
    _FACTS.c.min_years,
    _FACTS.c.seniority,
    _FACTS.c.method,
    _FACTS.c.evidence,
    _FACTS.c.rules_version,
).where(_FACTS.c.posting_id == bindparam("posting_id"))

_UPSERT_BASE: Final = insert(PostingFacts).values(
    posting_id=bindparam("posting_id"),
    role_family=bindparam("role_family"),
    min_years=bindparam("min_years"),
    seniority=bindparam("seniority"),
    method=bindparam("method"),
    evidence=bindparam("evidence", type_=_FACTS.c.evidence.type),
    rules_version=bindparam("rules_version"),
)
# A row that already holds the same facts is left alone, so `classified_at` stays and
# RETURNING gives nothing: that is how a change is told from a repeat.
_UPSERT: Final = _UPSERT_BASE.on_conflict_do_update(
    index_elements=[_FACTS.c.posting_id],
    set_={
        **{name: _UPSERT_BASE.excluded[name] for name in _COMPARED},
        "classified_at": func.now(),
    },
    where=tuple_(*(_FACTS.c[name] for name in _COMPARED)).is_distinct_from(
        tuple_(*(_UPSERT_BASE.excluded[name] for name in _COMPARED))
    ),
).returning(_FACTS.c.posting_id)


@dataclass(slots=True, frozen=True)
class StoredPosting:
    """A posting as the classifier reads it, with the company its events name."""

    posting: PostingForClassify
    company_id: int | None


def load_stored_posting(session: Session, posting_id: int) -> StoredPosting | None:
    """The posting's title, body and company, or None when no such posting exists."""
    row = session.execute(_SELECT_POSTING, {"posting_id": posting_id}).first()
    if row is None:
        return None
    return StoredPosting(PostingForClassify(row.title, row.body_text), row.company_id)


def load_posting(session: Session, posting_id: int) -> PostingForClassify | None:
    """The posting's title and body, or None when no such posting exists."""
    stored = load_stored_posting(session, posting_id)
    return None if stored is None else stored.posting


def _evidence_json(evidence: tuple[Evidence, ...]) -> list[dict[str, Any]]:
    return [
        {"fact": e.fact, "field": e.field.value, "start": e.start, "end": e.end, "text": e.text}
        for e in evidence
    ]


def save_facts(session: Session, posting_id: int, facts: Facts) -> bool:
    """Store the facts; True when the row is new or any stored fact differs.

    `classified_at` moves only in that case.
    """
    params = {
        "posting_id": posting_id,
        "role_family": facts.role_family.value,
        "min_years": facts.min_years,
        "seniority": facts.seniority.value,
        "method": facts.method.value,
        "evidence": _evidence_json(facts.evidence),
        "rules_version": facts.version,
    }
    return session.execute(_UPSERT, params).first() is not None


def load_facts(session: Session, posting_id: int) -> Facts | None:
    """The stored facts of a posting, or None when it has none."""
    row = session.execute(_SELECT_FACTS, {"posting_id": posting_id}).first()
    if row is None:
        return None
    return Facts(
        RoleFamily(row.role_family),
        row.min_years,
        Seniority(row.seniority),
        Method(row.method),
        tuple(
            Evidence(e["fact"], Field(e["field"]), e["start"], e["end"], e["text"])
            for e in row.evidence
        ),
        row.rules_version,
    )
