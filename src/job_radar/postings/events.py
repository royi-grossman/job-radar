"""Events written to the outbox in the poll's transaction: ids only."""

from collections.abc import Collection, Mapping, Sequence

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, Posting, PostingFacts, PostingSourceRow
from job_radar.events.api import Topic, enqueue, enqueue_many
from job_radar.feeds.api import Posting as FeedPosting
from job_radar.postings.golden import NewGolden


def announce_discovered(
    session: Session,
    board: AtsBoard,
    postings: Sequence[FeedPosting],
    created: Mapping[str, NewGolden],
    new_ids: Collection[str],
) -> tuple[int, ...]:
    """Enqueue ``posting.discovered`` for each source row inserted in this run.

    A stored row that only got its golden posting now (``posting_id`` was empty) is not new.
    A posting outside Israel is marked as a replay: the classifier reads it, but the live
    stream leaves it out. Returns the golden posting ids of the postings in Israel.
    """
    new = [created[p.external_id] for p in postings if p.external_id in new_ids]
    in_israel = tuple(golden.posting_id for golden in new if golden.in_israel)
    abroad = tuple(golden.posting_id for golden in new if not golden.in_israel)
    for posting_ids, replay in ((in_israel, False), (abroad, True)):
        enqueue_many(
            session,
            Topic.POSTING_DISCOVERED,
            [
                (posting_id, _discovered(posting_id, board.company_id, board.id, board.ats))
                for posting_id in posting_ids
            ],
            replay=replay,
        )
    return in_israel


def announce_unclassified(session: Session) -> int:
    """Enqueue a replayed ``posting.discovered`` for every open posting that has no facts.

    Returns how many. Running it again before the classifier has caught up only makes the
    classifier read those postings twice.
    """
    rows = session.execute(
        select(
            Posting.id, Posting.company_id, PostingSourceRow.board_id, PostingSourceRow.source_key
        )
        .distinct(Posting.id)
        .join(PostingSourceRow, PostingSourceRow.posting_id == Posting.id)
        .where(
            Posting.closed_at.is_(None),
            ~exists().where(PostingFacts.posting_id == Posting.id),
        )
        .order_by(Posting.id, PostingSourceRow.id)
    ).all()
    enqueue_many(
        session,
        Topic.POSTING_DISCOVERED,
        [
            (row.id, _discovered(row.id, row.company_id, row.board_id, row.source_key))
            for row in rows
        ],
        replay=True,
    )
    return len(rows)


def _discovered(
    posting_id: int, company_id: int | None, board_id: int | None, source_key: str
) -> dict[str, int | str | None]:
    return {
        "posting_id": posting_id,
        "company_id": company_id,
        "board_id": board_id,
        "source_key": source_key,
    }


def announce_run(session: Session, board: AtsBoard, run_id: int) -> None:
    """Enqueue one ``source.run`` event for a finished run, whatever its status."""
    enqueue(
        session,
        Topic.SOURCE_RUN,
        run_id,
        {"run_id": run_id, "board_id": board.id, "source_key": board.ats},
    )
