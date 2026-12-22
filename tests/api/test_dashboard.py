"""Dashboard counts, including "new today" around the Israel midnight."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.api.support import Api

pytestmark = pytest.mark.integration

FIRST_RUN = datetime(2026, 1, 1, tzinfo=UTC)


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def _later_board(api: Api, company: int) -> int:
    """A board whose first successful run was long ago, so new postings are not a backlog."""
    board = api.seed.board(company)
    api.seed.source_run(board, FIRST_RUN)
    return board


def test_counts(api: Api) -> None:
    api.pin(_utc("2026-12-11T12:00:00"))
    a = api.seed.company("A")
    b = api.seed.company("B")
    api.seed.company("C")
    for status in ("ok", "stale", "unhealthy", "paused", "pending_review", "off"):
        api.seed.board(a if status != "off" else b, status=status)
    board = _later_board(api, b)
    old = _utc("2026-12-01T12:00:00")
    kept = [api.seed.posting(a, board_id=board, first_seen_at=old) for _ in range(3)]
    api.seed.posting(a, board_id=board, first_seen_at=old, closed=True)
    api.seed.posting(a, board_id=board, first_seen_at=old, in_israel=False)
    api.seed.posting(a, board_id=board, first_seen_at=old, in_israel=None)
    for posting in kept:
        api.seed.facts(posting)
    dash = api.get("/dashboard")
    assert dash["companies"] == 3
    assert dash["approved_boards"] == 5
    assert dash["open_israel_postings"] == 3
    assert dash["new_today"] == 0
    assert dash["fit_today"] == 0
    assert datetime.fromisoformat(dash["as_of"]) == _utc("2026-12-11T12:00:00")


# (now, first_seen_at, counts as new today). Israel is UTC+2 in winter and UTC+3 in summer.
BOUNDARY = [
    ("2026-12-11T00:30:00", "2026-12-10T21:59:00", False),  # 23:59 the day before in Israel
    ("2026-12-11T00:30:00", "2026-12-10T22:00:00", True),  # exactly Israel midnight
    ("2026-12-11T00:30:00", "2026-12-10T22:01:00", True),
    ("2026-12-10T21:30:00", "2026-12-10T21:00:00", True),  # same Israel day, 23:00
    ("2026-12-10T21:30:00", "2026-12-09T21:59:00", False),
    ("2026-12-10T22:00:00", "2026-12-10T21:59:00", False),  # the clock just crossed midnight
    ("2026-07-15T21:30:00", "2026-07-15T20:59:00", False),  # summer time: midnight is 21:00 UTC
    ("2026-07-15T21:30:00", "2026-07-15T21:01:00", True),
]


@pytest.mark.parametrize(("clock_at", "seen", "expected"), BOUNDARY)
def test_new_today_follows_the_israel_midnight(
    api: Api, clock_at: str, seen: str, expected: bool
) -> None:
    api.pin(_utc(clock_at))
    company = api.seed.company()
    board = _later_board(api, company)
    fit = api.seed.posting(company, board_id=board, first_seen_at=_utc(seen))
    unknown = api.seed.posting(company, board_id=board, first_seen_at=_utc(seen))
    api.seed.facts(fit, "backend", "entry", 1)
    api.seed.facts(unknown, "backend", "unknown", None)
    dash = api.get("/dashboard")
    assert dash["new_today"] == (2 if expected else 0)
    assert dash["fit_today"] == (1 if expected else 0)
    rows = {r["id"]: r for r in api.jobs(tab="all", limit=100)["items"]}
    assert rows[fit]["new_today"] is expected
    assert rows[unknown]["new_today"] is expected


def test_new_today_skips_closed_and_abroad_but_counts_unclassified(api: Api) -> None:
    api.pin(_utc("2026-12-11T12:00:00"))
    company = api.seed.company()
    board = _later_board(api, company)
    seen = _utc("2026-12-11T08:00:00")
    closed = api.seed.posting(company, board_id=board, first_seen_at=seen, closed=True)
    abroad = api.seed.posting(company, board_id=board, first_seen_at=seen, in_israel=False)
    api.seed.posting(company, board_id=board, first_seen_at=seen)
    for posting in (closed, abroad):
        api.seed.facts(posting, "backend", "entry", 1)
    dash = api.get("/dashboard")
    assert dash["new_today"] == 1
    assert dash["fit_today"] == 0


def test_postings_from_a_boards_first_sync_are_not_new_today(api: Api) -> None:
    api.pin(_utc("2026-12-11T12:00:00"))
    company = api.seed.company()
    board = api.seed.board(company)
    first = _utc("2026-12-11T08:00:00")
    api.seed.source_run(board, first - timedelta(hours=1), status="failed")  # a failed run first
    api.seed.source_run(board, first)  # the first ok run
    backlog = api.seed.posting(company, board_id=board, first_seen_at=first)
    later_at = first + timedelta(minutes=30)
    api.seed.source_run(board, later_at)  # a later run
    later = api.seed.posting(company, board_id=board, first_seen_at=later_at)
    for posting in (backlog, later):
        api.seed.facts(posting, "backend", "entry", 1)
    rows = {r["id"]: r for r in api.jobs(tab="all", limit=100)["items"]}
    assert rows[backlog]["new_today"] is False
    assert rows[later]["new_today"] is True
    dash = api.get("/dashboard")
    assert dash["new_today"] == 1
    assert dash["fit_today"] == 1


# (now, first_seen_at, counts as new this week): the Israel day of "now" and the six before it.
WEEK_BOUNDARY = [
    ("2026-12-11T12:00:00", "2026-12-04T21:59:00", False),  # 23:59 seven days before in Israel
    ("2026-12-11T12:00:00", "2026-12-04T22:00:00", True),  # midnight, six days before
    ("2026-12-11T12:00:00", "2026-12-11T11:00:00", True),
    ("2026-12-10T21:59:00", "2026-12-03T22:00:00", True),
    ("2026-12-10T22:00:00", "2026-12-03T22:00:00", False),  # the clock just crossed midnight
    ("2026-10-27T12:00:00", "2026-10-20T20:59:00", False),  # summer time ended on 25 October
    ("2026-10-27T12:00:00", "2026-10-20T21:00:00", True),
]


@pytest.mark.parametrize(("clock_at", "seen", "expected"), WEEK_BOUNDARY)
def test_new_this_week_is_seven_israel_days(
    api: Api, clock_at: str, seen: str, expected: bool
) -> None:
    api.pin(_utc(clock_at))
    company = api.seed.company()
    api.seed.posting(company, board_id=_later_board(api, company), first_seen_at=_utc(seen))
    assert api.get("/dashboard")["new_this_week"] == (1 if expected else 0)


def test_new_this_week_skips_backlog_closed_and_abroad(api: Api) -> None:
    api.pin(_utc("2026-12-11T12:00:00"))
    company = api.seed.company()
    board = _later_board(api, company)
    seen = _utc("2026-12-08T08:00:00")
    api.seed.posting(company, board_id=board, first_seen_at=seen)
    api.seed.posting(company, board_id=board, first_seen_at=seen, closed=True)
    api.seed.posting(company, board_id=board, first_seen_at=seen, in_israel=False)
    api.seed.posting(company, board_id=board, first_seen_at=seen, in_israel=None)
    new_board = api.seed.board(company)
    api.seed.source_run(new_board, seen)
    api.seed.posting(company, board_id=new_board, first_seen_at=seen)  # backlog
    dash = api.get("/dashboard")
    assert dash["new_this_week"] == 1
    assert dash["new_today"] == 0


def test_fit_open_counts_every_open_israeli_fit(api: Api) -> None:
    api.pin(_utc("2026-12-11T12:00:00"))
    company = api.seed.company()
    board = _later_board(api, company)
    old = _utc("2026-06-01T12:00:00")
    new_board = api.seed.board(company)
    api.seed.source_run(new_board, old)
    fits = [
        api.seed.posting(company, board_id=board, first_seen_at=old),
        api.seed.posting(company, board_id=new_board, first_seen_at=old),  # backlog counts too
        api.seed.posting(company, board_id=board, first_seen_at=old, closed=True),
        api.seed.posting(company, board_id=board, first_seen_at=old, in_israel=False),
        api.seed.posting(company, board_id=board, first_seen_at=old, in_israel=None),
    ]
    for posting in fits:
        api.seed.facts(posting, "backend", "entry", 1)
    unknown = api.seed.posting(company, board_id=board, first_seen_at=old)
    api.seed.facts(unknown, "backend", "unknown", None)
    unfit = api.seed.posting(company, board_id=board, first_seen_at=old)
    api.seed.facts(unfit, "backend", "senior", None)
    dash = api.get("/dashboard")
    assert dash["fit_open"] == 2
    assert dash["fit_today"] == 0
