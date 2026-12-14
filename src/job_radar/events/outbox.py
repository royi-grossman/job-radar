"""Transactional outbox: events are written in the caller's transaction."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final

from sqlalchemy import insert
from sqlalchemy.orm import Session

from job_radar.db.models import Outbox
from job_radar.events.topics import Topic
from job_radar.obs.api import current_traceparent

__all__ = ["ALLOWED_FIELDS", "PAYLOAD_VERSION", "enqueue", "enqueue_many"]

PAYLOAD_VERSION: Final = 1
ALLOWED_FIELDS: Final[frozenset[str]] = frozenset(
    {"posting_id", "company_id", "board_id", "source_key", "lead_id", "run_id"}
)
MAX_STRING_LENGTH: Final = 64


def _check_field(name: str, value: object) -> None:
    if name not in ALLOWED_FIELDS:
        raise ValueError(f"field {name!r} is not allowed in an event payload")
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return
    if isinstance(value, str):
        if len(value) > MAX_STRING_LENGTH:
            raise ValueError(f"field {name!r} is longer than {MAX_STRING_LENGTH} characters")
        return
    raise ValueError(f"field {name!r} must be an int, a short str or None")


def _row_values(
    topic: Topic, key: int | str, fields: Mapping[str, int | str | None], replay: bool
) -> dict[str, Any]:
    """Validate one event and build its ``ops.outbox`` column values."""
    if not isinstance(topic, Topic):
        raise TypeError(f"topic must be a Topic, got {type(topic).__name__}")
    if isinstance(key, bool) or not isinstance(key, int | str) or key == "":
        raise ValueError("key must be a non-empty str or an int")
    for name, value in fields.items():
        _check_field(name, value)
    return {
        "topic": topic.value,
        "key": str(key),
        "payload": {"v": PAYLOAD_VERSION, "replay": replay, **fields},
        # The trace this event belongs to, so the relay and the consumers can continue it.
        "trace_context": current_traceparent(),
    }


def enqueue(
    session: Session,
    topic: Topic,
    key: int | str,
    fields: Mapping[str, int | str | None],
    *,
    replay: bool = False,
) -> int:
    """Write one ``ops.outbox`` row in the caller's transaction and return its id.

    The id is the event id. The row is flushed, never committed; a rollback removes it.
    Nothing is written when the topic, key or fields are invalid.
    """
    row = Outbox(**_row_values(topic, key, fields, replay))
    session.add(row)
    session.flush()
    return row.id


def enqueue_many(
    session: Session,
    topic: Topic,
    events: Iterable[tuple[int | str, Mapping[str, int | str | None]]],
    *,
    replay: bool = False,
) -> list[int]:
    """Write many ``ops.outbox`` rows of one topic with one INSERT; return their ids in order.

    Same validation and payload as ``enqueue``. Every event is checked before anything is
    written, so one invalid event writes nothing.
    """
    rows = [_row_values(topic, key, fields, replay) for key, fields in events]
    if not rows:
        return []
    ids = session.scalars(insert(Outbox).returning(Outbox.id, sort_by_parameter_order=True), rows)
    return list(ids)
