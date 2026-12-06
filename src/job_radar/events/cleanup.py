"""Cleanup of the events tables. Both functions use the caller's session and never commit."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, text
from sqlalchemy.orm import Session

__all__ = ["delete_processed_events", "delete_published_outbox"]

_DELETE_PUBLISHED = text(
    "DELETE FROM ops.outbox WHERE published_at IS NOT NULL "
    "AND published_at < COALESCE(CAST(:now AS timestamptz), now()) - CAST(:age AS interval)"
)
_DELETE_PROCESSED = text("DELETE FROM ops.processed_event WHERE consumer = :consumer")


def delete_published_outbox(
    session: Session, *, older_than: timedelta = timedelta(days=7), now: datetime | None = None
) -> int:
    """Delete outbox rows that were published more than ``older_than`` ago; return the count.

    Rows that were never published are kept, however old they are. ``now`` defaults to the
    database clock.
    """
    result = session.execute(_DELETE_PUBLISHED, {"now": now, "age": older_than})
    return cast("CursorResult[Any]", result).rowcount


def delete_processed_events(session: Session, consumer: str) -> int:
    """Delete every ``processed_event`` row of one consumer version; return the count."""
    result = session.execute(_DELETE_PROCESSED, {"consumer": consumer})
    return cast("CursorResult[Any]", result).rowcount
