from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from job_radar.companies.api import TechmapRepo
from job_radar.companies.store import store_companies
from job_radar.companies.sync import sync_techmap
from job_radar.db.api import (
    Company,
    CompanyChange,
    CompanySourceRow,
    RunStatus,
    SourceCursor,
    SourceRun,
)
from tests.companies.unit.gitrepo import FakeTechmap

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
T1 = T0 + timedelta(days=1)


def company(session: Session, number: str) -> Company:
    session.expire_all()
    return session.scalars(select(Company).where(Company.company_number == number)).one()


def changes(session: Session) -> list[tuple[str, str, str | None, str | None]]:
    rows = session.scalars(select(CompanyChange).order_by(CompanyChange.id))
    return [(str(r.company_id), r.field, r.old_value, r.new_value) for r in rows]


def test_first_sync_creates_companies_source_rows_and_cursor(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write(
        "000000001",
        category="Cyber",
        size="s",
        website="https://www.Acme.example.com",
        careersUrl="https://acme.example.com/jobs",
        isActive=True,
    )
    upstream.write("000000002")
    head = upstream.commit()
    summary = sync_techmap(session, repo, T0)
    assert (summary.head, summary.full, summary.created, summary.changed) == (head, True, 2, 0)
    acme = company(session, "000000001")
    assert (acme.name, acme.category, acme.size, acme.domain) == (
        "Company 000000001",
        "Cyber",
        "s",
        "acme.example.com",
    )
    assert acme.careers_url == "https://acme.example.com/jobs"
    assert acme.is_active is True
    assert acme.first_seen_at == T0 and acme.updated_at == T0
    assert set(acme.field_sources.values()) == {"techmap"}
    rows = session.scalars(select(CompanySourceRow)).all()
    assert {(r.source_ref, r.version, r.is_current) for r in rows} == {
        ("000000001", head, True),
        ("000000002", head, True),
    }
    assert session.get(SourceCursor, "techmap").cursor == head  # type: ignore[union-attr]
    run = session.get(SourceRun, summary.run_id)
    assert run is not None
    assert (run.status, run.source_key, run.items_new) == (RunStatus.OK.value, "techmap", 2)
    assert changes(session) == []


def test_changed_company_gets_new_version_and_change_rows(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", size="s", isActive=True)
    upstream.commit()
    sync_techmap(session, repo, T0)
    upstream.write("000000001", size="m", isActive=True, name="Renamed")
    head = upstream.commit()
    summary = sync_techmap(session, repo, T1)
    assert (summary.created, summary.changed, summary.unchanged) == (0, 1, 0)
    acme = company(session, "000000001")
    assert (acme.name, acme.size, acme.updated_at) == ("Renamed", "m", T1)
    assert acme.first_seen_at == T0
    assert sorted((f, o, n) for _, f, o, n in changes(session)) == [
        ("name", "Company 000000001", "Renamed"),
        ("size", "s", "m"),
    ]
    versions = session.scalars(select(CompanySourceRow).order_by(CompanySourceRow.id)).all()
    assert [(v.version == head, v.is_current) for v in versions] == [(False, False), (True, True)]


def test_identical_payload_writes_nothing(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001")
    upstream.write("000000002")
    upstream.commit()
    sync_techmap(session, repo, T0)
    upstream.write_raw(  # same content, different bytes
        "companies/000000001.json", '{"name":   "Company 000000001"}'
    )
    upstream.write("000000002", size="l")
    upstream.commit()
    summary = sync_techmap(session, repo, T1)
    assert (summary.changed, summary.unchanged) == (1, 1)
    assert len(session.scalars(select(CompanySourceRow)).all()) == 3


def test_payload_only_change_keeps_golden_untouched(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", description="one")
    upstream.commit()
    sync_techmap(session, repo, T0)
    upstream.write("000000001", description="two")
    upstream.commit()
    summary = sync_techmap(session, repo, T1)
    assert (summary.changed, summary.unchanged) == (0, 1)
    assert company(session, "000000001").updated_at == T0
    current = session.scalars(select(CompanySourceRow).where(CompanySourceRow.is_current)).one()
    assert current.payload["description"] == "two"


def test_invalid_file_is_counted_and_skipped(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001")
    upstream.write_raw("companies/000000002.json", "{not json")
    upstream.write_raw("companies/000000003.json", '{"name": ""}')
    upstream.commit()
    summary = sync_techmap(session, repo, T0)
    assert (summary.created, summary.invalid) == (1, 2)


def test_deleted_file_ends_source_row_and_deactivates_company(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", isActive=True)
    upstream.commit()
    sync_techmap(session, repo, T0)
    upstream.remove("000000001")
    upstream.commit()
    summary = sync_techmap(session, repo, T1)
    assert summary.deleted == 1
    gone = company(session, "000000001")
    assert gone.is_active is False and gone.updated_at == T1
    assert [(f, o, n) for _, f, o, n in changes(session)] == [("is_active", "true", "false")]
    row = session.scalars(select(CompanySourceRow)).one()
    assert row.is_current is False


def test_rerun_from_old_cursor_changes_nothing(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", size="s")
    upstream.write("000000002")
    upstream.commit()
    sync_techmap(session, repo, T0)
    cursor = session.get(SourceCursor, "techmap")
    assert cursor is not None
    cursor.cursor = "0" * 40  # as if the cursor had not been saved
    session.commit()
    summary = sync_techmap(session, repo, T1)
    assert (summary.created, summary.changed, summary.unchanged) == (0, 0, 2)
    assert len(session.scalars(select(CompanySourceRow)).all()) == 2


def test_failed_second_batch_keeps_first_batch_and_old_cursor(
    session: Session,
    upstream: FakeTechmap,
    repo: TechmapRepo,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for number in ("000000001", "000000002", "000000003"):
        upstream.write(number)
    upstream.commit()
    calls = []
    real = store_companies

    def flaky(*args: object, **kwargs: object) -> object:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("boom")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("job_radar.companies.sync.store_companies", flaky)
    try:
        sync_techmap(session, repo, T0, batch_size=2)
    except RuntimeError as exc:
        assert "boom" in str(exc)
    else:
        raise AssertionError("expected the sync to fail")
    assert session.get(SourceCursor, "techmap") is None
    assert len(session.scalars(select(Company)).all()) == 2
    run = session.scalars(select(SourceRun)).one()
    assert (run.status, run.error) == (RunStatus.FAILED.value, "boom")
    monkeypatch.undo()
    summary = sync_techmap(session, repo, T1, batch_size=2)
    assert (summary.created, summary.unchanged) == (1, 2)
    assert session.get(SourceCursor, "techmap") is not None


def test_full_read_treats_missing_files_as_deleted(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", isActive=True)
    upstream.write("000000002", isActive=True)
    upstream.commit()
    sync_techmap(session, repo, T0)
    cursor = session.get(SourceCursor, "techmap")
    assert cursor is not None
    session.delete(cursor)  # lost cursor: the next run reads everything
    session.commit()
    upstream.remove("000000002")
    upstream.commit()
    summary = sync_techmap(session, repo, T1)
    assert (summary.full, summary.deleted, summary.unchanged) == (True, 1, 1)
    assert company(session, "000000002").is_active is False


def test_repeated_delete_does_nothing(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", isActive=True)
    upstream.commit()
    sync_techmap(session, repo, T0)
    upstream.remove("000000001")
    upstream.commit()
    sync_techmap(session, repo, T1)
    session.delete(session.get(SourceCursor, "techmap"))  # replay the deletion
    session.commit()
    summary = sync_techmap(session, repo, T1 + timedelta(days=1))
    assert (summary.deleted, summary.created) == (0, 0)
    assert len(changes(session)) == 1


def test_files_are_processed_in_ascending_company_number_order(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    for number in ("000000030", "000000002", "000000100"):
        upstream.write(number)
    upstream.commit()
    sync_techmap(session, repo, T0, batch_size=1)
    ids = {c.company_number: c.id for c in session.scalars(select(Company))}
    assert ids["000000002"] < ids["000000030"] < ids["000000100"]


def test_cursor_moves_with_the_last_batch(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    for number in ("000000001", "000000002", "000000003"):
        upstream.write(number)
    head = upstream.commit()
    sync_techmap(session, repo, T0, batch_size=2)
    cursor = session.get(SourceCursor, "techmap")
    assert cursor is not None and cursor.cursor == head
