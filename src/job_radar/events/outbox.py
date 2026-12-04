"""Transactional outbox (§3.11 5a, Q5).

``enqueue`` inserts an outbox row inside the caller's open transaction, so the
business change and its event row commit together — never one without the
other.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text


def enqueue(conn: Any, topic: str, key: str, payload: dict[str, Any] | str) -> int:
    """Insert an outbox row and return its id.

    The row is written inside ``conn``'s open transaction. ``published_at`` is
    NULL until the relay publishes the row.
    """
    result = conn.execute(
        text(
            "INSERT INTO ops.outbox (topic, key, payload) "
            "VALUES (:topic, :key, :payload) "
            "RETURNING id"
        ),
        {"topic": topic, "key": key, "payload": payload},
    )
    return int(result.scalar_one())
