"""Acceptance criteria 3 to 6: idempotency, changes, closing and reopening."""

from typing import Any

import pytest

from job_radar.db.api import RunStatus
from job_radar.feeds.api import Ats, is_in_israel
from tests.postings.acceptance.support import (
    ALL_ATS,
    Env,
    at,
    edited,
    empty_body,
    fixture_body,
    ok,
    parse,
    set_location,
    set_title,
    without,
)

pytestmark = pytest.mark.integration


# ------------------------------------------------------------------ criterion 3


@pytest.mark.parametrize("ats", ALL_ATS)
def test_ac3_same_response_twice_changes_nothing_but_last_seen(env: Env, ats: Ats) -> None:
    board_id = env.new_board(ats)
    body = fixture_body(ats)
    first = env.poll(board_id, ok(body), at(0))
    before = env.snapshot()
    discovered_before = env.events("posting.discovered")

    second = env.poll(board_id, ok(body), at(1))

    assert second.status == RunStatus.OK
    assert (second.new, second.changed, second.closed) == (0, 0, 0)
    assert second.discovered == ()
    sources_before, goldens_before = before
    sources_after, goldens_after = env.snapshot()
    assert [r["id"] for r in sources_after] == [r["id"] for r in sources_before]
    assert [r["id"] for r in goldens_after] == [r["id"] for r in goldens_before]
    assert len(sources_after) == first.new
    for old, new in zip(sources_before, sources_after, strict=True):
        assert new["first_seen_at"] == old["first_seen_at"] == at(0)
        assert new["last_seen_at"] == at(1)
        assert new["posting_id"] == old["posting_id"]
        assert new["missed_runs"] == 0
        assert new["closed_at"] is None
        assert {k: v for k, v in new.items() if k != "last_seen_at"} == {
            k: v for k, v in old.items() if k != "last_seen_at"
        }
    for old, new in zip(goldens_before, goldens_after, strict=True):
        assert new["first_seen_at"] == at(0)
        assert new["last_seen_at"] == at(1)
        # Nothing about the content changed, so the golden row was not rewritten.
        assert new["updated_at"] == old["updated_at"]
    assert env.events("posting.discovered") == discovered_before
    assert env.board(board_id)["newest_posting_at"] == at(0)  # no new row in the second run
    assert len(env.raw_keys(ats)) == 2


def test_ac3_fields_the_feed_changes_on_every_fetch_are_not_changes(env: Env) -> None:
    def touch(items: list[dict[str, Any]]) -> None:
        for job in items:
            job["updated_at"] = "2026-12-01T00:00:00-05:00"
            job["internal_job_id"] = 777

    board_id = env.new_board(Ats.GREENHOUSE)
    env.poll(board_id, ok(fixture_body(Ats.GREENHOUSE)), at(0))

    second = env.poll(board_id, ok(edited(Ats.GREENHOUSE, touch)), at(1))

    assert second.changed == 0
    assert env.runs()[1]["items_changed"] == 0


# ------------------------------------------------------------------ criterion 4


@pytest.mark.parametrize("ats", ALL_ATS)
def test_ac4_changed_title_is_counted_and_written_to_both_rows(env: Env, ats: Ats) -> None:
    board_id = env.new_board(ats)
    first_body = fixture_body(ats, clean=True)
    target = parse(ats, first_body)[0].external_id
    env.poll(board_id, ok(first_body), at(0))
    sources_before = env.sources()
    goldens_before = env.postings()
    discovered_before = env.events("posting.discovered")

    def change(items: list[dict[str, Any]]) -> None:
        set_title(ats, items[0], "Senior Principal Engineer")

    summary = env.poll(board_id, ok(edited(ats, change)), at(1))

    assert (summary.new, summary.changed, summary.closed) == (0, 1, 0)
    assert summary.discovered == ()
    row = env.sources()[target]
    golden = env.golden_of(target)
    assert row["title"] == "Senior Principal Engineer"
    assert golden["title"] == "Senior Principal Engineer"
    assert row["first_seen_at"] == at(0)
    assert golden["first_seen_at"] == at(0)
    assert row["last_seen_at"] == at(1)
    assert golden["last_seen_at"] == at(1)
    assert golden["updated_at"] == at(1)
    assert row["payload"]["title"] == "Senior Principal Engineer"
    # The other jobs are untouched.
    for ext_id, old in sources_before.items():
        if ext_id != target:
            assert env.sources()[ext_id]["title"] == old["title"]
    for posting_id, old in goldens_before.items():
        if posting_id != golden["id"]:
            assert env.postings()[posting_id]["updated_at"] == old["updated_at"]
    assert env.events("posting.discovered") == discovered_before
    assert env.runs()[1]["items_changed"] == 1


def test_ac4_several_fields_of_one_job_count_as_one_change(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    env.poll(board_id, ok(fixture_body(Ats.GREENHOUSE, clean=True)), at(0))

    def change(items: list[dict[str, Any]]) -> None:
        set_title(Ats.GREENHOUSE, items[0], "Another title")
        set_location(Ats.GREENHOUSE, items[0], "Haifa, Israel")
        items[0]["departments"] = [{"id": 99, "name": "Research"}]
        items[1]["content"] = "&lt;p&gt;Completely new text.&lt;/p&gt;"

    summary = env.poll(board_id, ok(edited(Ats.GREENHOUSE, change)), at(1))

    assert summary.changed == 2


def test_ac4_a_changed_published_date_is_a_content_change(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    env.poll(board_id, ok(fixture_body(Ats.GREENHOUSE, clean=True)), at(0))

    def change(items: list[dict[str, Any]]) -> None:
        items[0]["first_published"] = "2026-01-02T03:04:05+00:00"

    summary = env.poll(board_id, ok(edited(Ats.GREENHOUSE, change)), at(1))

    assert summary.changed == 1
    first = parse(Ats.GREENHOUSE, edited(Ats.GREENHOUSE, change))[0]
    assert env.sources()[first.external_id]["published_at"] == first.published_at


@pytest.mark.parametrize(
    ("old_location", "new_location"),
    [
        ("Tel Aviv, Israel", "London, United Kingdom"),
        ("London, United Kingdom", "Tel Aviv, Israel"),
    ],
)
def test_ac4_in_israel_follows_the_location_but_a_change_is_never_announced(
    env: Env, old_location: str, new_location: str
) -> None:
    def set_to(location: str) -> bytes:
        return edited(
            Ats.GREENHOUSE, lambda items: set_location(Ats.GREENHOUSE, items[0], location)
        )

    assert is_in_israel(old_location) != is_in_israel(new_location)
    board_id = env.new_board(Ats.GREENHOUSE)
    env.poll(board_id, ok(set_to(old_location)), at(0))
    target = parse(Ats.GREENHOUSE, set_to(old_location))[0].external_id
    assert env.golden_of(target)["in_israel"] is is_in_israel(old_location)
    announced = env.events("posting.discovered")

    summary = env.poll(board_id, ok(set_to(new_location)), at(1))

    assert summary.changed == 1
    assert summary.discovered == ()
    assert env.golden_of(target)["in_israel"] is is_in_israel(new_location)
    assert env.golden_of(target)["location"] == new_location
    assert env.events("posting.discovered") == announced


def test_ac4_a_job_that_moves_to_another_board_of_the_same_ats_follows_it(env: Env) -> None:
    board_a = env.new_board(Ats.GREENHOUSE, "board-a")
    board_b = env.new_board(Ats.GREENHOUSE, "board-b")
    body = fixture_body(Ats.GREENHOUSE, clean=True)
    env.poll(board_a, ok(body), at(0))

    summary = env.poll(board_b, ok(body), at(1))

    assert summary.new == 0
    assert {row["board_id"] for row in env.sources().values()} == {board_b}
    # Board A has no open rows any more, so polling it empty must not touch them.
    env.poll(board_a, ok(empty_body(Ats.GREENHOUSE)), at(2))
    assert {row["missed_runs"] for row in env.sources().values()} == {0}
    assert {row["closed_at"] for row in env.sources().values()} == {None}


# ------------------------------------------------------------------ criterion 5


@pytest.mark.parametrize("ats", ALL_ATS)
def test_ac5_missing_from_two_consecutive_polls_closes_the_posting(env: Env, ats: Ats) -> None:
    board_id = env.new_board(ats)
    full = fixture_body(ats, clean=True)
    target = parse(ats, full)[0].external_id
    others = [p.external_id for p in parse(ats, full)[1:]]
    env.poll(board_id, ok(full), at(0))
    smaller = without(ats, target)

    one_miss = env.poll(board_id, ok(smaller), at(1))

    assert one_miss.closed == 0
    row = env.sources()[target]
    assert row["missed_runs"] == 1
    assert row["closed_at"] is None
    assert env.golden_of(target)["closed_at"] is None
    for other in others:
        assert env.sources()[other]["missed_runs"] == 0
        assert env.sources()[other]["last_seen_at"] == at(1)

    two_misses = env.poll(board_id, ok(smaller), at(2))

    assert two_misses.closed == 1
    assert two_misses.new == 0
    assert two_misses.changed == 0
    row = env.sources()[target]
    assert row["closed_at"] == at(2)
    assert row["missed_runs"] == 2
    assert row["last_seen_at"] == at(0)
    golden = env.golden_of(target)
    assert golden["closed_at"] == at(2)
    assert golden["last_seen_at"] == at(0)
    for other in others:
        assert env.sources()[other]["closed_at"] is None
        assert env.golden_of(other)["closed_at"] is None
    assert env.runs()[2]["items_closed"] == 1

    # A closed posting that stays missing is not closed again.
    third = env.poll(board_id, ok(smaller), at(3))
    assert third.closed == 0
    assert env.sources()[target]["closed_at"] == at(2)
    assert env.golden_of(target)["closed_at"] == at(2)


@pytest.mark.parametrize("ats", ALL_ATS)
def test_ac5_missing_from_one_poll_only_does_not_close(env: Env, ats: Ats) -> None:
    board_id = env.new_board(ats)
    full = fixture_body(ats, clean=True)
    target = parse(ats, full)[0].external_id
    env.poll(board_id, ok(full), at(0))
    env.poll(board_id, ok(without(ats, target)), at(1))
    assert env.sources()[target]["missed_runs"] == 1

    back = env.poll(board_id, ok(full), at(2))

    row = env.sources()[target]
    assert row["missed_runs"] == 0
    assert row["closed_at"] is None
    assert row["last_seen_at"] == at(2)
    assert back.closed == 0
    assert back.changed == 0  # it was never closed, so it is not a reopen
    # One more miss starts the count from zero again: still open.
    env.poll(board_id, ok(without(ats, target)), at(3))
    assert env.sources()[target]["missed_runs"] == 1
    assert env.sources()[target]["closed_at"] is None


@pytest.mark.parametrize("ats", ALL_ATS)
def test_ac5_an_empty_but_valid_body_counts_as_a_miss_for_every_open_posting(
    env: Env, ats: Ats
) -> None:
    board_id = env.new_board(ats)
    body = fixture_body(ats, clean=True)
    count = len(parse(ats, body))
    env.poll(board_id, ok(body), at(0))

    first = env.poll(board_id, ok(empty_body(ats)), at(1))

    assert first.status == RunStatus.OK
    assert first.closed == 0
    assert {row["missed_runs"] for row in env.sources().values()} == {1}

    second = env.poll(board_id, ok(empty_body(ats)), at(2))

    assert second.closed == count
    assert {row["closed_at"] for row in env.sources().values()} == {at(2)}
    assert {row["closed_at"] for row in env.postings().values()} == {at(2)}


def test_ac5_closing_only_looks_at_the_polled_board(env: Env) -> None:
    board_a = env.new_board(Ats.GREENHOUSE, "board-a")
    board_b = env.new_board(Ats.GREENHOUSE, "board-b")

    def shift_ids(items: list[dict[str, Any]]) -> None:
        for job in items:
            job["id"] = int(job["id"]) + 5000

    env.poll(board_a, ok(fixture_body(Ats.GREENHOUSE, clean=True)), at(0))
    env.poll(board_b, ok(edited(Ats.GREENHOUSE, shift_ids)), at(0))
    b_ids = {p.external_id for p in parse(Ats.GREENHOUSE, edited(Ats.GREENHOUSE, shift_ids))}

    env.poll(board_a, ok(empty_body(Ats.GREENHOUSE)), at(1))
    env.poll(board_a, ok(empty_body(Ats.GREENHOUSE)), at(2))

    for ext_id, row in env.sources().items():
        if ext_id in b_ids:
            assert row["closed_at"] is None
            assert row["missed_runs"] == 0
            assert row["last_seen_at"] == at(0)
        else:
            assert row["closed_at"] == at(2)


# ------------------------------------------------------------------ criterion 6


@pytest.mark.parametrize("ats", ALL_ATS)
def test_ac6_a_closed_posting_that_comes_back_is_reopened_quietly(env: Env, ats: Ats) -> None:
    board_id = env.new_board(ats)
    full = fixture_body(ats, clean=True)
    target = parse(ats, full)[0].external_id
    env.poll(board_id, ok(full), at(0))
    env.poll(board_id, ok(without(ats, target)), at(1))
    env.poll(board_id, ok(without(ats, target)), at(2))
    assert env.sources()[target]["closed_at"] == at(2)
    announced = env.events("posting.discovered")
    golden_id = env.sources()[target]["posting_id"]

    back = env.poll(board_id, ok(full), at(3))

    assert (back.new, back.changed, back.closed) == (0, 1, 0)
    assert back.discovered == ()
    row = env.sources()[target]
    golden = env.postings()[golden_id]
    assert row["closed_at"] is None
    assert golden["closed_at"] is None
    assert row["missed_runs"] == 0
    assert row["first_seen_at"] == at(0)
    assert golden["first_seen_at"] == at(0)
    assert row["last_seen_at"] == at(3)
    assert golden["last_seen_at"] == at(3)
    assert golden["updated_at"] == at(3)
    assert row["posting_id"] == golden_id  # still the same golden row, not a new one
    assert env.count("core.posting") == len(parse(ats, full))
    assert env.events("posting.discovered") == announced
    assert env.runs()[3]["items_changed"] == 1


def test_ac6_a_reopened_posting_with_a_new_title_is_one_change_not_two(env: Env) -> None:
    ats = Ats.GREENHOUSE
    board_id = env.new_board(ats)
    full = fixture_body(ats, clean=True)
    target = parse(ats, full)[0].external_id
    env.poll(board_id, ok(full), at(0))
    env.poll(board_id, ok(without(ats, target)), at(1))
    env.poll(board_id, ok(without(ats, target)), at(2))

    back = env.poll(
        board_id,
        ok(edited(ats, lambda items: set_title(ats, items[0], "Back with a new title"))),
        at(3),
    )

    assert back.changed == 1
    assert env.sources()[target]["title"] == "Back with a new title"
    assert env.golden_of(target)["title"] == "Back with a new title"
    assert env.sources()[target]["closed_at"] is None
