"""The user's profile: what they are looking for, which decides fit and score."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from job_radar.api.deps import SessionDep, UserDep
from job_radar.api.schemas import ProfileOut
from job_radar.classify.api import DEFAULT_PROFILE, Profile
from job_radar.profiles.api import effective_profile, reset_profile, save_profile

router = APIRouter(prefix="/api/v1")

PROFILE_CHANGED = "profile.changed"


def _announce(request: Request, session: SessionDep) -> None:
    """Commit, then tell the open streams to refetch.

    Only the clients connected to this API replica hear it.
    """
    session.commit()
    request.app.state.hub.publish_local(PROFILE_CHANGED, {})


def _out(profile: Profile, *, is_default: bool) -> ProfileOut:
    return ProfileOut(
        target_families=sorted(f.value for f in profile.target_families),
        seniority=sorted(s.value for s in profile.seniority),
        min_years=profile.min_years,
        max_years=profile.max_years,
        is_default=is_default,
    )


@router.get("/profile", response_model=ProfileOut)
def get_profile(session: SessionDep, user_id: UserDep) -> ProfileOut:
    profile = effective_profile(session, user_id)
    return _out(profile, is_default=profile is DEFAULT_PROFILE)


@router.put("/profile", response_model=ProfileOut)
def put_profile(
    body: dict[str, Any], request: Request, session: SessionDep, user_id: UserDep
) -> ProfileOut:
    """Save the profile; keys left out take the default values."""
    try:
        profile = Profile.from_mapping(body)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    save_profile(session, user_id, profile)
    _announce(request, session)
    return _out(profile, is_default=False)


@router.delete("/profile", response_model=ProfileOut)
def delete_profile(request: Request, session: SessionDep, user_id: UserDep) -> ProfileOut:
    """Forget the saved profile; the default applies again."""
    reset_profile(session, user_id)
    _announce(request, session)
    return _out(DEFAULT_PROFILE, is_default=True)
