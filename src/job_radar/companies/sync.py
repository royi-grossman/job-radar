"""``sync_techmap``: bring the database up to date with the techmap repository."""

import logging
from dataclasses import asdict, dataclass
from datetime import datetime
from itertools import batched

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from job_radar.companies.boards import switch_off_boards, sync_boards
from job_radar.companies.events import announce_companies
from job_radar.companies.models import (
    FileChange,
    InvalidCompanyFile,
    RepoSnapshot,
    TechmapCompany,
)
from job_radar.companies.parse import parse_company_file
from job_radar.companies.repo import TechmapRepo
from job_radar.companies.store import SOURCE_KEY, retire_companies, store_companies
from job_radar.db.api import CompanySourceRow, RunStatus, SourceCursor, SourceRun

log = logging.getLogger(__name__)

BATCH_SIZE = 500
_MAX_ERROR_LENGTH = 2000


@dataclass(slots=True, frozen=True)
class CompanySyncSummary:
    """What one sync did."""

    run_id: int
    head: str
    full: bool
    created: int
    changed: int
    unchanged: int
    deleted: int
    invalid: int
    boards_created: int
    boards_off: int
    board_conflicts: int


@dataclass(slots=True)
class _Counts:
    created: int = 0
    changed: int = 0
    unchanged: int = 0
    deleted: int = 0
    invalid: int = 0
    boards_created: int = 0
    boards_off: int = 0
    board_conflicts: int = 0


def _read_batch(
    repo: TechmapRepo, batch: tuple[tuple[FileChange, str], ...], counts: _Counts
) -> tuple[list[TechmapCompany], list[str]]:
    """Parse the batch's added and modified files, one at a time; list the deleted numbers."""
    parsed: list[TechmapCompany] = []
    deleted: list[str] = []
    for change, number in batch:
        if change is FileChange.DELETED:
            deleted.append(number)
            continue
        try:
            parsed.append(parse_company_file(number, repo.read(number)))
        except (InvalidCompanyFile, OSError) as exc:
            counts.invalid += 1
            log.warning("skipping company file %s: %s", number, exc)
    return parsed, deleted


def _apply_batch(
    session: Session,
    repo: TechmapRepo,
    batch: tuple[tuple[FileChange, str], ...],
    head: str,
    now: datetime,
    counts: _Counts,
) -> None:
    parsed, deleted = _read_batch(repo, batch, counts)
    stored, skipped = store_companies(session, parsed, head, now)
    counts.unchanged += skipped
    boards = sync_boards(session, stored)
    counts.boards_created += boards.created
    counts.boards_off += boards.off
    counts.board_conflicts += boards.conflicts
    for item in stored:
        if item.created:
            counts.created += 1
        elif item.fields or item.company_id in boards.changed_companies:
            counts.changed += 1
        else:
            counts.unchanged += 1
    retired = retire_companies(session, deleted, now)
    counts.deleted += len(retired)
    counts.boards_off += switch_off_boards(session, [item.company_id for item in retired])
    announce_companies(session, stored, retired, boards.changed_companies)


def _number_key(change: tuple[FileChange, str]) -> tuple[int, str]:
    return int(change[1]), change[1]


def _ordered_changes(session: Session, snapshot: RepoSnapshot) -> list[tuple[FileChange, str]]:
    """The snapshot's changes in ascending company-number order.

    After a full read, a company stored earlier whose file is gone counts as deleted.
    """
    changes = list(snapshot.changes)
    if snapshot.full:
        present = {number for _, number in changes}
        stored = session.scalars(
            select(CompanySourceRow.source_ref).where(
                CompanySourceRow.source_key == SOURCE_KEY, CompanySourceRow.is_current
            )
        )
        changes.extend((FileChange.DELETED, ref) for ref in stored if ref not in present)
    changes.sort(key=_number_key)
    return changes


def _save_cursor(session: Session, head: str, now: datetime) -> None:
    stmt = pg_insert(SourceCursor).values(source_key=SOURCE_KEY, cursor=head, updated_at=now)
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[SourceCursor.source_key],
            set_={"cursor": stmt.excluded.cursor, "updated_at": stmt.excluded.updated_at},
        )
    )


def sync_techmap(
    session: Session, repo: TechmapRepo, now: datetime, *, batch_size: int = BATCH_SIZE
) -> CompanySyncSummary:
    """Fetch the techmap repository and store what changed since the last sync.

    Commits on its own: the run row first, then one transaction per batch of files (its
    events included), then the finished run row. The cursor moves in the last batch's
    transaction, so only when every batch succeeded. If a batch fails, its writes roll back,
    the run is marked failed, the cursor stays and the error is raised. Every write is
    idempotent, so a repeat is safe.
    """
    run = SourceRun(source_key=SOURCE_KEY, started_at=now, status=RunStatus.RUNNING.value)
    session.add(run)
    session.commit()
    run_id = run.id
    counts = _Counts()
    try:
        cursor = session.get(SourceCursor, SOURCE_KEY)
        snapshot = repo.sync(cursor.cursor if cursor is not None else None)
        batches = list(batched(_ordered_changes(session, snapshot), batch_size))
        for index, batch in enumerate(batches):
            _apply_batch(session, repo, batch, snapshot.head, now, counts)
            if index == len(batches) - 1:
                _save_cursor(session, snapshot.head, now)
            session.commit()
        if not batches:
            _save_cursor(session, snapshot.head, now)
            session.commit()
    except Exception as exc:
        session.rollback()
        failed = session.get(SourceRun, run_id)
        if failed is not None:
            failed.status = RunStatus.FAILED.value
            failed.finished_at = now
            failed.error = str(exc)[:_MAX_ERROR_LENGTH]
            session.commit()
        raise
    finished = session.get(SourceRun, run_id)
    if finished is not None:
        finished.status = RunStatus.OK.value
        finished.finished_at = now
        finished.items_new = counts.created
        finished.items_changed = counts.changed
        finished.items_closed = counts.deleted
        session.commit()
    log.info("techmap sync %s: %s", snapshot.head, counts)
    return CompanySyncSummary(
        run_id=run_id, head=snapshot.head, full=snapshot.full, **asdict(counts)
    )
