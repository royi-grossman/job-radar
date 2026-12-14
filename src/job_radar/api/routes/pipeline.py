"""Pipeline: outreach cards read from a local file."""

from fastapi import APIRouter
from sqlalchemy import select

from job_radar.api.deps import LocalDataDep, LogosDep, SessionDep
from job_radar.api.local_data import read_pipeline
from job_radar.api.schemas import (
    Pipeline,
    PipelineCard,
    PipelineContact,
    PipelinePosting,
    PipelineQuota,
)
from job_radar.db.api import Company, Posting

router = APIRouter(prefix="/api/v1")


@router.get("/pipeline", response_model=Pipeline)
def get_pipeline(session: SessionDep, logos: LogosDep, local_dir: LocalDataDep) -> Pipeline:
    """The cards of ``pipeline.json`` with their posting details; empty without the file.

    A card whose posting is not in the database is left out. Contacts show a role and a name only.
    """
    cards, quota = read_pipeline(local_dir)
    postings = {}
    if cards:
        postings = {
            row.id: row
            for row in session.execute(
                select(
                    Posting.id,
                    Posting.title,
                    Posting.url,
                    Posting.company_id,
                    Company.name.label("company_name"),
                    Company.company_number,
                )
                .outerjoin(Company, Company.id == Posting.company_id)
                .where(Posting.id.in_({card.posting_id for card in cards}))
            )
        }
    return Pipeline(
        cards=[
            PipelineCard(
                id=card.id,
                stage=card.stage,
                posting=PipelinePosting(
                    id=posting.id,
                    title=posting.title,
                    company_id=posting.company_id,
                    company_name=posting.company_name,
                    has_logo=logos.has(posting.company_number),
                    url=posting.url,
                ),
                contact=None
                if card.contact is None
                else PipelineContact(role=card.contact.role, name=card.contact.name),
                draft=card.draft,
                updated_at=card.updated_at,
                note=card.note,
            )
            for card in cards
            if (posting := postings.get(card.posting_id)) is not None
        ],
        quota=PipelineQuota(used=quota.used, limit=quota.limit),
    )
