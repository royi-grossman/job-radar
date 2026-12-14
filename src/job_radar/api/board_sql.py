"""What the screens show of a board's latest run."""

import re
from collections.abc import Iterable
from typing import Final

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from job_radar.db.api import SourceRun

MAX_ERROR_LENGTH: Final = 300
# A Comeet address carries its API token in the query string; no screen may repeat it.
_SECRET = re.compile(r"(?i)\b(token|api_token|key|secret)=[^&\s'\")]+")


def clean_error(error: str | None) -> str | None:
    """A run's error text, safe to show: secrets in query strings hidden, length limited."""
    if not error:
        return None
    text = _SECRET.sub(r"\1=***", error).replace("\x00", "")
    return text if len(text) <= MAX_ERROR_LENGTH else text[: MAX_ERROR_LENGTH - 1] + "…"


def latest_errors(session: Session, board_ids: Iterable[int]) -> dict[int, str]:
    """For each board whose latest run failed, that run's error text (one statement)."""
    ids = list(board_ids)
    if not ids:
        return {}
    latest = (
        select(SourceRun.board_id, SourceRun.error)
        .where(SourceRun.board_id.in_(ids))
        .ext(distinct_on(SourceRun.board_id))
        .order_by(SourceRun.board_id, SourceRun.started_at.desc(), SourceRun.id.desc())
    )
    found: dict[int, str] = {}
    for board_id, error in session.execute(latest):
        if board_id is not None and (text := clean_error(error)) is not None:
            found[board_id] = text
    return found
