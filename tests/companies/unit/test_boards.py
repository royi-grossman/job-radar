from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from job_radar.companies.api import TechmapRepo
from job_radar.companies.sync import sync_techmap
from job_radar.db.api import AtsBoard, BoardStatus, BoardTier, Company
from tests.companies.unit.gitrepo import FakeTechmap

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
T1 = T0 + timedelta(days=1)


def boards(session: Session) -> dict[tuple[str, str], AtsBoard]:
    session.expire_all()
    return {(b.ats, b.token): b for b in session.scalars(select(AtsBoard))}


def number_of(session: Session, board: AtsBoard) -> str | None:
    return session.get(Company, board.company_id).company_number  # type: ignore[union-attr]


def test_boards_are_created_pending_review_from_hiring_system_ids(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", comeetId="acme/12.345", greenhouseId="acmegh", leverId="acme-lv")
    upstream.write("000000002", breezyId="ignored", comeetId="broken")
    upstream.commit()
    summary = sync_techmap(session, repo, T0)
    assert summary.boards_created == 3
    found = boards(session)
    assert set(found) == {
        ("comeet", "acme/12.345"),
        ("greenhouse", "acmegh"),
        ("lever", "acme-lv"),
    }
    comeet = found[("comeet", "acme/12.345")]
    assert comeet.extra == {"slug": "acme", "uid": "12.345"}
    assert (comeet.found_by, comeet.status, comeet.tier) == (
        "techmap",
        BoardStatus.PENDING_REVIEW.value,
        BoardTier.NORMAL.value,
    )


def test_existing_board_of_the_same_company_is_kept(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", greenhouseId="acmegh")
    upstream.commit()
    sync_techmap(session, repo, T0)
    board = boards(session)[("greenhouse", "acmegh")]
    board.status = BoardStatus.OK.value
    session.commit()
    upstream.write("000000001", greenhouseId="acmegh", size="m")
    upstream.commit()
    summary = sync_techmap(session, repo, T1)
    assert summary.boards_created == 0
    assert boards(session)[("greenhouse", "acmegh")].status == BoardStatus.OK.value


def test_board_of_another_company_is_not_moved(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", greenhouseId="shared")
    upstream.commit()
    sync_techmap(session, repo, T0)
    upstream.write("000000002", greenhouseId="shared")
    upstream.commit()
    summary = sync_techmap(session, repo, T1)
    assert (summary.board_conflicts, summary.boards_created) == (1, 0)
    assert number_of(session, boards(session)[("greenhouse", "shared")]) == "000000001"


def test_same_board_in_two_files_of_one_batch_goes_to_the_first(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", leverId="shared")
    upstream.write("000000002", leverId="shared")
    upstream.commit()
    summary = sync_techmap(session, repo, T0)
    assert (summary.boards_created, summary.board_conflicts) == (1, 1)


def test_board_dropped_from_the_file_is_switched_off(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", greenhouseId="acmegh", leverId="acme-lv")
    upstream.commit()
    sync_techmap(session, repo, T0)
    other = AtsBoard(
        company_id=boards(session)[("lever", "acme-lv")].company_id,
        ats="comeet",
        token="manual/1",
        found_by="manual",
        status=BoardStatus.OK.value,
    )
    session.add(other)
    session.commit()
    upstream.write("000000001", greenhouseId="acmegh")
    upstream.commit()
    summary = sync_techmap(session, repo, T1)
    assert summary.boards_off == 1
    found = boards(session)
    assert found[("lever", "acme-lv")].status == BoardStatus.OFF.value
    assert found[("greenhouse", "acmegh")].status == BoardStatus.PENDING_REVIEW.value
    assert found[("comeet", "manual/1")].status == BoardStatus.OK.value


def test_deleted_company_switches_off_its_techmap_boards(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", greenhouseId="acmegh", leverId="acme-lv")
    upstream.commit()
    sync_techmap(session, repo, T0)
    upstream.remove("000000001")
    upstream.commit()
    summary = sync_techmap(session, repo, T1)
    assert (summary.deleted, summary.boards_off) == (1, 2)
    assert {b.status for b in boards(session).values()} == {BoardStatus.OFF.value}


def test_extra_of_a_kept_board_is_updated(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", comeetId="acme/1.1")
    upstream.commit()
    sync_techmap(session, repo, T0)
    board = boards(session)[("comeet", "acme/1.1")]
    board.extra = {}
    session.commit()
    upstream.write("000000001", comeetId="acme/1.1", size="s")
    upstream.commit()
    sync_techmap(session, repo, T1)
    assert boards(session)[("comeet", "acme/1.1")].extra == {"slug": "acme", "uid": "1.1"}


def test_resync_keeps_extra_keys_added_after_the_first_sync(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", comeetId="acme/1.1")
    upstream.commit()
    sync_techmap(session, repo, T0)
    board = boards(session)[("comeet", "acme/1.1")]
    board.extra = {"slug": "acme", "uid": "1.1", "api_token": "t0ken"}
    session.commit()
    upstream.write("000000001", comeetId="acme/1.1", size="s")
    upstream.commit()
    sync_techmap(session, repo, T1)
    assert boards(session)[("comeet", "acme/1.1")].extra == {
        "slug": "acme",
        "uid": "1.1",
        "api_token": "t0ken",
    }


def test_switched_off_board_that_reappears_goes_back_to_pending_review(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", leverId="acme-lv")
    upstream.commit()
    sync_techmap(session, repo, T0)
    upstream.write("000000001")
    upstream.commit()
    sync_techmap(session, repo, T1)
    assert boards(session)[("lever", "acme-lv")].status == BoardStatus.OFF.value
    upstream.write("000000001", leverId="acme-lv")
    upstream.commit()
    summary = sync_techmap(session, repo, T1 + timedelta(days=1))
    assert (summary.changed, summary.boards_created) == (1, 0)
    assert boards(session)[("lever", "acme-lv")].status == BoardStatus.PENDING_REVIEW.value


def test_board_set_change_counts_as_changed_but_other_edits_do_not(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", leverId="acme-lv")
    upstream.write("000000002")
    upstream.commit()
    sync_techmap(session, repo, T0)
    upstream.write("000000001", leverId="acme-lv", description="new text")
    upstream.write("000000002", greenhouseId="two")
    upstream.commit()
    summary = sync_techmap(session, repo, T1)
    assert (summary.changed, summary.unchanged, summary.boards_created) == (1, 1, 1)
