"""Job boards created from the hiring-system ids in company files."""

import pytest

from job_radar.db.api import BoardStatus
from job_radar.feeds.api import Ats
from tests.companies.acceptance.support import CATEGORY, Env, Upstream, at, company, number

pytestmark = pytest.mark.integration

A, B, C = (number(i) for i in (1, 2, 3))

ALL_THREE = {"comeetId": "acme/12.345", "greenhouseId": "acmegh", "leverId": "acme-lv"}


def test_boards_are_created_pending_review_for_comeet_greenhouse_and_lever(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", **ALL_THREE, breezyId="acme-breezy", linkedinId="acme"))
    upstream.commit()

    summary = env.sync()

    assert summary.boards_created == 3
    boards = env.boards()
    assert len(boards) == 3
    company_id = env.company(A)["id"]
    for board in boards:
        assert board["company_id"] == company_id
        assert board["found_by"] == "techmap"
        assert board["status"] == BoardStatus.PENDING_REVIEW.value
        assert board["tier"] == "normal"
    assert env.board_of(Ats.GREENHOUSE, "acmegh")["extra"] in ({}, None)
    assert env.board_of(Ats.LEVER, "acme-lv")["token"] == "acme-lv"
    comeet = env.board_of(Ats.COMEET, "acme/12.345")
    assert comeet["extra"] == {"slug": "acme", "uid": "12.345"}


def test_malformed_comeet_ids_and_empty_ids_create_no_board_and_do_not_stop_the_sync(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", comeetId="no-slash-here", greenhouseId="acmegh"))
    upstream.put(B, company("Zebra", comeetId="", greenhouseId="", leverId=None))
    upstream.commit()

    summary = env.sync()

    assert summary.created == 2
    assert summary.invalid == 0
    assert summary.boards_created == 1
    assert [(b["ats"], b["token"]) for b in env.boards()] == [("greenhouse", "acmegh")]


def test_a_board_that_exists_for_the_same_company_is_kept_as_it_is(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", greenhouseId="acmegh", categoryId=CATEGORY["Old"]))
    upstream.commit("first")
    env.sync(at(0))
    board_id = env.board_of(Ats.GREENHOUSE, "acmegh")["id"]
    env.set_board_status(board_id, BoardStatus.OK)
    upstream.put(A, company("Acme", greenhouseId="acmegh", categoryId=CATEGORY["New"]))
    upstream.commit("edit")

    summary = env.sync(at(1))

    assert summary.changed == 1
    assert summary.boards_created == 0
    assert summary.board_conflicts == 0
    assert summary.boards_off == 0
    boards = env.boards()
    assert len(boards) == 1
    assert boards[0]["id"] == board_id
    assert boards[0]["status"] == BoardStatus.OK.value


def test_a_board_of_another_company_is_not_moved_and_the_conflict_is_counted(
    env: Env, upstream: Upstream
) -> None:
    owner_id, board_id = env.add_board(Ats.GREENHOUSE, "sharedtoken")
    upstream.put(A, company("Acme", greenhouseId="sharedtoken", leverId="acme-lv"))
    upstream.commit()

    summary = env.sync()

    assert summary.board_conflicts == 1
    assert summary.boards_created == 1  # only the lever board
    shared = env.board_of(Ats.GREENHOUSE, "sharedtoken")
    assert shared["id"] == board_id
    assert shared["company_id"] == owner_id
    assert shared["status"] == BoardStatus.OK.value
    assert shared["found_by"] == "manual"
    assert env.company(A)["id"] != owner_id
    assert env.board_of(Ats.LEVER, "acme-lv")["company_id"] == env.company(A)["id"]
    assert env.count("core.company") == 2


def test_two_techmap_companies_claiming_one_board_give_it_to_one_and_count_a_conflict(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", greenhouseId="sharedtoken"))
    upstream.put(B, company("Acme Twin", greenhouseId="sharedtoken"))
    upstream.commit()

    summary = env.sync()

    assert summary.created == 2
    assert summary.boards_created == 1
    assert summary.board_conflicts == 1
    assert len(env.boards()) == 1


def test_the_same_token_at_two_systems_is_two_boards(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme", greenhouseId="samename"))
    upstream.put(B, company("Zebra", leverId="samename"))
    upstream.commit()

    summary = env.sync()

    assert summary.boards_created == 2
    assert summary.board_conflicts == 0


def test_a_new_id_on_a_modified_company_creates_a_board(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme", greenhouseId="acmegh"))
    upstream.commit("first")
    env.sync(at(0))
    upstream.put(A, company("Acme", greenhouseId="acmegh", leverId="acme-lv"))
    upstream.commit("edit")

    summary = env.sync(at(1))

    assert summary.boards_created == 1
    assert summary.boards_off == 0
    assert len(env.boards()) == 2
    assert env.board_of(Ats.LEVER, "acme-lv")["status"] == BoardStatus.PENDING_REVIEW.value


def test_an_id_removed_from_the_file_turns_its_board_off(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme", greenhouseId="acmegh", leverId="acme-lv"))
    upstream.commit("first")
    env.sync(at(0))
    env.set_board_status(env.board_of(Ats.GREENHOUSE, "acmegh")["id"], BoardStatus.OK)
    env.set_board_status(env.board_of(Ats.LEVER, "acme-lv")["id"], BoardStatus.OK)
    upstream.put(A, company("Acme", leverId="acme-lv"))
    upstream.commit("edit")

    summary = env.sync(at(1))

    assert summary.boards_off == 1
    assert summary.boards_created == 0
    assert env.board_of(Ats.GREENHOUSE, "acmegh")["status"] == BoardStatus.OFF.value
    assert env.board_of(Ats.LEVER, "acme-lv")["status"] == BoardStatus.OK.value


def test_a_changed_id_creates_the_new_board_and_turns_the_old_one_off(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", greenhouseId="oldtoken"))
    upstream.commit("first")
    env.sync(at(0))
    upstream.put(A, company("Acme", greenhouseId="newtoken"))
    upstream.commit("edit")

    summary = env.sync(at(1))

    assert (summary.boards_created, summary.boards_off) == (1, 1)
    assert env.board_of(Ats.GREENHOUSE, "oldtoken")["status"] == BoardStatus.OFF.value
    assert env.board_of(Ats.GREENHOUSE, "newtoken")["status"] == BoardStatus.PENDING_REVIEW.value


def test_boards_found_by_other_means_are_never_turned_off(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme", greenhouseId="acmegh"))
    upstream.commit("first")
    env.sync(at(0))
    company_id = env.company(A)["id"]
    with env.db.owner.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO core.ats_board (company_id, ats, token, found_by, status) "
            f"VALUES ({company_id}, 'lever', 'found-on-careers-page', 'careers_page', 'ok')"
        )
    upstream.put(A, company("Acme"))  # no ids any more
    upstream.commit("edit")

    summary = env.sync(at(1))

    assert summary.boards_off == 1
    assert env.board_of(Ats.GREENHOUSE, "acmegh")["status"] == BoardStatus.OFF.value
    assert env.board_of(Ats.LEVER, "found-on-careers-page")["status"] == BoardStatus.OK.value


def test_a_deleted_company_has_its_techmap_boards_turned_off(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme", **ALL_THREE))
    upstream.put(B, company("Zebra", greenhouseId="zebragh"))
    upstream.commit("first")
    env.sync(at(0))
    company_id = env.company(A)["id"]
    with env.db.owner.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO core.ats_board (company_id, ats, token, found_by, status) "
            f"VALUES ({company_id}, 'lever', 'found-on-careers-page', 'careers_page', 'ok')"
        )
        conn.exec_driver_sql("UPDATE core.ats_board SET status = 'ok' WHERE token = 'zebragh'")
    upstream.delete(f"companies/{A}.json")
    upstream.commit("delete")

    summary = env.sync(at(1))

    assert summary.deleted == 1
    assert summary.boards_off == 3
    for ats, token in (
        (Ats.COMEET, "acme/12.345"),
        (Ats.GREENHOUSE, "acmegh"),
        (Ats.LEVER, "acme-lv"),
    ):
        assert env.board_of(ats, token)["status"] == BoardStatus.OFF.value
    assert env.board_of(Ats.LEVER, "found-on-careers-page")["status"] == BoardStatus.OK.value
    assert env.board_of(Ats.GREENHOUSE, "zebragh")["status"] == BoardStatus.OK.value


def test_a_renamed_company_file_turns_the_old_boards_off_and_does_not_move_them(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", greenhouseId="acmegh", description="x " * 200))
    upstream.commit("first")
    env.sync(at(0))
    old_board = env.board_of(Ats.GREENHOUSE, "acmegh")
    upstream.rename(A, B)
    upstream.commit("rename")

    summary = env.sync(at(1))

    assert summary.deleted == 1
    assert summary.created == 1
    assert summary.boards_off == 1
    board = env.board_of(Ats.GREENHOUSE, "acmegh")
    assert board["id"] == old_board["id"]
    assert board["company_id"] == env.company(A)["id"]
    assert board["status"] == BoardStatus.OFF.value
    assert summary.board_conflicts == 1


def test_an_off_board_that_returns_to_the_file_goes_back_to_pending_review(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", greenhouseId="acmegh"))
    upstream.commit("first")
    env.sync(at(0))
    board_id = env.board_of(Ats.GREENHOUSE, "acmegh")["id"]
    env.set_board_status(board_id, BoardStatus.OK)
    upstream.put(A, company("Acme"))
    upstream.commit("remove")
    env.sync(at(1))
    assert env.board_of(Ats.GREENHOUSE, "acmegh")["status"] == BoardStatus.OFF.value
    upstream.put(A, company("Acme", greenhouseId="acmegh"))
    upstream.commit("restore")

    summary = env.sync(at(2))

    board = env.board_of(Ats.GREENHOUSE, "acmegh")
    assert board["id"] == board_id
    assert board["status"] == BoardStatus.PENDING_REVIEW.value
    assert summary.boards_created == 0
    assert len(env.boards()) == 1


def test_boards_of_a_company_that_comes_back_return_to_pending_review(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", greenhouseId="acmegh"))
    upstream.commit("first")
    env.sync(at(0))
    upstream.delete(f"companies/{A}.json")
    upstream.commit("delete")
    env.sync(at(1))
    assert env.board_of(Ats.GREENHOUSE, "acmegh")["status"] == BoardStatus.OFF.value
    upstream.put(A, company("Acme", greenhouseId="acmegh"))
    upstream.commit("back")

    env.sync(at(2))

    assert env.board_of(Ats.GREENHOUSE, "acmegh")["status"] == BoardStatus.PENDING_REVIEW.value


def test_board_tokens_are_case_sensitive(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme", greenhouseId="AcmeGH"))
    upstream.put(B, company("Zebra", greenhouseId="acmegh"))
    upstream.commit()

    summary = env.sync()

    assert summary.boards_created == 2
    assert summary.board_conflicts == 0
    assert {b["token"] for b in env.boards()} == {"AcmeGH", "acmegh"}


def test_the_lower_company_number_wins_a_board_claimed_twice_in_one_run(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(B, company("Acme Twin", greenhouseId="sharedtoken"))
    upstream.put(A, company("Acme", greenhouseId="sharedtoken"))
    upstream.commit()

    env.sync()

    assert env.board_of(Ats.GREENHOUSE, "sharedtoken")["company_id"] == env.company(A)["id"]
