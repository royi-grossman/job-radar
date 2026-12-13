from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from job_radar.companies.api import TechmapRepo, TechmapSyncError, rebuild_companies, sync_techmap
from job_radar.db.api import Company, CompanyChange, Outbox
from tests.companies.unit.gitrepo import FakeTechmap

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
T1 = T0 + timedelta(days=1)


def test_rebuild_repairs_fields_without_changes_or_events(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    for number in ("000000001", "000000002", "000000003"):
        upstream.write(number, categoryId=1, websiteUrl="https://acme.example.com")
    upstream.commit()
    sync_techmap(session, repo, T0)
    session.execute(update(Company).values(category=None, domain=None))
    session.commit()
    events = len(session.scalars(select(Outbox)).all())

    summary = rebuild_companies(session, repo, T1, batch_size=2)

    assert (summary.checked, summary.updated, summary.invalid) == (3, 3, 0)
    session.expire_all()
    for company in session.scalars(select(Company)):
        assert (company.category, company.domain) == ("Cyber", "acme.example.com")
    assert session.scalars(select(CompanyChange)).all() == []
    assert len(session.scalars(select(Outbox)).all()) == events
    assert rebuild_companies(session, repo, T1).updated == 0


def test_rebuild_without_category_names_keeps_stored_sectors(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", categoryId=1)
    upstream.commit()
    sync_techmap(session, repo, T0)
    (repo.path / "categories.json").write_text("[", encoding="utf-8")

    assert rebuild_companies(session, repo, T1).updated == 0
    assert session.scalars(select(Company.category)).one() == "Cyber"


def test_rebuild_needs_a_clone(session: Session, repo: TechmapRepo) -> None:
    with pytest.raises(TechmapSyncError, match="no techmap clone"):
        rebuild_companies(session, repo, T0)
