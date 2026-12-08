"""Acceptance criterion 20: a poll of a big board uses a bounded number of statements."""

import pytest

from job_radar.feeds.api import Ats
from tests.postings.acceptance.support import (
    NOT_MODIFIED,
    Env,
    at,
    count_statements,
    empty_body,
    many_greenhouse,
    ok,
    short,
)

pytestmark = pytest.mark.integration

JOBS = 500
LIMIT = 20
ABROAD = "London, United Kingdom"  # no event per posting: only the batching is measured
ISRAEL = "Tel Aviv, Israel"
EVENT_EXTRA = 2  # the one batched posting.discovered insert, with a spare


def _prepared(env: Env, scenario: str) -> tuple[int, int]:
    """A board in the state the scenario needs; returns (board id, run counter)."""
    board_id = env.new_board(Ats.GREENHOUSE)
    if scenario != "first":
        env.poll(board_id, ok(many_greenhouse(JOBS, ABROAD)), at(0))
    if scenario == "close":
        env.poll(board_id, ok(empty_body(Ats.GREENHOUSE)), at(1))
    return board_id, 2


@pytest.mark.parametrize("scenario", ["first", "same", "changed", "close", "not_modified"])
def test_ac20_five_hundred_postings_need_at_most_twenty_statements(env: Env, scenario: str) -> None:
    board_id, hour = _prepared(env, scenario)
    response = {
        "first": ok(many_greenhouse(JOBS, ABROAD)),
        "same": ok(many_greenhouse(JOBS, ABROAD)),
        "changed": ok(many_greenhouse(JOBS, ABROAD, title="Renamed engineer")),
        "close": ok(empty_body(Ats.GREENHOUSE)),
        "not_modified": NOT_MODIFIED,
    }[scenario]

    with count_statements(env.db.core) as statements:
        summary = env.poll(board_id, response, at(hour))

    assert len(statements) <= LIMIT, f"{len(statements)} statements:\n{short(statements)}"
    # The work was really done, not skipped.
    if scenario == "first":
        assert summary.new == JOBS
        assert env.count("core.posting_source_row") == JOBS
        assert env.count("core.posting") == JOBS
    elif scenario == "same":
        assert (summary.new, summary.changed) == (0, 0)
    elif scenario == "changed":
        assert summary.changed == JOBS
        titles = {row["title"] for row in env.sources().values()}
        assert all(title.startswith("Renamed engineer") for title in titles)
        assert all(g["title"].startswith("Renamed engineer") for g in env.postings().values())
    elif scenario == "close":
        assert summary.closed == JOBS
        assert {row["closed_at"] for row in env.postings().values()} == {at(hour)}
    else:
        assert (summary.new, summary.changed, summary.closed) == (0, 0, 0)
        assert {row["last_seen_at"] for row in env.sources().values()} == {at(hour)}


def test_ac20_with_events_the_upsert_is_still_batched(env: Env) -> None:
    """The announcements are one batched INSERT, so allow the base limit plus a small constant.

    A per-posting upsert, golden insert or event would cost at least 500 more statements.
    """
    board_id = env.new_board(Ats.GREENHOUSE)

    with count_statements(env.db.core) as statements:
        summary = env.poll(board_id, ok(many_greenhouse(JOBS, ISRAEL)), at(0))

    assert len(summary.discovered) == JOBS
    assert len(env.events("posting.discovered")) == JOBS
    assert len(statements) <= LIMIT + EVENT_EXTRA, (
        f"{len(statements)} statements:\n{short(statements)}"
    )
