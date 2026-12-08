from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from job_radar.companies.api import TechmapRepo
from job_radar.companies.sync import sync_techmap
from job_radar.db.api import Company, Outbox
from tests.companies.unit.gitrepo import FakeTechmap

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
T1 = T0 + timedelta(days=1)


def events(session: Session) -> list[tuple[str, int | None]]:
    session.expire_all()
    rows = session.scalars(select(Outbox).where(Outbox.topic == "company.changed"))
    return sorted((row.key, row.payload.get("company_id")) for row in rows)


def company_id(session: Session, number: str) -> int:
    return session.scalars(select(Company.id).where(Company.company_number == number)).one()


def test_one_event_per_created_changed_and_deleted_company(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001")
    upstream.write("000000002")
    upstream.write("000000003", description="a")
    upstream.commit()
    sync_techmap(session, repo, T0)
    first = events(session)
    assert len(first) == 3
    assert all(str(cid) == key for key, cid in first)
    upstream.write("000000001", size="m")
    upstream.remove("000000002")
    upstream.write("000000003", description="b")  # golden fields unchanged: no event
    upstream.write("000000004")
    upstream.commit()
    sync_techmap(session, repo, T1)
    after = Counter(cid for _, cid in events(session))
    for number in ("000000001", "000000002", "000000003"):
        assert after[company_id(session, number)] == (1 if number == "000000003" else 2)
    assert after[company_id(session, "000000004")] == 1


def test_payload_has_ids_only(session: Session, upstream: FakeTechmap, repo: TechmapRepo) -> None:
    upstream.write("000000001")
    upstream.commit()
    sync_techmap(session, repo, T0)
    payload = session.scalars(select(Outbox.payload)).one()
    assert set(payload) == {"v", "replay", "company_id", "source_key"}


def test_events_roll_back_with_a_failed_batch(
    session: Session,
    upstream: FakeTechmap,
    repo: TechmapRepo,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for number in ("000000001", "000000002", "000000003"):
        upstream.write(number)
    upstream.commit()
    real = sync_techmap.__globals__["announce_companies"]
    calls: list[int] = []

    def flaky(*args: object) -> int:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("boom")
        return real(*args)  # type: ignore[no-any-return]

    monkeypatch.setattr("job_radar.companies.sync.announce_companies", flaky)
    with pytest.raises(RuntimeError):
        sync_techmap(session, repo, T0, batch_size=2)
    assert len(events(session)) == 2
    assert len(session.scalars(select(Company)).all()) == 2
