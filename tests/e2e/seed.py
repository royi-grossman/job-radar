"""A small, invented data set for the browser tests.

Every company and role is made up. Times are relative to now, so the data never expires.
The browser tests state the numbers this file produces; change both together.
"""

from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import Engine

from tests.api.support import Seed, add_logo, days_ago, now
from tests.embed.support import angled, axis, put_posting_embedding, put_profile_embedding

HEBREW_TITLE = "מפתחת בקאנד זוטרה"
HEBREW_LOCATION = "תל אביב"
CV_MATCH_TITLE = "Frontend Developer"
CV_MATCH_REASON = "CV similarity 0.90"
WATCHED_COMPANY_TITLE = "Backend Developer, Payments"


def _body(phrase: str) -> tuple[str, int, int]:
    """A short posting text containing ``phrase``, with the phrase's offsets in it."""
    text = (
        f"Join our small team and build things that matter. We ask for {phrase}. Remote friendly."
    )
    start = text.index(phrase)
    return text, start, start + len(phrase)


def seed_database(engine: Engine, techmap: Path) -> None:
    """Fill a migrated database: 6 companies, 9 open postings in Israel, 2 boards to check."""
    seed = Seed(engine)
    started = days_ago(6)

    def company(name: str, number: str, domain: str, *, watched: bool = False) -> int:
        company_id = seed.company(name, domain=domain, number=number)
        add_logo(techmap, number)
        if watched:
            seed.watch_company(seed.owner_user(), company_id)
        return company_id

    def board(company_id: int, ats: str) -> int:
        board_id = seed.board(company_id, ats)
        seed.source_run(board_id, started)
        return board_id

    northwind = company("Northwind Labs", "900000001", "northwind-labs.example")
    lumen = company("Lumen Robotics", "900000002", "lumen-robotics.example")
    quartz = company("Quartz Analytics", "900000003", "quartz-analytics.example")
    harbor = company("Harbor Systems", "900000004", "harbor-systems.example", watched=True)
    willow = seed.company("Willow Health", domain="willow-health.example")
    pine = seed.company("Pine Logistics", domain="pine-logistics.example")
    greenhouse = board(northwind, "greenhouse")
    lever = board(lumen, "lever")
    comeet = board(quartz, "comeet")
    harbor_board = board(harbor, "greenhouse")
    # Two boards waiting for a decision, for the board check screen.
    seed.board(willow, "greenhouse", status="pending_review", match_score=0.93)
    seed.board(pine, "lever", status="pending_review", match_score=0.81)

    def posting(
        company_id: int,
        board_id: int,
        title: str,
        *,
        family: str,
        seniority: str = "entry",
        years: int | None = None,
        seen: datetime | None = None,
        phrase: str | None = None,
        location: str = "Tel Aviv, Israel",
        in_israel: bool = True,
        closed: bool = False,
    ) -> int:
        body, start, end = _body(phrase) if phrase else ("A role at an invented company.", 0, 0)
        posting_id = seed.posting(
            company_id,
            board_id=board_id,
            title=title,
            body=body,
            first_seen_at=seen or days_ago(2),
            location=location,
            in_israel=in_israel,
            closed=closed,
        )
        evidence = []
        if phrase:
            evidence = [
                {"fact": "min_years", "field": "body", "text": phrase, "start": start, "end": end}
            ]
        seed.facts(
            posting_id, role_family=family, seniority=seniority, min_years=years, evidence=evidence
        )
        return posting_id

    moment = now()
    posting(
        northwind, greenhouse, "Junior Backend Engineer",
        family="backend", years=1, seen=moment, phrase="1 year of experience",
    )  # fmt: skip
    posting(northwind, greenhouse, "Full Stack Developer", family="full_stack", years=0)
    posting(
        northwind, greenhouse, "Senior Backend Engineer",
        family="backend", seniority="senior", seen=days_ago(3),
    )  # fmt: skip
    cv_posting = posting(
        lumen, lever, CV_MATCH_TITLE,
        family="frontend", years=1, seen=moment, phrase="1 year of experience",
    )  # fmt: skip
    # Older than a week, so "New this week" differs from "Jobs found".
    posting(lumen, lever, "DevOps Engineer", family="devops", seen=days_ago(10))
    posting(lumen, lever, "QA Engineer", family="qa", seen=moment)
    posting(
        quartz, comeet, HEBREW_TITLE,
        family="backend", years=0, seen=days_ago(1), location=HEBREW_LOCATION,
    )  # fmt: skip
    posting(quartz, comeet, "Software Engineer", family="software_engineer", seniority="unknown")
    posting(
        quartz, comeet, "Backend Engineer (closed)",
        family="backend", years=0, closed=True, seen=days_ago(5),
    )  # fmt: skip
    posting(
        northwind, greenhouse, "Platform Engineer",
        family="backend", years=1, in_israel=False, location="Berlin, Germany",
    )  # fmt: skip
    posting(
        harbor, harbor_board, WATCHED_COMPANY_TITLE,
        family="backend", years=1, seen=days_ago(1),
    )  # fmt: skip

    # One posting is close to the CV, so its score has a CV match line.
    put_profile_embedding(engine, seed.owner_user(), axis())
    put_posting_embedding(engine, cv_posting, angled(0.90))
