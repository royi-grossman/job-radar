"""Store techmap companies: source row versions, the golden company and its change log."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from job_radar.companies.models import TechmapCompany
from job_radar.db.api import Company, CompanyChange, CompanySourceRow

log = logging.getLogger(__name__)

SOURCE_KEY = "techmap"
# The golden fields techmap fills, in the order they are written.
GOLDEN_FIELDS: tuple[str, ...] = (
    "name",
    "category",
    "size",
    "domain",
    "careers_url",
    "is_active",
)
_FIELD_SOURCES = dict.fromkeys(GOLDEN_FIELDS, SOURCE_KEY)


def golden_fields(*, sectors_known: bool) -> tuple[str, ...]:
    """The golden fields to compare and overwrite; without sector names, not the sector."""
    if sectors_known:
        return GOLDEN_FIELDS
    return tuple(f for f in GOLDEN_FIELDS if f != "category")


@dataclass(slots=True, frozen=True)
class Stored:
    """A company whose file was saved as a new source row version.

    ``created`` is true for a new golden company; ``fields`` names the golden fields
    that changed (empty when only other parts of the file changed).
    """

    company_id: int
    company: TechmapCompany
    created: bool
    fields: tuple[str, ...]


@dataclass(slots=True, frozen=True)
class Retired:
    """A company whose file was deleted upstream."""

    company_id: int
    fields: tuple[str, ...]


def _text(value: object) -> str | None:
    """A field value as stored in ``company_change``."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _change_rows(
    changes: Mapping[int, Mapping[str, tuple[object, object]]], now: datetime
) -> list[dict[str, object]]:
    return [
        {
            "company_id": company_id,
            "source_key": SOURCE_KEY,
            "field": field,
            "old_value": _text(old),
            "new_value": _text(new),
            "at": now,
        }
        for company_id, fields in changes.items()
        for field, (old, new) in fields.items()
    ]


def store_companies(
    session: Session,
    parsed: Sequence[TechmapCompany],
    version: str,
    now: datetime,
    *,
    sectors_known: bool = True,
) -> tuple[list[Stored], int]:
    """Save parsed companies; returns those that got a new version, and how many were skipped.

    A company whose file equals its current source row is skipped. With ``sectors_known``
    false the stored sector of an existing company is kept. Never commits.
    """
    if not parsed:
        return [], 0
    numbers = [company.company_number for company in parsed]
    current = {
        row.source_ref: row
        for row in session.execute(
            select(
                CompanySourceRow.id, CompanySourceRow.source_ref, CompanySourceRow.payload
            ).where(
                CompanySourceRow.source_key == SOURCE_KEY,
                CompanySourceRow.is_current,
                CompanySourceRow.source_ref.in_(numbers),
            )
        )
    }
    todo = [
        company
        for company in parsed
        if (row := current.get(company.company_number)) is None or row.payload != company.payload
    ]
    if not todo:
        return [], len(parsed)
    existing = {
        row.company_number: row
        for row in session.execute(
            select(
                Company.id, Company.company_number, *(getattr(Company, f) for f in GOLDEN_FIELDS)
            ).where(Company.company_number.in_([company.company_number for company in todo]))
        )
    }
    updatable = golden_fields(sectors_known=sectors_known)
    field_changes: dict[str, tuple[str, ...]] = {}
    for company in todo:
        row = existing.get(company.company_number)
        if row is not None:
            field_changes[company.company_number] = tuple(
                f for f in updatable if getattr(row, f) != getattr(company, f)
            )
    to_write = [
        company
        for company in todo
        if company.company_number not in existing or field_changes[company.company_number]
    ]
    ids = {number: row.id for number, row in existing.items()}
    ids.update(_upsert_golden(session, to_write, updatable, now))
    stale = [
        current[company.company_number].id for company in todo if company.company_number in current
    ]
    if stale:
        session.execute(
            update(CompanySourceRow)
            .where(CompanySourceRow.id.in_(stale))
            .values(is_current=False)
            .execution_options(synchronize_session=False)
        )
    session.execute(
        insert(CompanySourceRow),
        [
            {
                "company_id": ids[company.company_number],
                "source_key": SOURCE_KEY,
                "source_ref": company.company_number,
                "version": version,
                "payload": dict(company.payload),
                "seen_at": now,
                "is_current": True,
            }
            for company in todo
        ],
    )
    stored: list[Stored] = []
    logged: dict[int, dict[str, tuple[object, object]]] = {}
    for company in todo:
        number = company.company_number
        company_id = ids[number]
        fields = field_changes.get(number, ())
        stored.append(Stored(company_id, company, number not in existing, fields))
        if fields:
            row = existing[number]
            logged[company_id] = {f: (getattr(row, f), getattr(company, f)) for f in fields}
    changes = _change_rows(logged, now)
    if changes:
        session.execute(insert(CompanyChange), changes)
    return stored, len(parsed) - len(todo)


def _upsert_golden(
    session: Session,
    companies: Sequence[TechmapCompany],
    updatable: tuple[str, ...],
    now: datetime,
) -> dict[str, int]:
    """Insert or update the golden rows in one statement; returns ids by company number."""
    if not companies:
        return {}
    stmt = pg_insert(Company).values(
        [
            {
                "company_number": company.company_number,
                **{f: getattr(company, f) for f in GOLDEN_FIELDS},
                "field_sources": _FIELD_SOURCES,
                "first_seen_at": now,
                "updated_at": now,
            }
            for company in companies
        ]
    )
    upsert = stmt.on_conflict_do_update(
        index_elements=[Company.company_number],
        set_={
            **{f: getattr(stmt.excluded, f) for f in updatable},
            "field_sources": Company.field_sources.op("||")(stmt.excluded.field_sources),
            "updated_at": stmt.excluded.updated_at,
        },
    ).returning(Company.id, Company.company_number)
    return {str(number): company_id for company_id, number in session.execute(upsert)}


def retire_companies(session: Session, numbers: Sequence[str], now: datetime) -> list[Retired]:
    """Handle deleted files: end the current source rows and mark the companies inactive.

    Numbers without a current source row (never stored, or already retired) are ignored.
    """
    if not numbers:
        return []
    rows = session.execute(
        select(CompanySourceRow.id, CompanySourceRow.company_id).where(
            CompanySourceRow.source_key == SOURCE_KEY,
            CompanySourceRow.is_current,
            CompanySourceRow.source_ref.in_(numbers),
        )
    ).all()
    if not rows:
        return []
    session.execute(
        update(CompanySourceRow)
        .where(CompanySourceRow.id.in_([row.id for row in rows]))
        .values(is_current=False)
        .execution_options(synchronize_session=False)
    )
    company_ids = [row.company_id for row in rows]
    active_rows = session.execute(
        select(Company.id, Company.is_active).where(
            Company.id.in_(company_ids), Company.is_active.is_not(False)
        )
    ).all()
    active = {row.id: row.is_active for row in active_rows}
    if active:
        session.execute(
            update(Company)
            .where(Company.id.in_(list(active)))
            .values(
                is_active=False,
                field_sources=Company.field_sources.op("||")({"is_active": SOURCE_KEY}),
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        session.execute(
            insert(CompanyChange),
            _change_rows({cid: {"is_active": (old, False)} for cid, old in active.items()}, now),
        )
    return [Retired(cid, ("is_active",) if cid in active else ()) for cid in company_ids]
