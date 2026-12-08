"""``company.changed`` events, written in the sync batch's transaction: ids only."""

from collections.abc import Sequence

from sqlalchemy.orm import Session

from job_radar.companies.store import SOURCE_KEY, Retired, Stored
from job_radar.events.api import Topic, enqueue_many


def announce_companies(
    session: Session, stored: Sequence[Stored], retired: Sequence[Retired]
) -> int:
    """Enqueue one ``company.changed`` event per created, changed or deleted company.

    Companies whose golden fields did not change are not announced. Returns the event count.
    The payload carries ids only (``company_id`` and ``source_key``).
    """
    company_ids = [item.company_id for item in stored if item.created or item.fields]
    company_ids.extend(item.company_id for item in retired)
    ids = enqueue_many(
        session,
        Topic.COMPANY_CHANGED,
        [(cid, {"company_id": cid, "source_key": SOURCE_KEY}) for cid in company_ids],
    )
    return len(ids)
