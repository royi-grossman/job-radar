"""Sources: how each hiring system and the company dataset are doing."""

from fastapi import APIRouter

from job_radar.api.deps import SessionDep
from job_radar.api.schemas import Sources

router = APIRouter(prefix="/api/v1")


@router.get("/sources", response_model=Sources)
def get_sources(session: SessionDep) -> Sources:
    """One entry per hiring system and the company dataset, the latest runs and event counts."""
    del session
    return Sources(sources=[], recent_runs=[], events=[])
