"""Reading and storing a user's profile. The functions never commit; the caller's session does."""

import logging

from sqlalchemy import bindparam, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from job_radar.classify.api import DEFAULT_PROFILE, Profile, RoleFamily, Seniority
from job_radar.db.api import UserProfile

__all__ = ["effective_profile", "load_profile", "reset_profile", "save_profile"]

log = logging.getLogger(__name__)

_LOAD = select(
    UserProfile.target_families,
    UserProfile.seniority,
    UserProfile.min_years,
    UserProfile.max_years,
).where(UserProfile.user_id == bindparam("user_id"))
_RESET = delete(UserProfile).where(UserProfile.user_id == bindparam("user_id"))


def load_profile(session: Session, user_id: int) -> Profile | None:
    """The stored profile, or ``None`` when the user has not saved one (one query)."""
    row = session.execute(_LOAD, {"user_id": user_id}).one_or_none()
    if row is None:
        return None
    return Profile(
        target_families=frozenset(RoleFamily(f) for f in row.target_families),
        seniority=frozenset(Seniority(s) for s in row.seniority),
        min_years=row.min_years,
        max_years=row.max_years,
    )


def effective_profile(session: Session, user_id: int) -> Profile:
    """The stored profile, or the default one.

    A stored row that no longer makes a valid profile (an unknown family or level, say) is
    logged and replaced by the default, so one bad row cannot break every screen.
    """
    try:
        return load_profile(session, user_id) or DEFAULT_PROFILE
    except ValueError:
        log.warning("stored profile of user %d is not valid; using the default", user_id)
        return DEFAULT_PROFILE


def save_profile(session: Session, user_id: int, profile: Profile) -> None:
    """Create or replace the user's profile."""
    values = {
        "target_families": sorted(f.value for f in profile.target_families),
        "seniority": sorted(s.value for s in profile.seniority),
        "min_years": profile.min_years,
        "max_years": profile.max_years,
    }
    stmt = insert(UserProfile).values(user_id=user_id, **values)
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[UserProfile.user_id], set_={**values, "updated_at": func.now()}
        )
    )


def reset_profile(session: Session, user_id: int) -> None:
    """Forget the stored profile, so the default applies again."""
    session.execute(_RESET, {"user_id": user_id})
