"""``company.changed`` events, written in the sync batch's transaction: ids only."""

from collections.abc import Collection, Sequence

from sqlalchemy.orm import Session

from job_radar.companies.store import Retired, Stored
from job_radar.events.api import Topic, enqueue_many


def announce_companies(
    session: Session,
    stored: Sequence[Stored],
    retired: Sequence[Retired],
    board_changed: Collection[int],
) -> int:
    """Enqueue one ``company.changed`` event per created, changed or deleted company.

    A company counts as changed when a golden field or its board set changed.
    Returns the event count. The payload is ``company_id`` only; readers use the change log.
    """
    company_ids = [
        item.company_id
        for item in stored
        if item.created or item.fields or item.company_id in board_changed
    ]
    company_ids.extend(item.company_id for item in retired)
    ids = enqueue_many(
        session,
        Topic.COMPANY_CHANGED,
        [(cid, {"company_id": cid}) for cid in company_ids],
    )
    return len(ids)
