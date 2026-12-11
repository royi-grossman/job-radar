"""Request dependencies: the database session, the current user and their profile."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from job_radar.classify.api import DEFAULT_PROFILE, Profile
from job_radar.score.api import DEFAULT_WEIGHTS, ScoreWeights

__all__ = [
    "ClockDep",
    "ProfileDep",
    "SessionDep",
    "UserDep",
    "WeightsDep",
    "clock",
    "current_profile",
    "current_user",
    "current_weights",
    "get_session",
]


def clock() -> datetime:
    """The current time (aware, UTC). Every "now" an endpoint uses comes from here."""
    return datetime.now(UTC)


def get_session(request: Request) -> Iterator[Session]:
    """One session per request: committed when the endpoint returns, rolled back on an error."""
    with request.app.state.session_factory() as session:
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise


def current_user(request: Request) -> int:
    """The id of the user making the request.

    There is one user until logins exist; its id is read once at startup. Every per-user query
    takes its user from here.
    """
    user_id: int = request.app.state.user_id
    return user_id


UserDep = Annotated[int, Depends(current_user)]


def current_profile(user_id: UserDep) -> Profile:
    """What this user is looking for (one place to change when profiles are stored)."""
    del user_id
    return DEFAULT_PROFILE


def current_weights(user_id: UserDep) -> ScoreWeights:
    """The score weights of this user (one place to change when they are stored)."""
    del user_id
    return DEFAULT_WEIGHTS


ClockDep = Annotated[datetime, Depends(clock)]
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
ProfileDep = Annotated[Profile, Depends(current_profile)]
WeightsDep = Annotated[ScoreWeights, Depends(current_weights)]
