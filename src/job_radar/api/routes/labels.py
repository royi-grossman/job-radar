"""Labelling: the next posting to label, saving or skipping a label and the progress."""

from fastapi import APIRouter, HTTPException, Response

from job_radar.api.deps import ClockDep, ProfileDep, SessionDep, UserDep, WeightsDep
from job_radar.api.routes.jobs import load_drawer
from job_radar.api.schemas import LabelBody, LabelNext, LabelProgressOut, SkipBody
from job_radar.labels.api import Label, LabelProgress, next_in_queue, progress, save_label, skip

router = APIRouter(prefix="/api/v1")


def _progress_out(value: LabelProgress) -> LabelProgressOut:
    return LabelProgressOut(
        labelled=value.labelled,
        labelled_hebrew=value.labelled_hebrew,
        target=value.target,
        target_hebrew=value.target_hebrew,
    )


@router.get(
    "/labels/next",
    response_model=LabelNext,
    responses={204: {"description": "Nothing left to label"}},
)
def get_next_label(
    session: SessionDep,
    user_id: UserDep,
    profile: ProfileDep,
    weights: WeightsDep,
    now: ClockDep,
) -> LabelNext | Response:
    """The next posting in the queue, shaped like the drawer, plus the progress."""
    posting_id = next_in_queue(session, user_id)
    drawer = (
        None
        if posting_id is None
        else load_drawer(session, user_id, posting_id, profile, weights, now)
    )
    if drawer is None:
        return Response(status_code=204)
    return LabelNext(posting=drawer, progress=_progress_out(progress(session, user_id)))


@router.get("/labels/progress", response_model=LabelProgressOut)
def get_label_progress(session: SessionDep, user_id: UserDep) -> LabelProgressOut:
    return _progress_out(progress(session, user_id))


@router.put("/labels/{posting_id}", response_model=LabelProgressOut)
def put_label(
    posting_id: int, body: LabelBody, session: SessionDep, user_id: UserDep
) -> LabelProgressOut:
    """Save (or replace) the user's verdict on a posting."""
    try:
        save_label(
            session,
            user_id,
            posting_id,
            Label(body.verdict, body.role_family.value, body.min_years),
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="posting not found") from None
    return _progress_out(progress(session, user_id))


@router.post("/labels/{posting_id}/skip", response_model=LabelProgressOut)
def post_label_skip(
    posting_id: int, body: SkipBody, session: SessionDep, user_id: UserDep
) -> LabelProgressOut:
    """Take a posting out of the queue without a verdict."""
    del body
    try:
        skip(session, user_id, posting_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="posting not found") from None
    return _progress_out(progress(session, user_id))
