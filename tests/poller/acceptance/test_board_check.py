"""Board name check against Postgres: approve, review, reject, fail, pause."""

import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from sqlalchemy.orm import Session

from job_radar.db.api import BoardStatus
from job_radar.feeds.api import Ats
from job_radar.poller.api import CheckOutcome, check_board, check_pending_boards
from job_radar.resolve.api import MatchOutcome, best_match
from tests.poller.acceptance.support import (
    COMEET_HOST,
    GREENHOUSE_HOST,
    LEVER_HOST,
    SECRET,
    Env,
    FakeTime,
    Site,
    comeet_page,
    make_client,
)

GH = f"https://{GREENHOUSE_HOST}/v1/boards"
COMEET_PAGE = f"https://{COMEET_HOST}/jobs"


def check_one(env: Env, site: Site, board_id: int, clock: FakeTime) -> Any:
    with make_client(site, clock) as client, Session(env.db.core) as session:
        return check_board(session, client, board_id)


def gh_name(site: Site, token: str, name: Any) -> None:
    site.add_json(f"{GH}/{token}", {"name": name})


# ---------------------------------------------------------------- preconditions on names


def test_name_pairs_used_below_have_the_outcome_the_tests_assume() -> None:
    assert best_match("Acme Robotics", ["Acme Robotics"]).outcome is MatchOutcome.ACCEPT
    assert best_match("Zenith Robotics", ["Zenith Labs"]).outcome is MatchOutcome.REVIEW
    assert best_match("Quokka Dynamics", ["Pelican Foods"]).outcome is MatchOutcome.REJECT


# ---------------------------------------------------------------- greenhouse


def test_greenhouse_matching_name_is_approved(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "acme", company="Acme Robotics")
    gh_name(site, "acme", "Acme Robotics")
    check = check_one(env, site, board_id, clock)
    assert check.board_id == board_id
    assert check.outcome is CheckOutcome.APPROVED
    assert check.board_name == "Acme Robotics"
    assert check.score == pytest.approx(100.0)
    assert check.reason
    row = env.board(board_id)
    assert row["status"] == BoardStatus.OK.value
    assert row["match_score"] == pytest.approx(100.0)


def test_greenhouse_check_requests_the_board_endpoint(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "acme")
    gh_name(site, "acme", "Acme Robotics")
    check_one(env, site, board_id, clock)
    assert site.urls() == [f"{GH}/acme"]


def test_greenhouse_similar_name_goes_to_review(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "zenith", company="Zenith Labs")
    gh_name(site, "zenith", "Zenith Robotics")
    check = check_one(env, site, board_id, clock)
    assert check.outcome is CheckOutcome.REVIEW
    assert check.score is not None
    assert 60 <= check.score < 90
    row = env.board(board_id)
    assert row["status"] == BoardStatus.PENDING_REVIEW.value
    assert row["match_score"] == pytest.approx(check.score, abs=0.01)


def test_greenhouse_unrelated_name_is_rejected(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "pelican", company="Pelican Foods")
    gh_name(site, "pelican", "Quokka Dynamics")
    check = check_one(env, site, board_id, clock)
    assert check.outcome is CheckOutcome.REJECTED
    row = env.board(board_id)
    assert row["status"] == BoardStatus.OFF.value
    assert row["match_score"] is not None
    assert row["match_score"] < 60


def test_name_is_compared_with_the_domain_stem(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = env.new_board(
        Ats.GREENHOUSE, "pelican", company="Holding Group Two", domain="pelican.co.il"
    )
    gh_name(site, "pelican", "Pelican")
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.APPROVED


def test_name_is_compared_with_the_hebrew_name(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = env.new_board(
        Ats.GREENHOUSE, "acme", company="Something Else Entirely", name_he="אקמה רובוטיקה"
    )
    gh_name(site, "acme", "אקמה רובוטיקה")
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.APPROVED


def test_name_is_compared_with_the_legal_hebrew_name(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = env.new_board(
        Ats.GREENHOUSE,
        "acme",
        company="Something Else Entirely",
        name_he="שם אחר לגמרי",
        legal_name_he="אקמה רובוטיקה בעמ",
    )
    gh_name(site, "acme", "אקמה רובוטיקה")
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.APPROVED


def test_best_of_all_company_names_counts(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = env.new_board(
        Ats.GREENHOUSE, "acme", company="Unrelated Holdings", domain="acme.com"
    )
    gh_name(site, "acme", "Acme")
    check = check_one(env, site, board_id, clock)
    assert check.outcome is CheckOutcome.APPROVED


# ---------------------------------------------------------------- lever


def lever_answers(site: Site, slug: str, status: int = 200) -> None:
    site.add(f"https://{LEVER_HOST}/v0/postings/{slug}", status=status, content=b"[]")


def test_lever_candidate_is_the_slug_as_words_after_one_request(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_id = env.new_board(Ats.LEVER, "acme_robotics", company="Acme Robotics")
    lever_answers(site, "acme_robotics")
    check = check_one(env, site, board_id, clock)
    assert check.outcome is CheckOutcome.APPROVED
    assert site.hosts() == [LEVER_HOST]
    assert site.paths() == [f"{LEVER_HOST}/v0/postings/acme_robotics"]
    assert env.board(board_id)["status"] == BoardStatus.OK.value


@pytest.mark.parametrize("slug", ["acme-robotics", "acme.robotics", "acme_robotics"])
def test_lever_slug_separators_become_spaces(
    env: Env, site: Site, clock: FakeTime, slug: str
) -> None:
    board_id = env.new_board(Ats.LEVER, slug, company="Acme Robotics")
    lever_answers(site, slug)
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.APPROVED


def test_lever_similar_slug_goes_to_review(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = env.new_board(Ats.LEVER, "zenith-robotics", company="Zenith Labs")
    lever_answers(site, "zenith-robotics")
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.REVIEW
    assert env.board(board_id)["status"] == BoardStatus.PENDING_REVIEW.value


def test_lever_unrelated_slug_is_rejected(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = env.new_board(Ats.LEVER, "quokka-dynamics", company="Pelican Foods")
    lever_answers(site, "quokka-dynamics")
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.REJECTED
    assert env.board(board_id)["status"] == BoardStatus.OFF.value


def test_lever_board_that_does_not_exist_fails_and_waits(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_id = env.new_board(Ats.LEVER, "acme-robotics", company="Acme Robotics")
    lever_answers(site, "acme-robotics", status=404)
    check = check_one(env, site, board_id, clock)
    assert check.outcome is CheckOutcome.FAILED
    assert env.board(board_id)["status"] == BoardStatus.PENDING_REVIEW.value


# ---------------------------------------------------------------- comeet


def comeet_board(env: Env, **kwargs: Any) -> int:
    return env.new_comeet_board(slug="acme-robotics", uid="41.AB1", **kwargs)


def test_comeet_matching_name_is_approved_and_token_stored(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_id = comeet_board(env)
    site.add(f"{COMEET_PAGE}/acme-robotics/41.AB1", content=comeet_page(name="Acme Robotics"))
    check = check_one(env, site, board_id, clock)
    assert check.outcome is CheckOutcome.APPROVED
    assert check.board_name == "Acme Robotics"
    row = env.board(board_id)
    assert row["status"] == BoardStatus.OK.value
    assert row["extra"]["api_token"] == "TOKEN-ABC-123"
    assert row["extra"]["slug"] == "acme-robotics"
    assert site.urls() == [f"{COMEET_PAGE}/acme-robotics/41.AB1"]


def test_comeet_token_is_stored_even_when_the_name_goes_to_review(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_id = comeet_board(env, company="Zenith Labs")
    site.add(f"{COMEET_PAGE}/acme-robotics/41.AB1", content=comeet_page(name="Zenith Robotics"))
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.REVIEW
    assert env.board(board_id)["extra"]["api_token"] == "TOKEN-ABC-123"


def test_comeet_unrelated_name_is_rejected(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = comeet_board(env, company="Pelican Foods")
    site.add(f"{COMEET_PAGE}/acme-robotics/41.AB1", content=comeet_page(name="Quokka Dynamics"))
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.REJECTED
    assert env.board(board_id)["status"] == BoardStatus.OFF.value


def test_comeet_uid_that_differs_is_stored(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = comeet_board(env)
    site.add(f"{COMEET_PAGE}/acme-robotics/41.AB1", content=comeet_page(uid="99.ZZ9"))
    check_one(env, site, board_id, clock)
    extra = env.board(board_id)["extra"]
    assert (extra["api_uid"], extra["uid"]) == ("99.ZZ9", "41.AB1")


def test_comeet_page_may_call_the_id_uid(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = comeet_board(env)
    site.add(
        f"{COMEET_PAGE}/acme-robotics/41.AB1", content=comeet_page(uid_key="uid", uid="41.AB1")
    )
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.APPROVED
    assert env.board(board_id)["extra"]["api_token"] == "TOKEN-ABC-123"


def test_comeet_data_with_nested_objects_and_text_around_it_is_read(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_id = comeet_board(env)
    page = (
        '<html><script>window.other = {"a": {"b": 1}};</script>'
        '<script>COMPANY_DATA = {"name": "Acme Robotics", "company_uid": "41.AB1", '
        '"token": "TOKEN-ABC-123", "settings": {"theme": {"color": "blue"}, "list": [{"x": 1}]}};'
        '</script><script>var tail = {"z": 2};</script></html>'
    )
    site.add(f"{COMEET_PAGE}/acme-robotics/41.AB1", content=page)
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.APPROVED


def assert_untouched(env: Env, board_id: int, before: dict[str, Any]) -> None:
    after = env.board(board_id)
    assert after == before


def test_comeet_page_without_company_data_fails_and_changes_nothing(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_id = comeet_board(env)
    before = env.board(board_id)
    site.add(
        f"{COMEET_PAGE}/acme-robotics/41.AB1", content="<html><body>No data here</body></html>"
    )
    check = check_one(env, site, board_id, clock)
    assert check.outcome is CheckOutcome.FAILED
    assert check.reason
    assert_untouched(env, board_id, before)


@pytest.mark.parametrize(
    "page",
    [
        comeet_page(token=None),
        comeet_page(name=None),
        comeet_page(name=""),
        comeet_page(token=""),
        "<script>COMPANY_DATA = {not json at all};</script>",
        "<script>COMPANY_DATA = [1, 2, 3];</script>",
        "<script>COMPANY_DATA = ;</script>",
    ],
    ids=[
        "no-token",
        "no-name",
        "empty-name",
        "empty-token",
        "broken-json",
        "not-an-object",
        "empty",
    ],
)
def test_comeet_incomplete_company_data_fails_without_a_crash(
    env: Env, site: Site, clock: FakeTime, page: str
) -> None:
    board_id = comeet_board(env)
    before = env.board(board_id)
    site.add(f"{COMEET_PAGE}/acme-robotics/41.AB1", content=page)
    check = check_one(env, site, board_id, clock)
    assert check.outcome is CheckOutcome.FAILED
    assert_untouched(env, board_id, before)


# ---------------------------------------------------------------- failures


@pytest.mark.parametrize(
    "setup",
    [
        lambda site: site.add(f"{GH}/acme", status=404, content=b"{}"),
        lambda site: site.add(f"{GH}/acme", status=500, content=b"oops"),
        lambda site: site.add(f"{GH}/acme", content=b"<html>not json</html>"),
        lambda site: site.add_json(f"{GH}/acme", {"other": "field"}),
        lambda site: site.add_json(f"{GH}/acme", {"name": ""}),
        lambda site: site.add_json(f"{GH}/acme", {"name": None}),
        lambda site: site.add_json(f"{GH}/acme", ["a", "list"]),
        lambda site: site.add(f"{GH}/acme", content=b""),
    ],
    ids=["404", "500", "html", "no-name", "empty-name", "null-name", "list", "empty-body"],
)
def test_unusable_answer_fails_and_changes_nothing(
    env: Env, site: Site, clock: FakeTime, setup: Callable[[Site], None]
) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "acme")
    before = env.board(board_id)
    setup(site)
    check = check_one(env, site, board_id, clock)
    assert check.outcome is CheckOutcome.FAILED
    assert check.reason
    assert_untouched(env, board_id, before)


def test_network_error_fails_and_changes_nothing(env: Env, clock: FakeTime) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "acme")
    before = env.board(board_id)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out")

    with make_client(httpx.MockTransport(handler), clock) as client, Session(env.db.core) as s:
        check = check_board(s, client, board_id)
    assert check.outcome is CheckOutcome.FAILED
    assert_untouched(env, board_id, before)


@pytest.mark.parametrize("status", [403, 429])
def test_blocked_answer_pauses_the_board(
    env: Env, site: Site, clock: FakeTime, status: int
) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "acme")
    site.add(f"{GH}/acme", status=status, content=b"{}")
    check = check_one(env, site, board_id, clock)
    assert check.outcome is CheckOutcome.FAILED
    row = env.board(board_id)
    assert row["status"] == BoardStatus.PAUSED.value
    assert row["match_score"] is None


def test_comeet_blocked_page_pauses_the_board(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = comeet_board(env)
    site.add(f"{COMEET_PAGE}/acme-robotics/41.AB1", status=403, content="denied")
    assert check_one(env, site, board_id, clock).outcome is CheckOutcome.FAILED
    assert env.board(board_id)["status"] == BoardStatus.PAUSED.value


def test_failed_board_is_checked_again_on_the_next_run(
    env: Env, site: Site, clock: FakeTime
) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "acme")
    site.add(f"{GH}/acme", status=500, content=b"oops")
    with make_client(site, clock) as client:
        first = check_pending_boards(env.factory, client)
        gh_name(site, "acme", "Acme Robotics")
        second = check_pending_boards(env.factory, client)
    assert [c.outcome for c in first] == [CheckOutcome.FAILED]
    assert [c.outcome for c in second] == [CheckOutcome.APPROVED]
    assert env.board(board_id)["status"] == BoardStatus.OK.value


# ---------------------------------------------------------------- check_pending_boards


def test_each_check_is_committed_on_its_own(env: Env, site: Site, clock: FakeTime) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "acme")
    gh_name(site, "acme", "Acme Robotics")
    with make_client(site, clock) as client, Session(env.db.core) as session:
        check_board(session, client, board_id)
        # no commit by the caller: the board check commits itself
        assert env.board(board_id)["status"] == BoardStatus.OK.value


def test_pending_boards_are_checked_in_ascending_id_order(
    env: Env, site: Site, clock: FakeTime
) -> None:
    ids = [env.new_board(Ats.GREENHOUSE, f"acme{n}", company="Acme Robotics") for n in range(3)]
    for n in range(3):
        gh_name(site, f"acme{n}", "Acme Robotics")
    with make_client(site, clock) as client:
        checks = check_pending_boards(env.factory, client)
    assert [c.board_id for c in checks] == sorted(ids)
    assert site.paths() == [f"{GREENHOUSE_HOST}/v1/boards/acme{n}" for n in range(3)]
    assert all(c.outcome is CheckOutcome.APPROVED for c in checks)


def test_one_failing_board_does_not_stop_the_others(env: Env, site: Site, clock: FakeTime) -> None:
    first = env.new_board(Ats.GREENHOUSE, "bad", company="Acme Robotics")
    second = env.new_board(Ats.GREENHOUSE, "good", company="Acme Robotics")
    site.add(f"{GH}/bad", status=500, content=b"oops")
    gh_name(site, "good", "Acme Robotics")
    with make_client(site, clock) as client:
        checks = check_pending_boards(env.factory, client)
    assert [(c.board_id, c.outcome) for c in checks] == [
        (first, CheckOutcome.FAILED),
        (second, CheckOutcome.APPROVED),
    ]
    assert env.board(first)["status"] == BoardStatus.PENDING_REVIEW.value
    assert env.board(second)["status"] == BoardStatus.OK.value


def test_limit_caps_the_number_of_checks(env: Env, site: Site, clock: FakeTime) -> None:
    ids = [env.new_board(Ats.LEVER, f"acme-robotics{n}", company="Acme Robotics") for n in range(3)]
    with make_client(site, clock) as client:
        checks = check_pending_boards(env.factory, client, limit=2)
    assert [c.board_id for c in checks] == sorted(ids)[:2]
    assert env.board(ids[2])["status"] == BoardStatus.PENDING_REVIEW.value


def test_boards_already_sent_to_review_wait_for_the_owner(
    env: Env, site: Site, clock: FakeTime
) -> None:
    reviewed = env.new_board(Ats.GREENHOUSE, "zenith", company="Zenith Labs", match_score=71.0)
    before = env.board(reviewed)
    with make_client(site, clock) as client:
        checks = check_pending_boards(env.factory, client)
    assert site.requests == []
    assert all(c.board_id != reviewed for c in checks)
    assert env.board(reviewed) == before


def test_reviewed_board_is_skipped_but_fresh_ones_are_checked(
    env: Env, site: Site, clock: FakeTime
) -> None:
    reviewed = env.new_board(Ats.GREENHOUSE, "zenith", company="Zenith Labs", match_score=71.0)
    fresh = env.new_board(Ats.GREENHOUSE, "acme", company="Acme Robotics")
    gh_name(site, "acme", "Acme Robotics")
    with make_client(site, clock) as client:
        checks = check_pending_boards(env.factory, client)
    assert [c.board_id for c in checks] == [fresh]
    assert env.board(reviewed)["status"] == BoardStatus.PENDING_REVIEW.value


@pytest.mark.parametrize(
    "status",
    [BoardStatus.OK, BoardStatus.STALE, BoardStatus.UNHEALTHY, BoardStatus.PAUSED, BoardStatus.OFF],
)
def test_boards_that_are_not_pending_are_not_checked(
    env: Env, site: Site, clock: FakeTime, status: BoardStatus
) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, "acme", status=status)
    gh_name(site, "acme", "Quokka Dynamics")
    with make_client(site, clock) as client:
        checks = check_pending_boards(env.factory, client)
    assert checks == []
    assert site.requests == []
    assert env.board(board_id)["status"] == status.value


def test_nothing_to_check_gives_an_empty_list(env: Env, site: Site, clock: FakeTime) -> None:
    with make_client(site, clock) as client:
        assert check_pending_boards(env.factory, client) == []


def test_checks_of_one_host_are_paced(env: Env, site: Site, clock: FakeTime) -> None:
    for n in range(2):
        env.new_board(Ats.GREENHOUSE, f"acme{n}")
        gh_name(site, f"acme{n}", "Acme Robotics")
    with make_client(site, clock) as client:
        check_pending_boards(env.factory, client)
    assert len(clock.sleeps) == 1
    assert clock.sleeps[0] >= 0.99


# ---------------------------------------------------------------- privacy


def test_check_logs_never_contain_a_query_string(
    env: Env, site: Site, clock: FakeTime, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    ok = comeet_board(env)
    site.add(f"{COMEET_PAGE}/acme-robotics/41.AB1", content=comeet_page(token=SECRET))
    bad = env.new_board(Ats.GREENHOUSE, "bad")
    site.add(f"{GH}/bad", status=500, content=b"oops")
    with make_client(site, clock) as client:
        check_pending_boards(env.factory, client)
    assert ok and bad
    assert SECRET not in caplog.text
    assert "?" not in "".join(r.getMessage() for r in caplog.records if "http" in r.getMessage())
