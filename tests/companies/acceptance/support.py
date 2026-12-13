"""Helpers for the company sync tests.

A local git repository built by the test plays the role of the techmap repository. Only
public interfaces are used. Database state is read back through the owner engine.
"""

import json
import os
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.companies.api import CompanySyncSummary, TechmapRepo, sync_techmap
from job_radar.db.api import AtsBoard, BoardStatus, Company
from job_radar.feeds.api import Ats
from tests.conftest import MigratedDb

NOW = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)
IDENTITY = {
    "GIT_AUTHOR_NAME": "Test Author",
    "GIT_AUTHOR_EMAIL": "author@example.invalid",
    "GIT_COMMITTER_NAME": "Test Author",
    "GIT_COMMITTER_EMAIL": "author@example.invalid",
}


# Sector names of the fake repository's ``categories.json``, and the ids by name.
SECTORS = (
    "Robotics",
    "Invented",
    "Changed",
    "One",
    "Two",
    "Later",
    "Old",
    "New",
    "Automation",
    "Cyber",
    "Three",
    "Four",
)
CATEGORY = {name: number for number, name in enumerate(SECTORS, start=1)}
CATEGORIES_JSON = json.dumps({str(number): name for name, number in CATEGORY.items()})


def at(hours: int) -> datetime:
    return NOW + timedelta(hours=hours)


def number(index: int) -> str:
    """A nine-digit company number with leading zeros."""
    return f"{index:09d}"


def run_git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env={**os.environ, **IDENTITY},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def company(name: str, **fields: Any) -> dict[str, Any]:
    """An invented techmap company file body."""
    return {"name": name, **fields}


class Upstream:
    """A local git repository that plays the role of the techmap repository."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.mkdir(parents=True)
        run_git(path, "init", "-q", "-b", "main")
        run_git(path, "config", "core.autocrlf", "false")
        (path / "companies").mkdir()
        self.put_raw("categories.json", CATEGORIES_JSON.encode())

    @property
    def url(self) -> str:
        return self.path.as_uri()

    def put(self, num: str, data: Any) -> None:
        """Write ``companies/<num>.json`` from a JSON value (or raw bytes)."""
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.put_raw(f"companies/{num}.json", raw)

    def put_raw(self, relative: str, raw: bytes) -> None:
        target = self.path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)

    def delete(self, relative: str) -> None:
        (self.path / relative).unlink()

    def rename(self, old: str, new: str) -> None:
        run_git(self.path, "mv", f"companies/{old}.json", f"companies/{new}.json")

    def commit(self, message: str = "update") -> str:
        run_git(self.path, "add", "-A")
        run_git(self.path, "commit", "-q", "-m", message)
        return self.head()

    def head(self) -> str:
        return run_git(self.path, "rev-parse", "HEAD")


@dataclass(slots=True)
class Env:
    """A migrated database, an upstream repository and the path of the local clone."""

    db: MigratedDb
    upstream: Upstream
    clone_path: Path

    def repo(self) -> TechmapRepo:
        return TechmapRepo(self.upstream.url, self.clone_path)

    def sync(self, now: datetime = NOW) -> CompanySyncSummary:
        """One ``sync_techmap`` call, committed afterwards (a no-op if it committed itself)."""
        with Session(self.db.core) as session:
            summary = sync_techmap(session, self.repo(), now)
            session.commit()
        return summary

    def sync_expecting_failure(self, now: datetime = NOW) -> None:
        """A sync that must not succeed: it may raise or report a failed run."""
        with Session(self.db.core) as session:
            try:
                summary = sync_techmap(session, self.repo(), now)
                session.commit()
            except Exception:
                session.rollback()
                return
        raise AssertionError(f"sync should have failed but returned {summary}")

    # ---- arrange

    def add_board(
        self,
        ats: Ats,
        token: str,
        *,
        owner_name: str = "Other Owner",
        found_by: str = "manual",
        status: BoardStatus = BoardStatus.OK,
    ) -> tuple[int, int]:
        """A board of a company that is not from techmap; returns (company id, board id)."""
        with Session(self.db.core) as session:
            owner = Company(name=owner_name)
            session.add(owner)
            session.flush()
            board = AtsBoard(
                company_id=owner.id,
                ats=ats.value,
                token=token,
                found_by=found_by,
                status=status.value,
            )
            session.add(board)
            session.flush()
            ids = (owner.id, board.id)
            session.commit()
        return ids

    def set_board_status(self, board_id: int, status: BoardStatus) -> None:
        with self.db.owner.begin() as conn:
            conn.execute(
                text("UPDATE core.ats_board SET status = :s WHERE id = :i"),
                {"s": status.value, "i": board_id},
            )

    def set_cursor(self, value: str | None) -> None:
        with self.db.owner.begin() as conn:
            conn.execute(text("DELETE FROM ops.source_cursor WHERE source_key = 'techmap'"))
            if value is not None:
                conn.execute(
                    text(
                        "INSERT INTO ops.source_cursor (source_key, cursor) VALUES ('techmap', :v)"
                    ),
                    {"v": value},
                )

    # ---- read back

    def q(self, sql: str, **params: Any) -> list[dict[str, Any]]:
        with self.db.owner.connect() as conn:
            return [dict(row) for row in conn.execute(text(sql), params).mappings().all()]

    def count(self, table: str) -> int:
        return int(self.q(f"SELECT count(*) AS n FROM {table}")[0]["n"])

    def company(self, num: str) -> dict[str, Any]:
        rows = self.q("SELECT * FROM core.company WHERE company_number = :n", n=num)
        assert len(rows) == 1, f"expected one company {num}, found {len(rows)}"
        return rows[0]

    def has_company(self, num: str) -> bool:
        return bool(self.q("SELECT 1 FROM core.company WHERE company_number = :n", n=num))

    def source_rows(self, num: str) -> list[dict[str, Any]]:
        return self.q(
            "SELECT * FROM core.company_source_row WHERE source_ref = :n ORDER BY id", n=num
        )

    def changes(self, num: str) -> list[dict[str, Any]]:
        return self.q(
            "SELECT c.* FROM core.company_change c JOIN core.company k ON k.id = c.company_id "
            "WHERE k.company_number = :n ORDER BY c.id",
            n=num,
        )

    def boards(self) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM core.ats_board ORDER BY id")

    def board_of(self, ats: Ats, token: str) -> dict[str, Any]:
        rows = self.q(
            "SELECT * FROM core.ats_board WHERE ats = :a AND token = :t", a=ats.value, t=token
        )
        assert len(rows) == 1, f"expected one board {ats.value}/{token}, found {len(rows)}"
        return rows[0]

    def cursor(self) -> str | None:
        rows = self.q("SELECT cursor FROM ops.source_cursor WHERE source_key = 'techmap'")
        return rows[0]["cursor"] if rows else None

    def runs(self) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM ops.source_run WHERE source_key = 'techmap' ORDER BY id")

    def events(self) -> list[dict[str, Any]]:
        return self.q(
            "SELECT key, payload FROM ops.outbox WHERE topic = 'company.changed' ORDER BY id"
        )

    def event_keys(self) -> list[str]:
        return [event["key"] for event in self.events()]

    def snapshot(self) -> dict[str, list[dict[str, Any]]]:
        """Every company-related table, all columns (runs and cursor excluded)."""
        tables = {
            "company": "core.company",
            "source_row": "core.company_source_row",
            "change": "core.company_change",
            "board": "core.ats_board",
            "outbox": "ops.outbox",
        }
        return {
            name: self.q(f"SELECT * FROM {table} ORDER BY id") for name, table in tables.items()
        }
