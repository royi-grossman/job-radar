import logging

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from job_radar.db.api import AtsBoard
from job_radar.scheduler.api import resume_paused_boards
from tests.scheduler.unit.helpers import NOW, SETTINGS, add_board, ago


def status_of(session: Session, board_id: int) -> str:
    session.expire_all()
    return session.scalars(select(AtsBoard.status).where(AtsBoard.id == board_id)).one()


def test_a_board_paused_for_over_a_day_comes_back(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    board = add_board(session, status="paused", last_polled_at=ago(hours=25))
    assert resume_paused_boards(session_factory, lambda: NOW, SETTINGS) == 1
    assert status_of(session, board) == "ok"


def test_a_board_paused_a_moment_ago_stays_paused(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    board = add_board(session, status="paused", last_polled_at=ago(hours=2))
    assert resume_paused_boards(session_factory, lambda: NOW, SETTINGS) == 0
    assert status_of(session, board) == "paused"


def test_a_paused_board_that_was_never_polled_goes_back_to_review(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    board = add_board(session, status="paused")
    assert resume_paused_boards(session_factory, lambda: NOW, SETTINGS) == 1
    assert status_of(session, board) == "pending_review"


@pytest.mark.parametrize("status", ["off", "pending_review", "ok", "stale", "unhealthy"])
def test_boards_that_are_not_paused_are_left_alone(
    session: Session, session_factory: sessionmaker[Session], status: str
) -> None:
    board = add_board(session, status=status, last_polled_at=ago(days=5))
    assert resume_paused_boards(session_factory, lambda: NOW, SETTINGS) == 0
    assert status_of(session, board) == status


def test_the_count_and_ids_are_logged(
    session: Session,
    session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    first = add_board(session, token="a", status="paused")
    second = add_board(session, token="b", status="paused")
    with caplog.at_level(logging.INFO):
        resume_paused_boards(session_factory, lambda: NOW, SETTINGS)
    assert f"resumed 2 paused boards: [{first}, {second}]" in caplog.text
