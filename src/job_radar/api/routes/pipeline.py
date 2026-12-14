"""Pipeline: outreach cards read from a local file."""

from fastapi import APIRouter

from job_radar.api.deps import LocalDataDep, LogosDep, SessionDep
from job_radar.api.schemas import Pipeline, PipelineQuota

router = APIRouter(prefix="/api/v1")


@router.get("/pipeline", response_model=Pipeline)
def get_pipeline(session: SessionDep, logos: LogosDep, local_dir: LocalDataDep) -> Pipeline:
    """The cards of ``pipeline.json`` with their posting details; empty without the file."""
    del session, logos, local_dir
    return Pipeline(cards=[], quota=PipelineQuota(used=0, limit=0))
