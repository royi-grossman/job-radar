"""Builders shared by the postings unit tests."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, Company, Posting, PostingSourceRow
from job_radar.postings.api import PollResponse

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "feeds"
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def make_board(session: Session, ats: str = "greenhouse", token: str = "examplelabs") -> AtsBoard:
    company = Company(name=f"Company {token}")
    session.add(company)
    session.flush()
    board = AtsBoard(company_id=company.id, ats=ats, token=token, found_by="test")
    session.add(board)
    session.commit()
    return board


def job(
    external_id: int, title: str = "Backend Engineer", location: str = "Tel Aviv, Israel"
) -> Any:
    return {
        "id": external_id,
        "title": title,
        "location": {"name": location},
        "absolute_url": f"https://boards.example.com/examplelabs/jobs/{external_id}",
        "content": "&lt;p&gt;Build things&lt;/p&gt;",
        "updated_at": "2026-11-13T09:46:21-05:00",
    }


def gh_body(*jobs: Any) -> bytes:
    return json.dumps({"jobs": list(jobs)}).encode()


def ok(*jobs: Any, etag: str | None = None) -> PollResponse:
    return PollResponse(http_status=200, body=gh_body(*jobs), etag=etag)


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def source_rows(session: Session) -> dict[str, Any]:
    """The source rows by external id (re-read from the database)."""
    session.expire_all()
    rows = session.scalars(select(PostingSourceRow).order_by(PostingSourceRow.id))
    return {row.external_id: row for row in rows}


def golden_rows(session: Session) -> dict[str, Posting]:
    """The golden postings by the external id of their (only) source row."""
    session.expire_all()
    stmt = select(PostingSourceRow.external_id, Posting).join(
        Posting, Posting.id == PostingSourceRow.posting_id
    )
    return {row[0]: row[1] for row in session.execute(stmt)}
