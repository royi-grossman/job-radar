"""Helpers for the poller acceptance tests.

Only public interfaces are used. Every HTTP exchange goes through ``httpx.MockTransport``;
time and sleeping are fake, so no test waits and none touches the network. Database state is
read back through the owner engine with plain SQL.
"""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from job_radar.db.api import AtsBoard, BoardStatus, Company
from job_radar.feeds.api import PARSERS, Ats
from job_radar.poller.api import HttpSettings, PoliteClient
from job_radar.rawstore.api import LocalRawStore
from tests.conftest import ROOT, MigratedDb

NOW = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)
FEEDS = ROOT / "tests" / "fixtures" / "feeds"
FILES = {
    Ats.GREENHOUSE: "greenhouse_jobs.json",
    Ats.COMEET: "comeet_positions.json",
    Ats.LEVER: "lever_postings.json",
}
ID_KEY = {Ats.GREENHOUSE: "id", Ats.COMEET: "uid", Ats.LEVER: "id"}
TITLE_KEY = {Ats.GREENHOUSE: "title", Ats.COMEET: "name", Ats.LEVER: "text"}

GREENHOUSE_HOST = "boards-api.greenhouse.io"
COMEET_HOST = "www.comeet.com"
LEVER_HOST = "api.lever.co"

SECRET = "SECRETTOKEN123"


def at(hours: float) -> datetime:
    return NOW + timedelta(hours=hours)


# ------------------------------------------------------------------ fake time


class FakeTime:
    """A clock that only moves when a test moves it or when the client sleeps."""

    def __init__(self, start: float = 1000.0) -> None:
        self.value = start
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.value

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.value += seconds

    def advance(self, seconds: float) -> None:
        self.value += seconds


# ------------------------------------------------------------------ fake web

Handler = Callable[[httpx.Request], httpx.Response]


def key_of(url: str) -> str:
    """``host`` plus path of a URL, without scheme and query."""
    parts = urlsplit(url)
    return f"{parts.netloc}{parts.path}"


@dataclass(slots=True)
class Site:
    """A fake internet: routes by host and path, remembers every request."""

    routes: dict[str, Handler] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def add(
        self,
        url: str,
        *,
        status: int = 200,
        content: bytes | str = b"",
        headers: dict[str, str] | None = None,
    ) -> None:
        body = content.encode() if isinstance(content, str) else content
        self.routes[key_of(url)] = lambda request: httpx.Response(
            status, content=body, headers=headers or {}
        )

    def add_json(self, url: str, data: Any, **kwargs: Any) -> None:
        self.add(url, content=json.dumps(data, ensure_ascii=False).encode(), **kwargs)

    def add_handler(self, url: str, handler: Handler) -> None:
        self.routes[key_of(url)] = handler

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        handler = self.routes.get(key_of(str(request.url)))
        if handler is None:
            return httpx.Response(404, content=b"no such route")
        return handler(request)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    # ---- read back

    def urls(self) -> list[str]:
        return [str(request.url) for request in self.requests]

    def paths(self) -> list[str]:
        return [key_of(url) for url in self.urls()]

    def hosts(self) -> list[str]:
        return [request.url.host for request in self.requests]

    def query_of(self, index: int = 0) -> dict[str, list[str]]:
        return parse_qs(self.requests[index].url.query.decode())


def make_client(
    site: Site | httpx.MockTransport,
    clock: FakeTime | None = None,
    **settings: Any,
) -> PoliteClient:
    clock = clock or FakeTime()
    transport = site.transport if isinstance(site, Site) else site
    return PoliteClient(
        HttpSettings(**settings), transport=transport, clock=clock.now, sleep=clock.sleep
    )


# ------------------------------------------------------------------ feed bodies


def feed_body(
    ats: Ats, *, drop: Iterable[str] = (), retitle: dict[str, str] | None = None
) -> bytes:
    """An invented-fixture feed body without the entry that has no id.

    ``drop`` removes jobs by external id; ``retitle`` changes titles by external id.
    """
    data = json.loads((FEEDS / FILES[ats]).read_text(encoding="utf-8"))
    items = data["jobs"] if ats is Ats.GREENHOUSE else data
    dropped = set(drop)
    titles = retitle or {}
    kept = []
    for job in items:
        ext = job.get(ID_KEY[ats])
        if ext is None or str(ext) in dropped:
            continue
        if str(ext) in titles:
            job[TITLE_KEY[ats]] = titles[str(ext)]
        kept.append(job)
    result: Any = {"jobs": kept} if ats is Ats.GREENHOUSE else kept
    return json.dumps(result, ensure_ascii=False).encode()


def external_ids(ats: Ats, body: bytes) -> list[str]:
    return [p.external_id for p in PARSERS[ats].parse("examplelabs", body)]


def comeet_page(
    *,
    name: str | None = "Acme Robotics",
    uid_key: str = "company_uid",
    uid: str | None = "41.AB1",
    token: str | None = "TOKEN-ABC-123",
) -> str:
    """An invented Comeet careers page with a ``COMPANY_DATA`` script block."""
    data: dict[str, Any] = {"social": {"links": [{"kind": "web", "url": "https://x.example"}]}}
    if name is not None:
        data["name"] = name
    if uid is not None:
        data[uid_key] = uid
    if token is not None:
        data["token"] = token
    block = json.dumps(data)
    return (
        "<html><head><title>Careers</title></head><body>"
        "<script>var other = {a: 1};</script>"
        f"<script>\n  COMPANY_DATA = {block};\n  var after = 2;\n</script>"
        "</body></html>"
    )


# ------------------------------------------------------------------ database


@dataclass(slots=True)
class Env:
    """A migrated database (``radar_core`` to act, owner to look) and a local raw store."""

    db: MigratedDb
    store: LocalRawStore
    tmp_path: Path

    @property
    def factory(self) -> sessionmaker[Session]:
        return sessionmaker(self.db.core)

    @property
    def core_url(self) -> str:
        return self.db.core.url.render_as_string(hide_password=False)

    # ---- arrange

    def new_board(
        self,
        ats: Ats = Ats.GREENHOUSE,
        token: str = "acme",
        *,
        company: str = "Acme Robotics",
        name_he: str | None = None,
        legal_name_he: str | None = None,
        domain: str | None = None,
        status: BoardStatus = BoardStatus.PENDING_REVIEW,
        extra: dict[str, Any] | None = None,
        match_score: float | None = None,
        etag: str | None = None,
        last_polled_at: datetime | None = None,
    ) -> int:
        with Session(self.db.core) as session:
            owner = Company(
                name=company, name_he=name_he, legal_name_he=legal_name_he, domain=domain
            )
            session.add(owner)
            session.flush()
            board = AtsBoard(
                company_id=owner.id,
                ats=ats.value,
                token=token,
                extra=extra or {},
                found_by="test",
                status=status.value,
                match_score=match_score,
                etag=etag,
                last_polled_at=last_polled_at,
            )
            session.add(board)
            session.flush()
            board_id = board.id
            session.commit()
        return board_id

    def new_comeet_board(
        self,
        *,
        slug: str = "acme-robotics",
        uid: str = "41.AB1",
        api_token: str | None = None,
        **kwargs: Any,
    ) -> int:
        extra: dict[str, Any] = {"slug": slug, "uid": uid}
        if api_token is not None:
            extra["api_token"] = api_token
        return self.new_board(Ats.COMEET, f"{slug}/{uid}", extra=extra, **kwargs)

    # ---- read back

    def q(self, sql: str, **params: Any) -> list[dict[str, Any]]:
        with self.db.owner.connect() as conn:
            return [dict(row) for row in conn.execute(text(sql), params).mappings().all()]

    def board(self, board_id: int) -> dict[str, Any]:
        return self.q("SELECT * FROM core.ats_board WHERE id = :i", i=board_id)[0]

    def count(self, table: str) -> int:
        return int(self.q(f"SELECT count(*) AS n FROM {table}")[0]["n"])

    def sources(self) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM core.posting_source_row ORDER BY id")

    def runs(self) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM ops.source_run ORDER BY id")

    def raw_keys(self, ats: Ats) -> list[str]:
        return list(self.store.iter_keys(ats.value, date(2026, 1, 1), date(2027, 1, 1)))
