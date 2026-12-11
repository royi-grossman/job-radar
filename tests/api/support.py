"""Helpers for the API tests: seeding through the owner role, and an app on the API role."""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

from job_radar.api.app import create_app
from job_radar.api.deps import clock
from job_radar.settings import ApiSettings, EventSettings
from tests.conftest import MigratedDb

BASE_URL = "http://localhost"
JSON = {"Content-Type": "application/json"}


def make_app_settings(
    db: MigratedDb,
    *,
    events: EventSettings | None = None,
    sse_ping_seconds: float = 15.0,
) -> ApiSettings:
    """The settings handed to ``create_app``: the API role URL of the test database."""
    return ApiSettings(
        db_url=db.api.url.render_as_string(hide_password=False),
        cors_origins=("http://localhost:5173", "http://127.0.0.1:5173"),
        events=events or EventSettings(),
        sse_ping_seconds=sse_ping_seconds,
    )


def now() -> datetime:
    return datetime.now(UTC)


@dataclass(slots=True)
class Seed:
    """Plain SQL inserts as the database owner (the API role never sees these calls)."""

    engine: Engine
    _tokens: int = field(default=0)

    def _one(self, sql: str, **params: Any) -> int:
        with self.engine.begin() as conn:
            return int(conn.execute(text(sql), params).scalar_one())

    def run(self, sql: str, **params: Any) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(sql), params)

    def owner_user(self) -> int:
        return self._one("SELECT min(id) FROM core.app_user")

    def other_user(self, name: str = "other") -> int:
        return self._one("INSERT INTO core.app_user (name) VALUES (:n) RETURNING id", n=name)

    def company(
        self,
        name: str = "Acme",
        *,
        name_he: str | None = None,
        domain: str | None = None,
        employer_type: str | None = None,
    ) -> int:
        return self._one(
            "INSERT INTO core.company (name, name_he, domain, employer_type) "
            "VALUES (:n, :h, :d, :e) RETURNING id",
            n=name,
            h=name_he,
            d=domain,
            e=employer_type,
        )

    def board(
        self, company_id: int, ats: str = "greenhouse", status: str = "ok", token: str | None = None
    ) -> int:
        self._tokens += 1
        return self._one(
            "INSERT INTO core.ats_board (company_id, ats, token, found_by, status) "
            "VALUES (:c, :a, :t, 'test', :s) RETURNING id",
            c=company_id,
            a=ats,
            t=token or f"tok{self._tokens}",
            s=status,
        )

    def source_run(self, board_id: int, started_at: datetime, status: str = "ok") -> int:
        return self._one(
            "INSERT INTO ops.source_run (source_key, board_id, started_at, finished_at, status) "
            "SELECT ats, id, :t, :t, :s FROM core.ats_board WHERE id = :b RETURNING id",
            b=board_id,
            t=started_at,
            s=status,
        )

    def posting(
        self,
        company_id: int,
        *,
        board_id: int | None = None,
        title: str = "Software Engineer",
        body: str = "",
        location: str = "Tel Aviv, Israel",
        in_israel: bool | None = True,
        first_seen_at: datetime | None = None,
        published_at: datetime | None = None,
        closed: bool = False,
        department: str | None = None,
    ) -> int:
        seen = first_seen_at or now()
        closed_at = seen if closed else None
        posting_id = self._one(
            "INSERT INTO core.posting (company_id, title, location, in_israel, url, apply_url, "
            "department, body_text, published_at, first_seen_at, last_seen_at, closed_at) "
            "VALUES (:c, :t, :l, :i, 'https://example.test/p', 'https://example.test/apply', "
            ":d, :b, :p, :f, :f, :x) RETURNING id",
            c=company_id,
            t=title,
            l=location,
            i=in_israel,
            d=department,
            b=body,
            p=published_at,
            f=seen,
            x=closed_at,
        )
        if board_id is not None:
            self.run(
                "INSERT INTO core.posting_source_row (source_key, external_id, board_id, "
                "posting_id, title, location, url, body_text, published_at, payload, "
                "first_seen_at, last_seen_at, closed_at) "
                "SELECT ats, :e, id, :p, :t, :l, 'https://example.test/p', :b, :pub, "
                "'{}'::jsonb, :f, :f, :x FROM core.ats_board WHERE id = :bd",
                e=f"ext-{posting_id}",
                p=posting_id,
                t=title,
                l=location,
                b=body,
                pub=published_at,
                f=seen,
                x=closed_at,
                bd=board_id,
            )
        return posting_id

    def facts(
        self,
        posting_id: int,
        role_family: str = "backend",
        seniority: str = "entry",
        min_years: int | None = None,
        method: str = "rules",
        evidence: list[dict[str, Any]] | None = None,
    ) -> None:
        self.run(
            "INSERT INTO core.posting_facts (posting_id, role_family, min_years, seniority, "
            "method, evidence, rules_version) "
            "VALUES (:p, :r, :m, :s, :me, CAST(:e AS jsonb), 'test')",
            p=posting_id,
            r=role_family,
            m=min_years,
            s=seniority,
            me=method,
            e=json.dumps(evidence or []),
        )

    def watch_company(self, user_id: int, company_id: int) -> None:
        self.run(
            "INSERT INTO core.watched_company (user_id, company_id) VALUES (:u, :c)",
            u=user_id,
            c=company_id,
        )

    def watch_posting(self, user_id: int, posting_id: int) -> None:
        self.run(
            "INSERT INTO core.watched_posting (user_id, posting_id) VALUES (:u, :p)",
            u=user_id,
            p=posting_id,
        )

    def label(
        self,
        user_id: int,
        posting_id: int,
        verdict: str = "fit",
        role_family: str | None = "backend",
        min_years: int | None = None,
    ) -> None:
        self.run(
            "INSERT INTO core.golden_label (user_id, posting_id, verdict, role_family, min_years) "
            "VALUES (:u, :p, :v, :r, :m)",
            u=user_id,
            p=posting_id,
            v=verdict,
            r=role_family,
            m=min_years,
        )

    def count(self, sql: str, **params: Any) -> int:
        return self._one(sql, **params)


@dataclass(slots=True)
class Api:
    db: MigratedDb
    client: TestClient
    seed: Seed
    user_id: int

    def pin(self, moment: datetime) -> None:
        """Make every "now" the app uses this moment."""
        app = cast(FastAPI, self.client.app)
        app.dependency_overrides[clock] = lambda: moment

    def get(self, path: str, **params: Any) -> Any:
        response = self.client.get(f"/api/v1{path}", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    def put(self, path: str, body: Any) -> Any:
        return self.client.put(f"/api/v1{path}", json=body)

    def post(self, path: str, body: Any) -> Any:
        return self.client.post(f"/api/v1{path}", json=body)

    def jobs(self, **params: Any) -> dict[str, Any]:
        result: dict[str, Any] = self.get("/jobs", **params)
        return result

    def job_ids(self, **params: Any) -> list[int]:
        return [row["id"] for row in walk(self, "/jobs", **params)]


def walk(api: Api, path: str, **params: Any) -> list[dict[str, Any]]:
    """Every row of a paged list, following ``next_cursor`` until it is null."""
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(10_000):
        query = dict(params)
        if cursor is not None:
            query["cursor"] = cursor
        page = api.get(path, **query)
        items.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return items
    raise AssertionError("paging never ended")


def started(db: MigratedDb) -> Iterator[Api]:
    """Create the app on the API role, start it, and hand out a client (see conftest)."""
    app = create_app(make_app_settings(db))
    with TestClient(app, base_url=BASE_URL) as client:
        seed = Seed(db.owner)
        yield Api(db, client, seed, seed.owner_user())


def days_ago(days: float, base: datetime | None = None) -> datetime:
    return (base or now()) - timedelta(days=days)
