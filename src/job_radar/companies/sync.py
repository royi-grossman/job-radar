"""``sync_techmap``: bring the database up to date with the techmap repository."""

import logging
from dataclasses import asdict, dataclass
from datetime import datetime
from itertools import batched

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from job_radar.companies.boards import switch_off_boards, sync_boards
from job_radar.companies.events import announce_companies
from job_radar.companies.models import FileChange, InvalidCompanyFile, TechmapCompany
from job_radar.companies.parse import parse_company_file
from job_radar.companies.repo import TechmapRepo
from job_radar.companies.store import SOURCE_KEY, retire_companies, store_companies
from job_radar.db.api import RunStatus, SourceCursor, SourceRun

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
    for item in stored:
        if item.created:
            counts.created += 1
        elif item.fields:
            counts.changed += 1
        else:
            counts.unchanged += 1
    boards = sync_boards(session, stored)
    counts.boards_created += boards.created
    counts.boards_off += boards.off
    counts.board_conflicts += boards.conflicts
    retired = retire_companies(session, deleted, now)
    counts.deleted += len(retired)
    counts.boards_off += switch_off_boards(session, [item.company_id for item in retired])
    announce_companies(session, stored, retired)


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

    Commits: one transaction per batch of files, and one for the run row. The cursor moves
    only after every batch committed; if a batch fails, the run is marked failed, the cursor
    stays, and the error is raised. Every write is idempotent, so a repeat is safe.
    """
    run = SourceRun(source_key=SOURCE_KEY, started_at=now, status=RunStatus.RUNNING.value)
    session.add(run)
    session.commit()
    run_id = run.id
    counts = _Counts()
    try:
        cursor = session.get(SourceCursor, SOURCE_KEY)
        snapshot = repo.sync(cursor.cursor if cursor is not None else None)
        for batch in batched(snapshot.changes, batch_size):
            _apply_batch(session, repo, batch, snapshot.head, now, counts)
            session.commit()
        _save_cursor(session, snapshot.head, now)
        finished = session.get(SourceRun, run_id)
        if finished is None:
            raise LookupError(f"run {run_id} disappeared")
        finished.status = RunStatus.OK.value
        finished.finished_at = now
        finished.items_new = counts.created
        finished.items_changed = counts.changed
        finished.items_closed = counts.deleted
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
    log.info("techmap sync %s: %s", snapshot.head, counts)
    return CompanySyncSummary(
        run_id=run_id, head=snapshot.head, full=snapshot.full, **asdict(counts)
    )
