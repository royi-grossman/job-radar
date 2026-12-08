"""Polling boards once, against Postgres and a local raw store."""

import itertools
import json
import logging
from datetime import timedelta
from typing import Any

import httpx
import pytest

from job_radar.db.api import BoardStatus
from job_radar.feeds.api import Ats
from job_radar.poller.api import PollRunSummary, poll_boards
from tests.poller.acceptance.support import (
    COMEET_HOST,
    GREENHOUSE_HOST,
    LEVER_HOST,
    NOW,
    SECRET,
    Env,
    FakeTime,
    Site,
    at,
    external_ids,
    feed_body,
    make_client,
)

GH = f"https://{GREENHOUSE_HOST}/v1/boards"
LEVER = f"https://{LEVER_HOST}/v0/postings"
COMEET = f"https://{COMEET_HOST}/careers-api/2.0/company"


def jobs_url(ats: Ats, token: str = "acme", uid: str = "41.AB1") -> str:
    return {
        Ats.GREENHOUSE: f"{GH}/{token}/jobs",
        Ats.LEVER: f"{LEVER}/{token}",
        Ats.COMEET: f"{COMEET}/{uid}/positions",
    }[ats]


def serve(site: Site, ats: Ats, token: str = "acme", **kwargs: Any) -> bytes:
    body = feed_body(ats)
    site.add(jobs_url(ats, token), content=body, **kwargs)
    return body


def board_for(env: Env, ats: Ats, token: str = "acme", **kwargs: Any) -> int:
    if ats is Ats.COMEET:
        return env.new_comeet_board(api_token="TOKEN-ABC-123", status=BoardStatus.OK, **kwargs)
    return env.new_board(ats, token, status=BoardStatus.OK, **kwargs)


def run(
    env: Env,
    site: Site,
    clock: FakeTime,
    *,
    now: Any = NOW,
    **kwargs: Any,
) -> PollRunSummary:
    with make_client(site, clock) as client:
        return poll_boards(env.factory, client, env.store, lambda: now, **kwargs)


# ---------------------------------------------------------------- one board per hiring system


@pytest.mark.parametrize("ats", list(Ats))
def test_postings_are_saved_through_the_normal_poll_record(
    env: Env, site: Site, clock: FakeTime, ats: Ats
) -> None:
    board_id = board_for(env, ats)
    body = serve(site, ats)
    summary = run(env, site, clock)
    expected = external_ids(ats, body)
    assert expected
    assert summary.polled == 1
    assert summary.ok == 1
    assert summary.failed == 0
    assert summary.new == len(expected)
    assert sorted(row["external_id"] for row in env.sources()) == sorted(expected)
    runs = env.runs()
    assert [r["status"] for r in runs] == ["ok"]
    assert len(env.raw_keys(ats)) == 1
    assert env.board(board_id)["last_polled_at"] == NOW


def test_greenhouse_jobs_url_asks_for_content(env: Env, site: Site, clock: FakeTime) -> None:
    board_for(env, Ats.GREENHOUSE, "acme")
    serve(site, Ats.GREENHOUSE, "acme")
    run(env, site, clock)
    assert site.paths() == [f"{GREENHOUSE_HOST}/v1/boards/acme/jobs"]
    assert site.query_of() == {"content": ["true"]}


def test_lever_jobs_url_asks_for_json(env: Env, site: Site, clock: FakeTime) -> None:
    board_for(env, Ats.LEVER, "acme-robotics")
    serve(site, Ats.LEVER, "acme-robotics")
    run(env, site, clock)
    assert site.paths() == [f"{LEVER_HOST}/v0/postings/acme-robotics"]
    assert site.query_of() == {"mode": ["json"]}


def test_comeet_jobs_url_uses_the_stored_uid_and_token(
    env: Env, site: Site, clock: FakeTime
) -> None:
    env.new_comeet_board(uid="77.XY7", api_token="TOKEN-XYZ", status=BoardStatus.OK)
    site.add(jobs_url(Ats.COMEET, uid="77.XY7"), content=feed_body(Ats.COMEET))
    run(env, site, clock)
    assert site.paths() == [f"{COMEET_HOST}/careers-api/2.0/company/77.XY7/positions"]
    assert site.query_of() == {"token": ["TOKEN-XYZ"], "details": ["true"]}


def test_user_agent_is_sent_when_polling(env: Env, site: Site, clock: FakeTime) -> None:
    board_for(env, Ats.GREENHOUSE)
    serve(site, Ats.GREENHOUSE)
    run(env, site, clock)
    assert site.requests[0].headers["user-agent"].startswith("job-radar/")


# ---------------------------------------------------------------- etag


def test_etag_is_stored_and_sent_the_next_time(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = board_for(env, Ats.GREENHOUSE)
    serve(site, Ats.GREENHOUSE, headers={"ETag": '"v1"'})
    run(env, site, clock)
    assert env.board(board_id)["etag"] == '"v1"'
    assert "if-none-match" not in site.requests[0].headers
    serve(site, Ats.GREENHOUSE, headers={"ETag": '"v1"'})
    run(env, site, clock, now=at(1))
    assert site.requests[1].headers["if-none-match"] == '"v1"'


def test_not_modified_answer_is_counted_and_changes_nothing(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_id = board_for(env, Ats.GREENHOUSE, etag='"v1"')
    site.add(jobs_url(Ats.GREENHOUSE), status=304, headers={"ETag": '"v1"'})
    summary = run(env, site, clock)
    assert summary.not_modified == 1
    assert summary.ok == 0
    assert summary.failed == 0
    assert summary.new == 0
    assert [r["status"] for r in env.runs()] == ["not_modified"]
    assert env.sources() == []
    assert env.board(board_id)["etag"] == '"v1"'


@pytest.mark.parametrize("ats", [Ats.LEVER, Ats.COMEET])
def test_hiring_systems_without_etag_support_get_no_conditional_request(
    env: Env, site: Site, clock: FakeTime, ats: Ats
) -> None:
    board_for(env, ats, "acme-robotics", etag='"stale"')
    serve(site, ats, "acme-robotics")
    run(env, site, clock)
    assert "if-none-match" not in site.requests[0].headers


# ---------------------------------------------------------------- statuses and filters


def test_only_pollable_statuses_are_polled(env: Env, site: Site, clock: FakeTime) -> None:
    pollable = {}
    skipped = {}
    for status in BoardStatus:
        token = f"co-{status.value.replace('_', '-')}"
        board_id = env.new_board(Ats.GREENHOUSE, token, status=status)
        site.add(jobs_url(Ats.GREENHOUSE, token), content=feed_body(Ats.GREENHOUSE))
        if status in {BoardStatus.OK, BoardStatus.STALE, BoardStatus.UNHEALTHY}:
            pollable[token] = board_id
        else:
            skipped[token] = board_id
    summary = run(env, site, clock)
    polled_tokens = {key.split("/")[3] for key in site.paths()}
    assert polled_tokens == set(pollable)
    assert summary.polled == 3
    for board_id in skipped.values():
        assert env.board(board_id)["last_polled_at"] is None


def test_filter_by_hiring_system(env: Env, site: Site, clock: FakeTime) -> None:
    board_for(env, Ats.GREENHOUSE, "gh-co")
    board_for(env, Ats.LEVER, "lv-co")
    serve(site, Ats.GREENHOUSE, "gh-co")
    serve(site, Ats.LEVER, "lv-co")
    summary = run(env, site, clock, ats=Ats.LEVER)
    assert site.hosts() == [LEVER_HOST]
    assert summary.polled == 1


def test_filter_by_board_ids(env: Env, site: Site, clock: FakeTime) -> None:
    first = board_for(env, Ats.GREENHOUSE, "one")
    second = board_for(env, Ats.GREENHOUSE, "two")
    third = board_for(env, Ats.GREENHOUSE, "three")
    for token in ("one", "two", "three"):
        serve(site, Ats.GREENHOUSE, token)
    summary = run(env, site, clock, board_ids=[third, first])
    assert summary.polled == 2
    assert site.paths() == [
        f"{GREENHOUSE_HOST}/v1/boards/one/jobs",
        f"{GREENHOUSE_HOST}/v1/boards/three/jobs",
    ]
    assert env.board(second)["last_polled_at"] is None


@pytest.mark.parametrize(
    "status", [BoardStatus.PENDING_REVIEW, BoardStatus.PAUSED, BoardStatus.OFF]
)
def test_explicit_board_with_an_unpollable_status_is_skipped_with_a_warning(
    env: Env, site: Site, clock: FakeTime, caplog: pytest.LogCaptureFixture, status: BoardStatus
) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "acme", status=status)
    serve(site, Ats.GREENHOUSE)
    caplog.set_level(logging.DEBUG)
    summary = run(env, site, clock, board_ids=[board_id])
    assert site.requests == []
    assert summary.polled == 0
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_limit_caps_the_number_of_boards(env: Env, site: Site, clock: FakeTime) -> None:
    ids = [board_for(env, Ats.GREENHOUSE, f"co{n}") for n in range(3)]
    for n in range(3):
        serve(site, Ats.GREENHOUSE, f"co{n}")
    summary = run(env, site, clock, limit=2)
    assert summary.polled == 2
    assert env.board(ids[2])["last_polled_at"] is None


def test_nothing_to_poll_is_an_empty_summary(env: Env, site: Site, clock: FakeTime) -> None:
    summary = run(env, site, clock)
    assert summary == PollRunSummary(0, 0, 0, 0, 0, 0, 0, 0, 0)
    assert site.requests == []


# ---------------------------------------------------------------- recent boards


def test_board_polled_a_few_minutes_ago_is_skipped(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = board_for(env, Ats.GREENHOUSE, last_polled_at=NOW - timedelta(minutes=5))
    serve(site, Ats.GREENHOUSE)
    summary = run(env, site, clock)
    assert site.requests == []
    assert summary.skipped_recent == 1
    assert summary.polled == 0
    assert env.board(board_id)["last_polled_at"] == NOW - timedelta(minutes=5)


def test_board_polled_long_ago_is_polled(env: Env, site: Site, clock: FakeTime) -> None:
    board_for(env, Ats.GREENHOUSE, last_polled_at=NOW - timedelta(minutes=11))
    serve(site, Ats.GREENHOUSE)
    summary = run(env, site, clock)
    assert summary.skipped_recent == 0
    assert summary.polled == 1


def test_minimum_interval_is_a_parameter(env: Env, site: Site, clock: FakeTime) -> None:
    board_for(env, Ats.GREENHOUSE, last_polled_at=NOW - timedelta(minutes=30))
    serve(site, Ats.GREENHOUSE)
    assert run(env, site, clock, min_interval=timedelta(hours=1)).skipped_recent == 1
    assert run(env, site, clock, min_interval=timedelta(minutes=5)).polled == 1


def test_second_run_right_after_the_first_skips_the_board(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_for(env, Ats.GREENHOUSE)
    serve(site, Ats.GREENHOUSE)
    assert run(env, site, clock).polled == 1
    second = run(env, site, clock, now=NOW + timedelta(minutes=1))
    assert second.skipped_recent == 1
    assert len(site.requests) == 1


# ---------------------------------------------------------------- order and pacing


def test_boards_are_grouped_by_host_and_ascending_by_id_within_a_host(
    env: Env, site: Site, clock: FakeTime
) -> None:
    for ats, token in [
        (Ats.GREENHOUSE, "g1"),
        (Ats.LEVER, "l1"),
        (Ats.GREENHOUSE, "g2"),
        (Ats.LEVER, "l2"),
        (Ats.GREENHOUSE, "g3"),
    ]:
        board_for(env, ats, token)
        serve(site, ats, token)
    run(env, site, clock)
    hosts = site.hosts()
    changes = sum(1 for a, b in itertools.pairwise(hosts) if a != b)
    assert changes == 1, hosts
    gh = [k.split("/")[3] for k in site.paths() if k.startswith(GREENHOUSE_HOST)]
    lv = [k.split("/")[3] for k in site.paths() if k.startswith(LEVER_HOST)]
    assert gh == ["g1", "g2", "g3"]
    assert lv == ["l1", "l2"]


def test_same_host_boards_are_paced_and_other_hosts_are_not(
    env: Env, site: Site, clock: FakeTime
) -> None:
    for ats, token in [(Ats.GREENHOUSE, "g1"), (Ats.GREENHOUSE, "g2"), (Ats.LEVER, "l1")]:
        board_for(env, ats, token)
        serve(site, ats, token)
    run(env, site, clock)
    assert len(clock.sleeps) == 1
    assert clock.sleeps[0] >= 0.99


# ---------------------------------------------------------------- failures


def test_http_error_counts_as_failed_and_the_run_goes_on(
    env: Env, site: Site, clock: FakeTime
) -> None:
    bad = board_for(env, Ats.GREENHOUSE, "bad")
    good = board_for(env, Ats.GREENHOUSE, "good")
    site.add(jobs_url(Ats.GREENHOUSE, "bad"), status=500, content=b"oops")
    serve(site, Ats.GREENHOUSE, "good")
    summary = run(env, site, clock)
    assert summary.failed == 1
    assert summary.ok == 1
    assert summary.polled == 2
    assert [r["status"] for r in env.runs()] == ["failed", "ok"]
    assert env.board(bad)["consecutive_failures"] == 1
    assert env.board(good)["consecutive_failures"] == 0
    assert env.sources()


def test_network_error_counts_as_failed_and_the_run_goes_on(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_for(env, Ats.GREENHOUSE, "bad")
    board_for(env, Ats.GREENHOUSE, "good")
    serve(site, Ats.GREENHOUSE, "good")

    def sometimes(request: httpx.Request) -> httpx.Response:
        if "/bad/" in request.url.path:
            raise httpx.ReadTimeout("timed out")
        return site(request)

    with make_client(httpx.MockTransport(sometimes), clock) as client:
        summary = poll_boards(env.factory, client, env.store, lambda: NOW)
    assert summary.failed == 1
    assert summary.ok == 1


def test_blocked_answer_is_counted_as_blocked(env: Env, site: Site, clock: FakeTime) -> None:
    board_for(env, Ats.GREENHOUSE, "acme")
    site.add(jobs_url(Ats.GREENHOUSE), status=429, content=b"slow down")
    summary = run(env, site, clock)
    assert summary.blocked == 1
    assert summary.failed == 0
    assert [r["status"] for r in env.runs()] == ["blocked"]


def test_unparseable_body_counts_as_failed_not_a_crash(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_for(env, Ats.GREENHOUSE, "bad")
    board_for(env, Ats.GREENHOUSE, "good")
    site.add(jobs_url(Ats.GREENHOUSE, "bad"), content=b"<html>not json</html>")
    serve(site, Ats.GREENHOUSE, "good")
    summary = run(env, site, clock)
    assert summary.failed == 1
    assert summary.ok == 1


def test_oversized_answer_counts_as_failed(env: Env, site: Site, clock: FakeTime) -> None:
    board_for(env, Ats.GREENHOUSE, "acme")
    site.add(jobs_url(Ats.GREENHOUSE), content=b"x" * 5000)
    with make_client(site, clock, max_bytes=1000) as client:
        summary = poll_boards(env.factory, client, env.store, lambda: NOW)
    assert summary.failed == 1
    assert env.sources() == []


def test_an_exception_for_one_board_is_rolled_back_and_the_run_goes_on(
    env: Env, site: Site, clock: FakeTime, caplog: pytest.LogCaptureFixture
) -> None:
    first = board_for(env, Ats.GREENHOUSE, "first")
    second = board_for(env, Ats.LEVER, "second")
    # a lone surrogate in a title cannot be encoded for the database when the row is written
    poisoned = json.loads(feed_body(Ats.GREENHOUSE))
    poisoned["jobs"][0]["title"] = "Engineer \ud800 broken"
    site.add(jobs_url(Ats.GREENHOUSE, "first"), content=json.dumps(poisoned).encode("ascii"))
    serve(site, Ats.LEVER, "second")
    caplog.set_level(logging.DEBUG)
    summary = run(env, site, clock)
    assert summary.failed == 1
    assert summary.ok == 1
    assert env.board(second)["last_polled_at"] == NOW
    assert env.board(first)["last_polled_at"] is None
    assert all(row["board_id"] != first for row in env.sources())
    assert env.sources()


def test_comeet_board_without_a_token_is_not_fetched(
    env: Env, site: Site, clock: FakeTime, caplog: pytest.LogCaptureFixture
) -> None:
    env.new_comeet_board(slug="no-token", uid="10.AAA", status=BoardStatus.OK)
    board_for(env, Ats.GREENHOUSE, "good")
    serve(site, Ats.GREENHOUSE, "good")
    caplog.set_level(logging.DEBUG)
    summary = run(env, site, clock)
    assert COMEET_HOST not in site.hosts()
    assert summary.failed == 1
    assert summary.ok == 1
    assert "check-boards" in caplog.text


# ---------------------------------------------------------------- what changed


def test_new_changed_and_closed_counts_come_from_each_poll(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_for(env, Ats.GREENHOUSE)
    first_body = feed_body(Ats.GREENHOUSE)
    ids = external_ids(Ats.GREENHOUSE, first_body)
    assert len(ids) >= 2
    site.add(jobs_url(Ats.GREENHOUSE), content=first_body)
    first = run(env, site, clock)
    assert first.new == len(ids)
    assert first.changed == 0
    assert first.closed == 0

    second_body = feed_body(
        Ats.GREENHOUSE, drop=[ids[0]], retitle={ids[1]: "Principal Widget Wrangler"}
    )
    site.add(jobs_url(Ats.GREENHOUSE), content=second_body)
    second = run(env, site, clock, now=at(1))
    assert second.new == 0
    assert second.changed == 1
    assert second.ok == 1
    # a posting is closed only after it is missing from several polls in a row
    closed = second.closed
    for hour in range(2, 8):
        closed += run(env, site, clock, now=at(hour)).closed
    assert closed == 1


def test_totals_add_up_over_several_boards(env: Env, site: Site, clock: FakeTime) -> None:
    expected = 0
    for ats, token in [(Ats.GREENHOUSE, "g1"), (Ats.LEVER, "l1"), (Ats.COMEET, "c1")]:
        board_for(env, ats, token)
        expected += len(external_ids(ats, serve(site, ats, token)))
    summary = run(env, site, clock)
    assert summary.polled == 3
    assert summary.ok == 3
    assert summary.new == expected
    assert len(env.sources()) == expected


def test_each_board_is_committed_on_its_own(env: Env, site: Site, clock: FakeTime) -> None:
    first = board_for(env, Ats.GREENHOUSE, "one")
    board_for(env, Ats.GREENHOUSE, "two")
    serve(site, Ats.GREENHOUSE, "one")

    def second_board_blows_up(request: httpx.Request) -> httpx.Response:
        if "/two/" in request.url.path:
            raise httpx.ConnectError("refused")
        return site(request)

    with make_client(httpx.MockTransport(second_board_blows_up), clock) as client:
        poll_boards(env.factory, client, env.store, lambda: NOW)
    assert env.board(first)["last_polled_at"] == NOW
    assert env.sources()


# ---------------------------------------------------------------- privacy


def test_poll_logs_never_contain_the_comeet_token_or_a_query_string(
    env: Env, site: Site, clock: FakeTime, caplog: pytest.LogCaptureFixture
) -> None:
    env.new_comeet_board(api_token=SECRET, status=BoardStatus.OK)
    caplog.set_level(logging.DEBUG)
    # one answer, one error, one blocked: every code path that logs
    site.add(jobs_url(Ats.COMEET), status=500, content=b"oops")
    run(env, site, clock)
    site.add(jobs_url(Ats.COMEET), status=403, content=b"no")
    run(env, site, clock, now=at(1))
    site.add(jobs_url(Ats.COMEET), content=feed_body(Ats.COMEET))
    run(env, site, clock, now=at(2))

    def explode(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    with make_client(httpx.MockTransport(explode), clock) as client:
        poll_boards(env.factory, client, env.store, lambda: at(3))
    assert SECRET not in caplog.text
    assert "details=true" not in caplog.text
    assert all(SECRET not in str(r.exc_info) for r in caplog.records if r.exc_info)
