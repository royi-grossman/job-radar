"""Request dependencies: the database session, the current user and their profile."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from job_radar.classify.api import Profile
from job_radar.companies.api import LogoIndex
from job_radar.profiles.api import effective_profile
from job_radar.score.api import DEFAULT_WEIGHTS, ScoreWeights

__all__ = [
    "ClockDep",
    "LocalDataDep",
    "LogosDep",
    "ProfileDep",
    "SessionDep",
    "UserDep",
    "WeightsDep",
    "clock",
    "current_profile",
    "current_user",
    "current_weights",
    "get_session",
    "local_data_dir",
    "logo_index",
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
SessionDep = Annotated[Session, Depends(get_session, scope="function")]


def current_profile(session: SessionDep, user_id: UserDep) -> Profile:
    """What this user is looking for: their stored profile, else the default (one query)."""
    return effective_profile(session, user_id)


def current_weights(user_id: UserDep) -> ScoreWeights:
    """The score weights of this user (one place to change when they are stored)."""
    del user_id
    return DEFAULT_WEIGHTS


def logo_index(request: Request) -> LogoIndex:
    """Which companies have a logo in the techmap clone (read once per process)."""
    index: LogoIndex = request.app.state.logos
    return index


def local_data_dir(request: Request) -> Path:
    """The folder of local, git-ignored files (model insights, the outreach pipeline)."""
    folder: Path = request.app.state.local_data_dir
    return folder


LogosDep = Annotated[LogoIndex, Depends(logo_index)]
LocalDataDep = Annotated[Path, Depends(local_data_dir)]
ClockDep = Annotated[datetime, Depends(clock)]
ProfileDep = Annotated[Profile, Depends(current_profile)]
WeightsDep = Annotated[ScoreWeights, Depends(current_weights)]
