import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from job_radar.db.api import Ats, AtsBoard
from job_radar.poller.api import CheckOutcome, PoliteClient, check_board, check_pending_boards
from job_radar.poller.check import domain_stem
from tests.poller.unit.helpers import add_board, make_client

COMEET_PAGE = (
    b'<script>window.COMPANY_DATA = {"name": "Acme Labs", "company_uid": "9.A", "token": "tk"};'
    b"</script>"
)


def reload(session: Session, board: AtsBoard) -> AtsBoard:
    session.expire_all()
    return session.get(AtsBoard, board.id)  # type: ignore[return-value]


def answering(body: bytes, status: int = 200) -> PoliteClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body)

    return make_client(handler)


def test_matching_greenhouse_name_approves_the_board(session: Session) -> None:
    board = add_board(session)
    result = check_board(session, answering(b'{"name": "Acme Labs Ltd"}'), board.id)
    assert result.outcome is CheckOutcome.APPROVED
    assert result.board_name == "Acme Labs Ltd"
    stored = reload(session, board)
    assert stored.status == "ok"
    assert stored.match_score == pytest.approx(result.score)


def test_close_but_not_equal_name_goes_to_review(session: Session) -> None:
    board = add_board(session)
    result = check_board(session, answering(b'{"name": "Acme Robotics Holdings"}'), board.id)
    assert result.outcome is CheckOutcome.REVIEW
    stored = reload(session, board)
    assert stored.status == "pending_review"
    assert stored.match_score is not None


def test_unrelated_name_rejects_the_board(session: Session) -> None:
    board = add_board(session)
    result = check_board(session, answering(b'{"name": "Zzzz Qqqq"}'), board.id)
    assert result.outcome is CheckOutcome.REJECTED
    stored = reload(session, board)
    assert stored.status == "off"
    assert stored.match_score == 0 or stored.match_score is not None


def test_lever_slug_is_compared_once_the_board_answers(session: Session) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=b"[]")

    board = add_board(session, "lever", "acme-labs")
    result = check_board(session, make_client(handler), board.id)
    assert result.outcome is CheckOutcome.APPROVED
    assert seen == ["https://api.lever.co/v0/postings/acme-labs?mode=json&limit=1"]
    assert reload(session, board).status == "ok"


@pytest.mark.parametrize(("status", "board_status"), [(404, "pending_review"), (429, "paused")])
def test_lever_board_that_does_not_answer_fails(
    session: Session, status: int, board_status: str
) -> None:
    board = add_board(session, "lever", "acme-labs")
    result = check_board(session, answering(b"", status), board.id)
    assert result.outcome is CheckOutcome.FAILED
    assert reload(session, board).status == board_status


def test_the_domain_stem_and_hebrew_name_also_count(session: Session) -> None:
    board = add_board(session, company="Totally Different", domain="www.acmelabs.co.il")
    result = check_board(session, answering(b'{"name": "AcmeLabs"}'), board.id)
    assert result.outcome is CheckOutcome.APPROVED


def test_domain_stem() -> None:
    assert domain_stem("acme.co.il") == "acme"
    assert domain_stem("www.acme.com") == "acme"
    assert domain_stem(None) is None
    assert domain_stem("") is None


def test_comeet_stores_the_api_token_and_a_changed_uid_apart_from_the_synced_uid(
    session: Session,
) -> None:
    board = add_board(session, "comeet", "acme/1.2", extra={"slug": "acme", "uid": "1.2"})
    result = check_board(session, answering(COMEET_PAGE), board.id)
    assert result.outcome is CheckOutcome.APPROVED
    assert reload(session, board).extra == {
        "slug": "acme",
        "uid": "1.2",
        "api_uid": "9.A",
        "api_token": "tk",
    }


def test_comeet_page_without_company_data_fails_and_changes_nothing(session: Session) -> None:
    board = add_board(session, "comeet", "acme/1.2", extra={"slug": "acme", "uid": "1.2"})
    result = check_board(session, answering(b"<html></html>"), board.id)
    assert result.outcome is CheckOutcome.FAILED
    stored = reload(session, board)
    assert (stored.status, stored.match_score, stored.extra) == (
        "pending_review",
        None,
        {"slug": "acme", "uid": "1.2"},
    )


@pytest.mark.parametrize(("status", "body"), [(404, b"{}"), (200, b"not json"), (200, b"{}")])
def test_unusable_answers_fail_and_leave_the_board_for_the_next_run(
    session: Session, status: int, body: bytes
) -> None:
    board = add_board(session)
    result = check_board(session, answering(body, status), board.id)
    assert result.outcome is CheckOutcome.FAILED
    assert reload(session, board).status == "pending_review"


def test_network_error_fails_without_changes(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    board = add_board(session)
    assert check_board(session, make_client(handler), board.id).outcome is CheckOutcome.FAILED
    assert reload(session, board).status == "pending_review"


@pytest.mark.parametrize("status", [403, 429])
def test_a_refusal_pauses_the_board(session: Session, status: int) -> None:
    board = add_board(session)
    result = check_board(session, answering(b"", status), board.id)
    assert result.outcome is CheckOutcome.FAILED
    assert reload(session, board).status == "paused"


def test_unknown_board_is_a_lookup_error(session: Session) -> None:
    with pytest.raises(LookupError):
        check_board(session, answering(b"{}"), 12345)


def test_board_not_waiting_for_review_is_left_alone(session: Session) -> None:
    board = add_board(session, status="off")
    result = check_board(session, answering(b'{"name": "Acme Labs"}'), board.id)
    assert result.outcome is CheckOutcome.FAILED
    assert reload(session, board).status == "off"


def test_pending_check_handles_only_unreviewed_boards_in_id_order(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    first = add_board(session, token="acmelabs")
    reviewed = add_board(session, token="reviewed", match_score=70)
    off = add_board(session, token="gone", status="off")
    second = add_board(session, token="acmelabs2")
    results = check_pending_boards(session_factory, answering(b'{"name": "Acme Labs"}'))
    assert [r.board_id for r in results] == [first.id, second.id]
    assert reload(session, reviewed).status == "pending_review"
    assert reload(session, off).status == "off"


def test_pending_check_limit_and_per_board_commit(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    boards = [add_board(session, token=f"acmelabs{i}") for i in range(3)]
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ValueError("boom")  # not a network error: the run must go on
        return httpx.Response(200, content=b'{"name": "Acme Labs"}')

    results = check_pending_boards(session_factory, make_client(handler), limit=2)
    assert [r.outcome for r in results] == [CheckOutcome.APPROVED, CheckOutcome.FAILED]
    assert reload(session, boards[0]).status == "ok"
    assert reload(session, boards[1]).status == "pending_review"
    assert reload(session, boards[2]).status == "pending_review"


def test_pending_check_can_be_limited_to_one_hiring_system(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    greenhouse = add_board(session, "greenhouse", "acmelabs")
    lever = add_board(session, "lever", "acmelabs")
    results = check_pending_boards(
        session_factory, answering(b'{"name": "Acme Labs"}'), ats=Ats.LEVER
    )
    assert [r.board_id for r in results] == [lever.id]
    assert reload(session, greenhouse).status == "pending_review"
    assert reload(session, lever).status == "ok"
