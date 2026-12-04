"""Transactional outbox (§3.11 5a, Q5).

``enqueue`` inserts an outbox row inside the caller's open transaction, so the
business change and its event row commit together — never one without the
other. ``payload`` is serialized to JSON before being sent to the driver, so
both ``dict`` and ``str`` values are accepted.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text


def enqueue(conn: Any, topic: str, key: str, payload: dict[str, Any] | str) -> int:
    """Insert an outbox row and return its id.

    The row is written inside ``conn``'s open transaction. ``published_at`` is
    NULL until the relay publishes the row.
    """
    payload_value: str | dict[str, Any] = payload
    if isinstance(payload_value, dict):
        payload_value = json.dumps(payload_value)
    result = conn.execute(
        text(
            "INSERT INTO ops.outbox (topic, key, payload) "
            "VALUES (:topic, :key, :payload) "
            "RETURNING id"
        ),
        {"topic": topic, "key": key, "payload": payload_value},
    )
    return int(result.scalar_one())
