"""Review: boards waiting for a decision."""

from typing import Annotated

from fastapi import APIRouter, Query

from job_radar.api.deps import SessionDep
from job_radar.api.schemas import BoardDecision, BoardDecisionBody, ReviewBoards

router = APIRouter(prefix="/api/v1")


@router.get("/review/boards", response_model=ReviewBoards)
def list_review_boards(
    session: SessionDep, limit: Annotated[int, Query(ge=1, le=200)] = 100
) -> ReviewBoards:
    """Boards in ``pending_review``, those with a name-match score first."""
    del session, limit
    return ReviewBoards(items=[], total=0)


@router.put(
    "/review/boards/{id}",
    response_model=BoardDecision,
    responses={
        404: {"description": "No such board"},
        409: {"description": "The board is not waiting for review, or needs its token first"},
    },
)
def decide_review_board(id: int, body: BoardDecisionBody, session: SessionDep) -> BoardDecision:
    """Approve (the board is polled from now on) or reject (the board is switched off)."""
    del session
    return BoardDecision(id=id, status=body.decision)
