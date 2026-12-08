"""Raw bodies are kept before parsing; boards with no new postings go stale (D-016, D-020)."""

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, BoardTier, SourceRun
from job_radar.postings.api import STALE_AFTER, PollResponse, record_poll
from job_radar.rawstore.api import LocalRawStore
from tests.postings.unit.helpers import T0, job, make_board, ok, source_rows


class _BrokenStore:
    def put(self, source_key: str, name: str, body: bytes, fetched_at: datetime) -> str:
        raise OSError("disk full")

    def get(self, key: str) -> bytes:
        raise KeyError(key)

    def iter_keys(self, source_key: str, start: object, end: object) -> object:
        raise NotImplementedError


def _board(session: Session, board_id: int) -> AtsBoard:
    session.expire_all()
    board = session.get(AtsBoard, board_id)
    assert board is not None
    return board


def _run(session: Session, run_id: int) -> SourceRun:
    run = session.get(SourceRun, run_id)
    assert run is not None
    return run


def test_200_body_is_stored_and_its_key_is_logged(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    response = ok(job(1))
    summary = record_poll(session, raw_store, board.id, response, T0)
    assert summary.raw_key is not None
    assert _run(session, summary.run_id).raw_key == summary.raw_key
    assert raw_store.get(summary.raw_key) == response.body
    assert summary.raw_key == f"raw/greenhouse/2026-12-01/board-{board.id}-100000000000.json.gz"


def test_raw_name_uses_the_utc_time(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    plus_three = timezone(timedelta(hours=3))
    summary = record_poll(session, raw_store, board.id, ok(job(1)), T0.astimezone(plus_three))
    assert summary.raw_key == f"raw/greenhouse/2026-12-01/board-{board.id}-100000000000.json.gz"


def test_invalid_body_is_still_stored(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    summary = record_poll(session, raw_store, board.id, PollResponse(200, b"not json"), T0)
    assert summary.status.value == "failed"
    assert summary.raw_key is not None
    assert raw_store.get(summary.raw_key) == b"not json"
    assert _run(session, summary.run_id).raw_key == summary.raw_key


def test_no_raw_object_for_304_or_other_statuses(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    keys = [
        record_poll(session, raw_store, board.id, response, T0).raw_key
        for response in (
            PollResponse(http_status=304),
            PollResponse(http_status=403),
            PollResponse(http_status=500, body=b"[]"),
        )
    ]
    assert keys == [None, None, None]
    assert list(raw_store.iter_keys("greenhouse", T0.date(), T0.date())) == []


def test_a_failing_raw_store_does_not_stop_the_poll(session: Session) -> None:
    board = make_board(session)
    summary = record_poll(session, _BrokenStore(), board.id, ok(job(1)), T0)  # type: ignore[arg-type]
    assert (summary.status.value, summary.new, summary.raw_key) == ("ok", 1, None)
    assert "1" in source_rows(session)


def test_board_with_a_91_day_old_newest_posting_goes_stale_and_89_days_does_not(
    session: Session, raw_store: LocalRawStore
) -> None:
    old = make_board(session, token="old")
    recent = make_board(session, token="recent")
    old.newest_posting_at = T0 - timedelta(days=91)
    recent.newest_posting_at = T0 - timedelta(days=89)
    session.commit()
    record_poll(session, raw_store, old.id, ok(), T0)
    record_poll(session, raw_store, recent.id, ok(), T0)
    assert _board(session, old.id).tier == BoardTier.STALE.value
    assert _board(session, recent.id).tier == BoardTier.NORMAL.value


def test_exactly_the_threshold_is_not_stale(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    board.newest_posting_at = T0 - STALE_AFTER
    session.commit()
    record_poll(session, raw_store, board.id, ok(), T0)
    assert _board(session, board.id).tier == BoardTier.NORMAL.value


def test_new_posting_brings_a_stale_board_back_to_normal(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    board.newest_posting_at = T0 - timedelta(days=100)
    board.tier = BoardTier.STALE.value
    session.commit()
    record_poll(session, raw_store, board.id, ok(job(1)), T0)
    back = _board(session, board.id)
    assert (back.tier, back.newest_posting_at) == (BoardTier.NORMAL.value, T0)


def test_304_can_also_make_a_board_stale(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    board.newest_posting_at = T0 - timedelta(days=120)
    session.commit()
    record_poll(session, raw_store, board.id, PollResponse(http_status=304), T0)
    assert _board(session, board.id).tier == BoardTier.STALE.value


def test_board_without_newest_time_ages_from_its_first_ok_run(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(), T0)  # first ok run, no postings
    assert _board(session, board.id).tier == BoardTier.NORMAL.value
    record_poll(session, raw_store, board.id, ok(), T0 + timedelta(days=89))
    assert _board(session, board.id).tier == BoardTier.NORMAL.value
    record_poll(session, raw_store, board.id, ok(), T0 + timedelta(days=91))
    assert _board(session, board.id).tier == BoardTier.STALE.value


def test_failed_run_does_not_change_the_tier(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    board.newest_posting_at = T0 - timedelta(days=200)
    session.commit()
    record_poll(session, raw_store, board.id, PollResponse(http_status=500), T0)
    assert _board(session, board.id).tier == BoardTier.NORMAL.value


def test_nul_characters_are_stripped_before_writing(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    summary = record_poll(
        session, raw_store, board.id, ok(job(1, "Back\x00end", location="Tel Aviv\x00, Israel")), T0
    )
    row = source_rows(session)["1"]
    assert summary.status.value == "ok"
    assert (row.title, row.location) == ("Backend", "Tel Aviv, Israel")
    assert row.payload["title"] == "Backend"


def test_paused_boards_are_processed_normally(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    board.status = "off"
    session.commit()
    summary = record_poll(session, raw_store, board.id, ok(job(1)), T0)
    assert (summary.status.value, summary.new) == ("ok", 1)
