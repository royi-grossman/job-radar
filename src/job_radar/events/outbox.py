"""Transactional outbox. [Seaglass]

``ops.outbox`` (and ``ops.processed_event``) are written in the caller's own
transaction; nothing here commits. ``enqueue`` writes one ``ops.outbox`` row;
``json.dumps`` is always applied; payload is valid JSON; ids only (no personal
data); ``key`` is an id. ``event_id`` == ``ops.outbox.id``. Relay reads
unpublished rows ordered by ``id``.

Re-exports ``Outbox`` / ``ProcessedEvent`` (defined in ``job_radar.db.models``).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from job_radar.db.models import Outbox, ProcessedEvent
from job_radar.events.topics import Topic

__all__ = [
    "Outbox",
    "ProcessedEvent",
    "enqueue",
    "read_unpublished",
    "unpublished",
]

# Payload is a JSON object (ids only; no personal data); always json.dumps-able.
Payload = Mapping[str, Any]


def _key_to_str(key: Any) -> str:
    """Keys are ids; always stored as text."""
    if isinstance(key, str):
        return key
    if isinstance(key, Topic):
        return key.value
    return str(key)


def enqueue(session: Session, *, topic: Topic | str, key: Any, payload: Payload) -> Outbox:
    """Write one ``ops.outbox`` row in the caller's transaction; flush, not commit.

    ``topic`` a known ``Topic`` or string; ``key`` an id; ``payload`` always
    serialized with ``json.dumps`` (must be JSON-able; ids only; no personal
    data). Raises ``TypeError`` if ``payload`` is not JSON-serializable.
    """
    serialized = json.dumps(dict(payload))  # always; valid JSON; not double-encoded
    normalized: dict[str, Any] = json.loads(serialized)  # plain JSON-able data
    row = Outbox(topic=str(topic), key=_key_to_str(key), payload=normalized)
    session.add(row)
    session.flush()  # caller owns the transaction; no commit here
    return row


def read_unpublished(session: Session, *, limit: int | None = None) -> list[Outbox]:
    """Unpublished rows (``published_at IS NULL``) ordered by ``id``."""
    stmt = select(Outbox).where(Outbox.published_at.is_(None)).order_by(Outbox.id)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt).all())


# Backwards-compatible alias name.
unpublished = read_unpublished
