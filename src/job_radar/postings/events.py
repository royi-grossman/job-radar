"""Events written to the outbox in the poll's transaction (D-021, D-023): ids only."""

from collections.abc import Mapping, Sequence

from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard
from job_radar.events.api import Topic, enqueue, enqueue_many
from job_radar.feeds.api import Posting as FeedPosting
from job_radar.postings.golden import NewGolden


def announce_discovered(
    session: Session,
    board: AtsBoard,
    postings: Sequence[FeedPosting],
    created: Mapping[str, NewGolden],
) -> tuple[int, ...]:
    """Enqueue ``posting.discovered`` for each new golden posting in Israel; return their ids.

    Postings outside Israel are stored but not announced, so they cost no classifier work.
    """
    announced = [
        created[posting.external_id].posting_id
        for posting in postings
        if posting.external_id in created and created[posting.external_id].in_israel
    ]
    enqueue_many(
        session,
        Topic.POSTING_DISCOVERED,
        [
            (
                posting_id,
                {
                    "posting_id": posting_id,
                    "company_id": board.company_id,
                    "board_id": board.id,
                    "source_key": board.ats,
                },
            )
            for posting_id in announced
        ],
    )
    return tuple(announced)


def announce_run(session: Session, board: AtsBoard, run_id: int) -> None:
    """Enqueue one ``source.run`` event for a finished run, whatever its status."""
    enqueue(
        session,
        Topic.SOURCE_RUN,
        run_id,
        {"run_id": run_id, "board_id": board.id, "source_key": board.ats},
    )
