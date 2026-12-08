"""Helpers for the record_poll acceptance tests.

Only public interfaces are used: ``job_radar.postings.api`` and the other modules' ``api``
modules. Database state is read back through the owner engine with plain SQL, so a test
never looks at what the session under test still holds in memory.
"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, BoardStatus, BoardTier, Company
from job_radar.feeds.api import PARSERS, Ats
from job_radar.feeds.api import Posting as FeedPosting
from job_radar.postings.api import PollResponse, PollSummary, record_poll
from job_radar.rawstore.api import LocalRawStore
from tests.conftest import ROOT, MigratedDb

FEEDS = ROOT / "tests" / "fixtures" / "feeds"
FILES = {
    Ats.GREENHOUSE: "greenhouse_jobs.json",
    Ats.COMEET: "comeet_positions.json",
    Ats.LEVER: "lever_postings.json",
}
ID_KEY = {Ats.GREENHOUSE: "id", Ats.COMEET: "uid", Ats.LEVER: "id"}
TITLE_KEY = {Ats.GREENHOUSE: "title", Ats.COMEET: "name", Ats.LEVER: "text"}
ALL_ATS = tuple(Ats)
CONTENT_FIELDS = (
    "title",
    "location",
    "url",
    "apply_url",
    "body_text",
    "department",
    "published_at",
)

NOW = datetime(2026, 12, 8, 10, 0, 0, 123456, tzinfo=UTC)


def at(hours: int) -> datetime:
    """``NOW`` plus some hours (every poll in a test gets its own, later, ``now``)."""
    return NOW + timedelta(hours=hours)


# ------------------------------------------------------------------ feed bodies


def load(ats: Ats) -> Any:
    return json.loads((FEEDS / FILES[ats]).read_text(encoding="utf-8"))


def dump(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


def jobs(ats: Ats, data: Any) -> list[dict[str, Any]]:
    return data["jobs"] if ats is Ats.GREENHOUSE else data  # type: ignore[no-any-return]


def with_jobs(ats: Ats, new_jobs: list[dict[str, Any]]) -> Any:
    return {"jobs": new_jobs} if ats is Ats.GREENHOUSE else new_jobs


def fixture_body(ats: Ats, *, clean: bool = False) -> bytes:
    """The fixture file as bytes; ``clean`` drops the entry that has no id (and so no warning)."""
    data = load(ats)
    if clean:
        data = with_jobs(ats, [j for j in jobs(ats, data) if j.get(ID_KEY[ats]) is not None])
    return dump(data)


def external_id(ats: Ats, job: dict[str, Any]) -> str:
    return str(job[ID_KEY[ats]])


def edited(
    ats: Ats, change: Callable[[list[dict[str, Any]]], None], *, clean: bool = True
) -> bytes:
    """The fixture with ``change`` applied to its job list (a fresh copy every call)."""
    data = load(ats)
    items = jobs(ats, data)
    if clean:
        items = [j for j in items if j.get(ID_KEY[ats]) is not None]
        data = with_jobs(ats, items)
    change(items)
    return dump(data)


def without(ats: Ats, *missing: str) -> bytes:
    """The clean fixture minus the jobs with these external ids."""
    drop = set(missing)
    data = with_jobs(
        ats,
        [
            j
            for j in jobs(ats, load(ats))
            if j.get(ID_KEY[ats]) is not None and external_id(ats, j) not in drop
        ],
    )
    return dump(data)


def empty_body(ats: Ats) -> bytes:
    return dump(with_jobs(ats, []))


def set_title(ats: Ats, job: dict[str, Any], title: str) -> None:
    job[TITLE_KEY[ats]] = title


def set_location(ats: Ats, job: dict[str, Any], location: str) -> None:
    """Set the location text so that the parsed ``location`` is exactly ``location``."""
    if ats is Ats.GREENHOUSE or ats is Ats.COMEET:
        job["location"] = {"name": location}
    else:
        job["categories"]["location"] = location
        job.pop("country", None)


def parse(ats: Ats, body: bytes) -> list[FeedPosting]:
    return list(PARSERS[ats].parse("examplelabs", body))


def many_greenhouse(count: int, location: str, title: str = "Engineer") -> bytes:
    template = load(Ats.GREENHOUSE)["jobs"][0]
    template.pop("data_compliance", None)
    items = []
    for number in range(count):
        job = json.loads(json.dumps(template))
        job["id"] = 10_000 + number
        job["title"] = f"{title} {number}"
        job["absolute_url"] = f"https://boards.example.com/examplelabs/jobs/{10_000 + number}"
        job["location"] = {"name": location}
        items.append(job)
    return dump({"jobs": items})


# ------------------------------------------------------------------ responses


def ok(body: bytes, etag: str | None = None) -> PollResponse:
    return PollResponse(200, body=body, etag=etag)


NOT_MODIFIED = PollResponse(304)


# ------------------------------------------------------------------ environment


@dataclass(slots=True)
class Env:
    """A migrated database (``radar_core`` engine to act, owner engine to look) and a raw store."""

    db: MigratedDb
    store: LocalRawStore

    # ---- arrange

    def new_board(
        self,
        ats: Ats = Ats.GREENHOUSE,
        token: str = "examplelabs",
        *,
        status: BoardStatus = BoardStatus.OK,
        tier: BoardTier = BoardTier.NORMAL,
        etag: str | None = None,
        failures: int = 0,
        newest_posting_at: datetime | None = None,
    ) -> int:
        with Session(self.db.core) as session:
            company = Company(name=f"Company of {token}")
            session.add(company)
            session.flush()
            board = AtsBoard(
                company_id=company.id,
                ats=ats.value,
                token=token,
                found_by="test",
                status=status.value,
                tier=tier.value,
                etag=etag,
                consecutive_failures=failures,
                newest_posting_at=newest_posting_at,
            )
            session.add(board)
            session.flush()
            board_id = board.id
            session.commit()
        return board_id

    # ---- act

    def poll(self, board_id: int, response: PollResponse, now: datetime) -> PollSummary:
        """One ``record_poll`` call, committed (the caller owns the transaction)."""
        with Session(self.db.core) as session:
            summary = record_poll(session, self.store, board_id, response, now)
            session.commit()
        return summary

    def update_board(self, board_id: int, **columns: Any) -> None:
        """Change board columns directly (as the owner), to set up a state."""
        assignments = ", ".join(f"{name} = :{name}" for name in columns)
        with self.db.owner.begin() as conn:
            conn.execute(
                text(f"UPDATE core.ats_board SET {assignments} WHERE id = :board_id"),
                {**columns, "board_id": board_id},
            )

    # ---- read back

    def q(self, sql: str, **params: Any) -> list[dict[str, Any]]:
        with self.db.owner.connect() as conn:
            return [dict(row) for row in conn.execute(text(sql), params).mappings().all()]

    def count(self, table: str) -> int:
        return int(self.q(f"SELECT count(*) AS n FROM {table}")[0]["n"])

    def board(self, board_id: int) -> dict[str, Any]:
        return self.q("SELECT * FROM core.ats_board WHERE id = :i", i=board_id)[0]

    def sources(self) -> dict[str, dict[str, Any]]:
        rows = self.q("SELECT * FROM core.posting_source_row ORDER BY id")
        return {row["external_id"]: row for row in rows}

    def postings(self) -> dict[int, dict[str, Any]]:
        return {row["id"]: row for row in self.q("SELECT * FROM core.posting ORDER BY id")}

    def golden_of(self, ext_id: str) -> dict[str, Any]:
        return self.postings()[self.sources()[ext_id]["posting_id"]]

    def runs(self) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM ops.source_run ORDER BY id")

    def events(self, topic: str) -> list[dict[str, Any]]:
        return self.q("SELECT key, payload FROM ops.outbox WHERE topic = :t ORDER BY id", t=topic)

    def raw_keys(self, ats: Ats) -> list[str]:
        return list(self.store.iter_keys(ats.value, date(2026, 1, 1), date(2027, 1, 1)))

    def snapshot(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Every source row and golden row, all columns."""
        return (
            self.q("SELECT * FROM core.posting_source_row ORDER BY id"),
            self.q("SELECT * FROM core.posting ORDER BY id"),
        )

    def row_counts(self) -> dict[str, int]:
        tables = (
            "core.posting_source_row",
            "core.posting",
            "ops.source_run",
            "ops.outbox",
        )
        return {table: self.count(table) for table in tables}


@contextmanager
def count_statements(engine: Engine) -> Iterator[list[str]]:
    """Collect the text of every statement the engine executes (``before_cursor_execute``)."""
    seen: list[str] = []

    def listener(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool
    ) -> None:
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", listener)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", listener)


def short(statements: list[str]) -> str:
    return "\n".join(s[:90].replace("\n", " ") for s in statements[:40])


def raw_path(ats: Ats, board_id: int, now: datetime) -> str:
    """The key layout the spec gives: UTC day, ``board-<id>-<HHMMSSffffff>`` (for a UTC ``now``)."""
    return f"raw/{ats.value}/{now:%Y-%m-%d}/board-{board_id}-{now:%H%M%S%f}.json.gz"
