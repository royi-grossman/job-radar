"""The review queue: pending boards, approving and rejecting them."""

import threading
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.companies.api import BoardNotPending, set_board_status
from job_radar.db.api import BoardStatus
from tests.api.support import Api, add_logo, now

pytestmark = pytest.mark.integration


def _status(api: Api, board_id: int) -> str:
    with api.db.owner.connect() as conn:
        return str(
            conn.execute(
                text("SELECT status FROM core.ats_board WHERE id = :i"), {"i": board_id}
            ).scalar_one()
        )


def test_an_empty_queue(api: Api) -> None:
    api.seed.board(api.seed.company("Acme"), status="ok")
    assert api.get("/review/boards") == {"items": [], "total": 0}


def test_the_queue_lists_only_pending_boards_scored_ones_first(api: Api) -> None:
    add_logo(api.techmap, "77")
    acme = api.seed.company("Acme", domain="acme.test", number="77")
    plain = api.seed.company("Plain")
    api.seed.board(acme, status="ok")
    unscored = api.seed.board(plain, "lever", status="pending_review", token="plain-co")
    scored = api.seed.board(
        acme, "greenhouse", status="pending_review", token="acme", match_score=72
    )
    api.seed.board(plain, status="off")
    body = api.get("/review/boards")
    assert body["total"] == 2
    assert [b["id"] for b in body["items"]] == [scored, unscored]
    first = body["items"][0]
    assert first == {
        "id": scored,
        "company_id": acme,
        "company_name": "Acme",
        "company_domain": "acme.test",
        "has_logo": True,
        "ats": "greenhouse",
        "token": "acme",
        "board_url": "https://boards.greenhouse.io/acme",
        "match_score": 72.0,
        "found_by": "test",
        "last_error": None,
    }
    assert body["items"][1]["has_logo"] is False
    assert body["items"][1]["board_url"] == "https://jobs.lever.co/plain-co"
    assert body["items"][1]["match_score"] is None


def test_the_limit_cuts_the_list_but_not_the_total(api: Api) -> None:
    company = api.seed.company("Acme")
    for _ in range(5):
        api.seed.board(company, status="pending_review")
    body = api.get("/review/boards", limit=2)
    assert len(body["items"]) == 2
    assert body["total"] == 5


def test_board_urls_are_public_pages_and_escape_the_token(api: Api) -> None:
    company = api.seed.company("Acme")
    api.seed.board(company, "comeet", status="pending_review", token="acme-labs/12.A3F")
    api.seed.board(company, "greenhouse", status="pending_review", token="a b/../c?x=1")
    urls = {b["ats"]: b["board_url"] for b in api.get("/review/boards")["items"]}
    assert urls["comeet"] == "https://www.comeet.com/jobs/acme-labs/12.A3F"
    assert urls["greenhouse"] == "https://boards.greenhouse.io/a%20b%2F..%2Fc%3Fx%3D1"


def test_a_comeet_token_that_is_not_slug_and_uid_has_no_url(api: Api) -> None:
    api.seed.board(api.seed.company("Acme"), "comeet", status="pending_review", token="oops")
    [board] = api.get("/review/boards")["items"]
    assert board["board_url"] is None


def test_the_queue_never_returns_private_board_details(api: Api) -> None:
    company = api.seed.company("Acme")
    api.seed.board(
        company,
        "comeet",
        status="pending_review",
        token="a/B1",
        extra={"api_token": "SECRET-TOKEN"},
    )
    text_body = api.client.get("/api/v1/review/boards").text
    assert "SECRET-TOKEN" not in text_body
    assert "api_token" not in text_body
    assert "extra" not in text_body


def test_the_latest_failed_run_is_shown_without_secrets(api: Api) -> None:
    board = api.seed.board(api.seed.company("Acme"), status="pending_review")
    api.seed.source_run(board, now() - timedelta(hours=1), "failed", error="boom?token=SECRET")
    [shown] = api.get("/review/boards")["items"]
    assert shown["last_error"] == "boom?token=***"


def test_approve_makes_the_board_ok_and_reject_switches_it_off(api: Api) -> None:
    company = api.seed.company("Acme")
    keep = api.seed.board(company, status="pending_review")
    drop = api.seed.board(company, status="pending_review")
    assert api.put(f"/review/boards/{keep}", {"decision": "approve"}).json() == {
        "id": keep,
        "status": "ok",
    }
    assert api.put(f"/review/boards/{drop}", {"decision": "reject"}).json() == {
        "id": drop,
        "status": "off",
    }
    assert (_status(api, keep), _status(api, drop)) == ("ok", "off")
    assert api.get("/review/boards") == {"items": [], "total": 0}


def test_an_unknown_board_is_404(api: Api) -> None:
    assert api.put("/review/boards/999999", {"decision": "approve"}).status_code == 404


def test_a_board_that_is_no_longer_pending_is_409_and_unchanged(api: Api) -> None:
    board = api.seed.board(api.seed.company("Acme"), status="pending_review")
    assert api.put(f"/review/boards/{board}", {"decision": "reject"}).status_code == 200
    again = api.put(f"/review/boards/{board}", {"decision": "approve"})
    assert again.status_code == 409
    assert _status(api, board) == "off"
    live = api.seed.board(api.seed.company("Live"), status="ok")
    assert api.put(f"/review/boards/{live}", {"decision": "reject"}).status_code == 409
    assert _status(api, live) == "ok"


def test_a_comeet_board_without_its_token_cannot_be_approved_but_can_be_rejected(api: Api) -> None:
    company = api.seed.company("Acme")
    board = api.seed.board(company, "comeet", status="pending_review", token="a/B1", extra={})
    blank = api.seed.board(
        company, "comeet", status="pending_review", token="a/B2", extra={"api_token": ""}
    )
    for target in (board, blank):
        assert api.put(f"/review/boards/{target}", {"decision": "approve"}).status_code == 409
        assert _status(api, target) == "pending_review"
    assert api.put(f"/review/boards/{board}", {"decision": "reject"}).status_code == 200


def test_a_comeet_board_with_its_token_can_be_approved(api: Api) -> None:
    board = api.seed.board(
        api.seed.company("Acme"),
        "comeet",
        status="pending_review",
        token="a/B1",
        extra={"api_token": "T"},
    )
    assert api.put(f"/review/boards/{board}", {"decision": "approve"}).status_code == 200
    assert _status(api, board) == "ok"


@pytest.mark.parametrize("body", [{}, {"decision": "maybe"}, {"decision": 1}, []])
def test_a_bad_decision_is_422(api: Api, body: object) -> None:
    board = api.seed.board(api.seed.company("Acme"), status="pending_review")
    assert api.put(f"/review/boards/{board}", body).status_code == 422
    assert _status(api, board) == "pending_review"


def test_two_decisions_at_once_cannot_both_win(api: Api) -> None:
    board = api.seed.board(api.seed.company("Acme"), status="pending_review")
    outcome: list[str] = []
    first = Session(api.db.api)
    set_board_status(first, board, BoardStatus.OK, only_pending=True)  # holds the row lock

    def second() -> None:
        with Session(api.db.api) as other:
            try:
                set_board_status(other, board, BoardStatus.OFF, only_pending=True)
            except BoardNotPending as exc:
                outcome.append(exc.status)
            else:
                outcome.append("won")
                other.commit()

    thread = threading.Thread(target=second)
    thread.start()
    thread.join(timeout=1.0)
    assert thread.is_alive(), "the second decision should wait for the first"
    first.commit()
    first.close()
    thread.join(timeout=10)
    assert outcome == ["ok"]
    assert _status(api, board) == "ok"
