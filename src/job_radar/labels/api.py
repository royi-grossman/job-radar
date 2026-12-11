"""Golden labels and the queue of postings still to label.

The functions never commit; the caller's session does.
"""

from dataclasses import dataclass
from typing import Final

from sqlalchemy import Boolean, Integer, Text, bindparam, case, cast, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.sql.base import Executable

from job_radar.classify.api import RoleFamily
from job_radar.db.api import GoldenLabel, Posting, PostingFacts

__all__ = [
    "HEBREW_TARGET",
    "LABEL_TARGET",
    "Label",
    "LabelProgress",
    "next_in_queue",
    "progress",
    "save_label",
    "skip",
]

LABEL_TARGET: Final = 60
HEBREW_TARGET: Final = 25
_VERDICTS: Final = frozenset({"fit", "unfit", "unclear"})
_SKIPPED: Final = "skipped"
_ROLE_FAMILIES: Final = frozenset(family.value for family in RoleFamily)


@dataclass(slots=True, frozen=True)
class Label:
    """One verdict the user gives a posting."""

    verdict: str
    role_family: str
    min_years: int | None = None

    def __post_init__(self) -> None:
        if self.verdict not in _VERDICTS:
            raise ValueError(f"verdict must be one of fit, unfit, unclear, got {self.verdict!r}")
        if self.role_family not in _ROLE_FAMILIES:
            raise ValueError(f"unknown role family {self.role_family!r}")
        if self.min_years is not None and (isinstance(self.min_years, bool) or self.min_years < 0):
            raise ValueError(f"min_years must be zero or more, got {self.min_years!r}")


@dataclass(slots=True, frozen=True)
class LabelProgress:
    """How many postings the user has labelled (skips do not count)."""

    labelled: int
    labelled_hebrew: int
    target: int = LABEL_TARGET
    target_hebrew: int = HEBREW_TARGET


_TEXT = func.concat(Posting.title, " ", Posting.body_text)
_HEBREW_LETTERS = func.length(func.regexp_replace(_TEXT, "[^\u05d0-\u05ea]", "", "g"))
_LATIN_LETTERS = func.length(func.regexp_replace(_TEXT, "[^A-Za-z]", "", "g"))
_IS_HEBREW = _HEBREW_LETTERS > _LATIN_LETTERS

_PROGRESS = (
    select(
        func.count().label("labelled"),
        func.count().filter(_IS_HEBREW).label("labelled_hebrew"),
    )
    .select_from(GoldenLabel)
    .join(Posting, Posting.id == GoldenLabel.posting_id)
    .where(GoldenLabel.user_id == bindparam("user_id"), GoldenLabel.verdict != _SKIPPED)
)
_ALREADY_SEEN = (
    select(GoldenLabel.posting_id)
    .where(GoldenLabel.user_id == bindparam("user_id"), GoldenLabel.posting_id == Posting.id)
    .exists()
)
_NEXT = (
    select(Posting.id)
    .join(PostingFacts, PostingFacts.posting_id == Posting.id)
    .where(Posting.closed_at.is_(None), Posting.in_israel.is_(True), ~_ALREADY_SEEN)
    .order_by(
        # Hebrew postings first, until enough Hebrew labels exist.
        case((bindparam("hebrew_first", type_=Boolean), cast(_IS_HEBREW, Integer)), else_=0).desc(),
        # A stable shuffle: the same order on every call, not tied to a company or board.
        func.md5(func.concat(cast(bindparam("user_id"), Text), ":", cast(Posting.id, Text))),
        Posting.id,
    )
    .limit(1)
)
_SAVE = insert(GoldenLabel).values(
    user_id=bindparam("user_id"),
    posting_id=bindparam("posting_id"),
    verdict=bindparam("verdict"),
    role_family=bindparam("role_family"),
    min_years=bindparam("min_years"),
)
_SAVE_REPLACING = _SAVE.on_conflict_do_update(
    index_elements=[GoldenLabel.user_id, GoldenLabel.posting_id],
    set_={
        "verdict": _SAVE.excluded.verdict,
        "role_family": _SAVE.excluded.role_family,
        "min_years": _SAVE.excluded.min_years,
        "labelled_at": func.now(),
    },
)
_SAVE_KEEPING = _SAVE.on_conflict_do_nothing()
_POSTING_KNOWN = select(Posting.id).where(Posting.id == bindparam("posting_id"))


def _write(session: Session, statement: Executable, params: dict[str, object]) -> None:
    if session.scalar(_POSTING_KNOWN, {"posting_id": params["posting_id"]}) is None:
        raise LookupError(f"posting {params['posting_id']} does not exist")
    session.execute(statement, params)


def save_label(session: Session, user_id: int, posting_id: int, label: Label) -> None:
    """Store the user's verdict on a posting; labelling it again replaces the old one."""
    _write(
        session,
        _SAVE_REPLACING,
        {
            "user_id": user_id,
            "posting_id": posting_id,
            "verdict": label.verdict,
            "role_family": label.role_family,
            "min_years": label.min_years,
        },
    )


def skip(session: Session, user_id: int, posting_id: int) -> None:
    """Take a posting out of the queue without a verdict (an existing label is kept)."""
    _write(
        session,
        _SAVE_KEEPING,
        {
            "user_id": user_id,
            "posting_id": posting_id,
            "verdict": _SKIPPED,
            "role_family": None,
            "min_years": None,
        },
    )


def progress(session: Session, user_id: int) -> LabelProgress:
    """How many postings the user has labelled so far; skips are not counted."""
    row = session.execute(_PROGRESS, {"user_id": user_id}).one()
    return LabelProgress(labelled=row.labelled, labelled_hebrew=row.labelled_hebrew)


def next_in_queue(session: Session, user_id: int) -> int | None:
    """The next posting to label, or None when the queue is empty.

    Only open Israeli postings with facts that the user has neither labelled nor skipped.
    Hebrew postings come first until HEBREW_TARGET Hebrew labels exist.
    """
    hebrew_first = progress(session, user_id).labelled_hebrew < HEBREW_TARGET
    return session.scalar(_NEXT, {"user_id": user_id, "hebrew_first": hebrew_first})
