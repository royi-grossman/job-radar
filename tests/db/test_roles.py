"""The privacy fence: the workers' role has no privilege at all on schema pii."""

from collections.abc import Iterator

import pytest
from psycopg import errors
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration


def test_core_role_can_write_and_read_core_and_ops(migrated_db: MigratedDb) -> None:
    with migrated_db.core.begin() as conn:
        company_id = conn.execute(
            text("INSERT INTO core.company (name) VALUES ('Acme') RETURNING id")
        ).scalar_one()
        conn.execute(
            text("INSERT INTO ops.source_run (source_key, status) VALUES ('greenhouse', 'ok')")
        )
    with migrated_db.core.connect() as conn:
        assert conn.execute(text("SELECT name FROM core.company")).scalar_one() == "Acme"
        assert conn.execute(text("SELECT count(*) FROM ops.source_run")).scalar_one() == 1
    assert company_id > 0


@pytest.fixture
def pii_probe(migrated_db: MigratedDb) -> Iterator[None]:
    """A table created by 'a later migration', as the owner, in the pii schema."""
    with migrated_db.owner.begin() as conn:
        conn.execute(text("CREATE TABLE pii.fence_probe (id int)"))
        conn.execute(text("INSERT INTO pii.fence_probe VALUES (1)"))
    try:
        yield
    finally:
        with migrated_db.owner.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS pii.fence_probe"))


@pytest.mark.usefixtures("pii_probe")
def test_core_role_cannot_read_pii(migrated_db: MigratedDb) -> None:
    with pytest.raises(ProgrammingError) as info, migrated_db.core.connect() as conn:
        conn.execute(text("SELECT * FROM pii.fence_probe"))
    assert isinstance(info.value.orig, errors.InsufficientPrivilege)


@pytest.mark.usefixtures("pii_probe")
def test_pii_table_privileges_are_only_for_the_api_role(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.connect() as conn:

        def has(role: str, privilege: str) -> bool:
            return bool(
                conn.execute(
                    text("SELECT has_table_privilege(:role, 'pii.fence_probe', :privilege)"),
                    {"role": role, "privilege": privilege},
                ).scalar_one()
            )

        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert not has("app_core", privilege)
        assert has("app_api", "SELECT")


def test_default_privileges_on_pii_never_name_the_core_role(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.connect() as conn:
        grantees = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT DISTINCT pg_get_userbyid(a.grantee) FROM pg_default_acl d "
                    "JOIN pg_namespace n ON n.oid = d.defaclnamespace "
                    "CROSS JOIN LATERAL aclexplode(d.defaclacl) a "
                    "WHERE n.nspname = 'pii' AND a.grantee <> d.defaclrole"
                )
            )
        }
    assert grantees == {"app_api"}


def test_core_role_cannot_create_tables_in_pii(migrated_db: MigratedDb) -> None:
    with pytest.raises(ProgrammingError) as info, migrated_db.core.begin() as conn:
        conn.execute(text("CREATE TABLE pii.x (id int)"))
    assert isinstance(info.value.orig, errors.InsufficientPrivilege)


@pytest.mark.usefixtures("pii_probe")
def test_api_role_can_read_new_pii_tables_through_default_privileges(
    migrated_db: MigratedDb,
) -> None:
    with migrated_db.api.connect() as conn:
        assert conn.execute(text("SELECT id FROM pii.fence_probe")).scalar_one() == 1


def test_api_role_can_use_core(migrated_db: MigratedDb) -> None:
    with migrated_db.api.begin() as conn:
        conn.execute(text("INSERT INTO core.company (name) VALUES ('Acme')"))
    with migrated_db.api.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM core.company")).scalar_one() == 1


def test_nobody_can_create_in_public(migrated_db: MigratedDb) -> None:
    with pytest.raises(ProgrammingError) as info, migrated_db.core.begin() as conn:
        conn.execute(text("CREATE TABLE public.x (id int)"))
    assert isinstance(info.value.orig, errors.InsufficientPrivilege)
