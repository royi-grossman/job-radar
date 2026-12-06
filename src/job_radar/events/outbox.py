"""Transactional outbox: events are written in the caller's transaction."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from job_radar.db.models import Outbox, ProcessedEvent
from job_radar.events.topics import Topic

__all__ = [
    "Outbox",
    "ProcessedEvent",
    "enqueue",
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
    """Write one ``ops.outbox`` row in the caller's transaction; flushes, never commits."""
    serialized = json.dumps(dict(payload))  # always; valid JSON; not double-encoded
    normalized: dict[str, Any] = json.loads(serialized)  # plain JSON-able data
    row = Outbox(topic=str(topic), key=_key_to_str(key), payload=normalized)
    session.add(row)
    session.flush()  # caller owns the transaction; no commit here
    return row
