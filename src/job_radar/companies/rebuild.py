"""``rebuild_companies``: repair the company records from the stored techmap payloads.

A sync skips files whose payload did not change, so it cannot repair a field that was read
wrongly. Nothing about the companies changed, so this writes no change rows and no events.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from job_radar.companies.models import InvalidCompanyFile, TechmapSyncError
from job_radar.companies.parse import parse_company_data
from job_radar.companies.repo import TechmapRepo
from job_radar.companies.store import SOURCE_KEY, golden_fields
from job_radar.companies.sync import BATCH_SIZE, sync_lock
from job_radar.db.api import Company, CompanySourceRow

log = logging.getLogger(__name__)


@dataclass(slots=True, frozen=True)
class CompanyRebuildSummary:
    """What one rebuild did."""

    checked: int
    updated: int
    invalid: int


def rebuild_companies(
    session: Session, repo: TechmapRepo, now: datetime, *, batch_size: int = BATCH_SIZE
) -> CompanyRebuildSummary:
    """Parse every current techmap source row again and update the golden fields that differ.

    One transaction per batch. Category names come from the existing clone, which is not
    fetched; without a clone it raises ``TechmapSyncError``. Boards are not touched. Runs
    under the sync's lock, so it raises ``SyncAlreadyRunning`` while a sync is running.
    """
    with sync_lock(session):
        if not repo.has_clone():
            raise TechmapSyncError(f"no techmap clone at {repo.path}; sync the companies first")
        categories = repo.categories()
        fields = golden_fields(sectors_known=bool(categories))
        query = (
            select(
                CompanySourceRow.id.label("row_id"),
                CompanySourceRow.source_ref,
                CompanySourceRow.payload,
                Company.id,
                Company.field_sources,
                *(getattr(Company, f) for f in fields),
            )
            .join(Company, Company.id == CompanySourceRow.company_id)
            .where(CompanySourceRow.source_key == SOURCE_KEY, CompanySourceRow.is_current)
            .order_by(CompanySourceRow.id)
            .limit(batch_size)
        )
        warned: set[str] = set()
        checked = updated = invalid = last_id = 0
        try:
            while rows := session.execute(query.where(CompanySourceRow.id > last_id)).all():
                changed: list[dict[str, object]] = []
                for row in rows:
                    try:
                        company = parse_company_data(
                            row.source_ref, row.payload, categories, warned=warned
                        )
                    except InvalidCompanyFile as exc:
                        invalid += 1
                        log.warning("skipping stored company %s: %s", row.source_ref, exc)
                        continue
                    values = {f: getattr(company, f) for f in fields}
                    if any(getattr(row, f) != value for f, value in values.items()):
                        changed.append(
                            {
                                "id": row.id,
                                "updated_at": now,
                                "field_sources": row.field_sources
                                | dict.fromkeys(fields, SOURCE_KEY),
                                **values,
                            }
                        )
                if changed:
                    session.execute(update(Company), changed)
                session.commit()
                checked += len(rows)
                updated += len(changed)
                last_id = rows[-1].row_id
        except BaseException:
            session.rollback()
            raise
    return CompanyRebuildSummary(checked=checked, updated=updated, invalid=invalid)
