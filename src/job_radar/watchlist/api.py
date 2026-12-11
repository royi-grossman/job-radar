"""Watching companies and postings. The functions never commit; the caller's session does."""

from sqlalchemy import bindparam, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from job_radar.db.api import Company, Posting, WatchedCompany, WatchedPosting

__all__ = ["watch_company", "watch_posting"]

_COMPANY_KNOWN = select(Company.id).where(Company.id == bindparam("company_id"))
_POSTING_KNOWN = select(Posting.id).where(Posting.id == bindparam("posting_id"))
_WATCH_COMPANY = (
    insert(WatchedCompany)
    .values(user_id=bindparam("user_id"), company_id=bindparam("company_id"))
    .on_conflict_do_nothing()
)
_UNWATCH_COMPANY = delete(WatchedCompany).where(
    WatchedCompany.user_id == bindparam("user_id"),
    WatchedCompany.company_id == bindparam("company_id"),
)
_WATCH_POSTING = (
    insert(WatchedPosting)
    .values(user_id=bindparam("user_id"), posting_id=bindparam("posting_id"))
    .on_conflict_do_nothing()
)
_UNWATCH_POSTING = delete(WatchedPosting).where(
    WatchedPosting.user_id == bindparam("user_id"),
    WatchedPosting.posting_id == bindparam("posting_id"),
)


def watch_company(session: Session, user_id: int, company_id: int, watched: bool) -> bool:
    """Start or stop watching a company; returns whether the user watches it now.

    Doing the same thing twice changes nothing. Raises ``LookupError`` for an unknown company.
    """
    params = {"user_id": user_id, "company_id": company_id}
    if session.scalar(_COMPANY_KNOWN, params) is None:
        raise LookupError(f"company {company_id} does not exist")
    session.execute(_WATCH_COMPANY if watched else _UNWATCH_COMPANY, params)
    return watched


def watch_posting(session: Session, user_id: int, posting_id: int, watched: bool) -> bool:
    """Start or stop watching a posting; returns whether the user watches it now.

    Doing the same thing twice changes nothing. Raises ``LookupError`` for an unknown posting.
    """
    params = {"user_id": user_id, "posting_id": posting_id}
    if session.scalar(_POSTING_KNOWN, params) is None:
        raise LookupError(f"posting {posting_id} does not exist")
    session.execute(_WATCH_POSTING if watched else _UNWATCH_POSTING, params)
    return watched
