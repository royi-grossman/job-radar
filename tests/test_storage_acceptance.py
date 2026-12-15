"""Acceptance tests for storage, written against public names only.

Points the requirements leave open or ignore for real-world inputs (most important first):

1. Field names of DbSettings/RawStoreSettings, the exception type raised by from_env(), and
   whether RADAR_RAW_EXPIRE_DAYS is required or defaulted are unspecified. Tests only assume a
   frozen slotted dataclass whose values contain what the env held, and an error message that
   names every missing variable.
2. Key validation: the regex allows "a..b" although the text says "no ..". A trailing newline
   ("abc\\n") would pass a `$`-anchored match; tests demand fullmatch semantics. Is a source_key
   such as "x.json" or a name already ending in ".json.gz" allowed? Unspecified.
3. Validation timing: iter_keys is a generator, so a bad source_key may only raise on first
   next(). Not defined. Tests consume the iterator before expecting ValueError.
4. get() on unknown, malformed or traversal keys: exception type unspecified (KeyError,
   FileNotFoundError, ClientError, ValueError?). Only "does not leak a file outside base_dir" is
   tested for LocalRawStore.
5. Same (source_key, name, day) put twice: overwrite or error? Unspecified. Not tested.
6. iter_keys with start > end, or ordering of results (sorted?), is unspecified. Local walks
   folders, S3 returns lexicographic order; callers may rely on either. Only the set is tested.
7. fetched_at in a non-UTC zone near midnight decides the day folder; the rule is UTC but there is
   no rule for sub-second or DST-ambiguous inputs (aware datetimes make this safe).
8. purge_before: strict "older than" is implied, not stated; behaviour for stray non-date
   directories, empty directories left behind, and a missing base_dir is unspecified.
9. ensure_raw_bucket: "safe to run twice" does not say what happens when expire_days changes
   (tests expect the single rule to be updated), when expire_days <= 0, when the bucket exists
   but belongs to someone else, or whether existing lifecycle rules for other prefixes are kept
   ("sets one rule" would delete them). SeaweedFS may report the rule filter
   slightly differently from AWS.
10. SeaweedFS lifecycle expiry needs a worker, yet nothing tests that objects actually
   expire; the rule read-back only proves configuration.
11. Roles: init-script passwords, and "radar_core IN ROLE app_core" inheritance (INHERIT is the
   default). The migration's failure when roles are missing is not testable without an empty
   cluster; not covered here. Default privileges apply only to tables created by the migrating
   owner; tables created by any other role would silently bypass the grants.
12. The migration requires a "drift test" but names no public Base/metadata object in db.api, so
   drift cannot be tested from public names alone. Enum class names are also not given.
13. Dates in raw keys use UTC but DB defaults use server now(); the clock source is not defined.
14. Pagination of >1000 keys per day prefix is required by "paginator" but not tested here
   (too slow for a modest suite).
"""

import dataclasses
import importlib
import os
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import DBAPIError, IntegrityError

from job_radar.db.api import make_engine
from job_radar.feeds.api import Ats
from job_radar.rawstore.api import (
    LocalRawStore,
    RawStore,
    S3RawStore,
    ensure_raw_bucket,
    make_s3_client,
)
from job_radar.settings import DbSettings, RawStoreSettings

ROOT = Path(__file__).resolve().parents[1]
PG_IMAGE = os.environ.get("RADAR_TEST_PG_IMAGE", "pgvector/pgvector:pg18")
SEAWEED_IMAGE = os.environ.get("RADAR_TEST_SEAWEEDFS_IMAGE", "chrislusf/seaweedfs")

DB_ENV = {
    "RADAR_DB_OWNER_URL": "postgresql+psycopg://radar_owner:pw@127.0.0.1:5432/radar",
    "RADAR_DB_CORE_URL": "postgresql+psycopg://radar_core:pw@127.0.0.1:5432/radar",
    "RADAR_DB_API_URL": "postgresql+psycopg://radar_api:pw@127.0.0.1:5432/radar",
}
S3_ENV = {
    "RADAR_S3_ENDPOINT": "http://127.0.0.1:8333",
    "RADAR_S3_ACCESS_KEY": "radar",
    "RADAR_S3_SECRET_KEY": "secret-value",
    "RADAR_S3_BUCKET": "radar",
    "RADAR_RAW_EXPIRE_DAYS": "30",
}

# ------------------------------------------------------------------ docker helpers


def _docker_or_skip() -> None:
    try:
        docker: Any = importlib.import_module("docker")
        docker.from_env().ping()
    except Exception as exc:
        if os.environ.get("RADAR_REQUIRE_DOCKER") == "1":
            pytest.fail(f"Docker required but unreachable: {exc}")
        pytest.skip(f"Docker is not reachable: {exc}")


# ------------------------------------------------------------------ settings (pure)


def _set_env(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)


def test_db_settings_from_env_reads_values(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_env(monkeypatch, DB_ENV)
    settings = DbSettings.from_env()
    values = dataclasses.astuple(settings)
    for url in DB_ENV.values():
        assert url in values


def test_raw_store_settings_from_env_reads_values(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_env(monkeypatch, S3_ENV)
    settings = RawStoreSettings.from_env()
    values = dataclasses.astuple(settings)
    for name in ("RADAR_S3_ENDPOINT", "RADAR_S3_ACCESS_KEY", "RADAR_S3_SECRET_KEY"):
        assert S3_ENV[name] in values
    assert S3_ENV["RADAR_S3_BUCKET"] in values
    assert 30 in values or "30" in values


@pytest.mark.parametrize("settings_cls", [DbSettings, RawStoreSettings])
def test_settings_are_frozen_and_slotted(
    monkeypatch: pytest.MonkeyPatch, settings_cls: Any
) -> None:
    _set_env(monkeypatch, DB_ENV | S3_ENV)
    settings = settings_cls.from_env()
    assert dataclasses.is_dataclass(settings)
    assert not hasattr(settings, "__dict__")
    field = dataclasses.fields(settings)[0].name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(settings, field, "changed")


@pytest.mark.parametrize(
    ("settings_cls", "missing"),
    [(DbSettings, name) for name in DB_ENV]
    + [
        (RawStoreSettings, name)
        for name in ("RADAR_S3_ENDPOINT", "RADAR_S3_ACCESS_KEY", "RADAR_S3_SECRET_KEY")
    ]
    + [(RawStoreSettings, "RADAR_S3_BUCKET")],
)
def test_missing_variable_is_named_in_error(
    monkeypatch: pytest.MonkeyPatch, settings_cls: Any, missing: str
) -> None:
    _set_env(monkeypatch, DB_ENV | S3_ENV)
    monkeypatch.delenv(missing)
    with pytest.raises(Exception, match=missing):
        settings_cls.from_env()


def test_all_missing_variables_are_named(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in DB_ENV:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(Exception, match="RADAR_DB_OWNER_URL") as info:
        DbSettings.from_env()
    for name in DB_ENV:
        assert name in str(info.value)


# ------------------------------------------------------------------ SeaweedFS fixture


@pytest.fixture(scope="module")
def s3_client() -> Iterator[Any]:
    _docker_or_skip()
    containers: Any = importlib.import_module("testcontainers.core.container")
    container = containers.DockerContainer(SEAWEED_IMAGE)
    container.with_command("server -s3").with_exposed_ports(8333)
    with container:
        endpoint = f"http://{container.get_container_host_ip()}:{container.get_exposed_port(8333)}"
        env = S3_ENV | {"RADAR_S3_ENDPOINT": endpoint}
        with pytest.MonkeyPatch.context() as mp:
            for name, value in env.items():
                mp.setenv(name, value)
            client = make_s3_client(RawStoreSettings.from_env())
        deadline = time.monotonic() + 90
        while True:
            try:
                client.list_buckets()
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise
                time.sleep(1)
        yield client


@dataclasses.dataclass(slots=True)
class Harness:
    store: RawStore
    read_stored: Callable[[str], bytes]


@pytest.fixture(
    params=[
        pytest.param("local", id="local"),
        pytest.param("s3", id="s3", marks=pytest.mark.integration),
    ]
)
def harness(request: pytest.FixtureRequest, tmp_path: Path) -> Harness:
    if request.param == "local":
        return Harness(LocalRawStore(tmp_path), lambda key: (tmp_path / key).read_bytes())
    client: Any = request.getfixturevalue("s3_client")
    bucket = f"t-{uuid.uuid4().hex[:16]}"
    ensure_raw_bucket(client, bucket, 30)
    return Harness(
        S3RawStore(client, bucket),
        lambda key: bytes(client.get_object(Bucket=bucket, Key=key)["Body"].read()),
    )


# ------------------------------------------------------------------ rawstore contract

UTC_NOON = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def test_put_get_round_trip_and_key_layout(harness: Harness) -> None:
    body = b'{"jobs": [1, 2, 3]}'
    key = harness.store.put("greenhouse", "acme-1", body, UTC_NOON)
    assert key == "raw/greenhouse/2026-12-01/acme-1.json.gz"
    assert harness.store.get(key) == body


@pytest.mark.parametrize("body", [b"", b"\xff\xfe\x00binary", b"x" * 2_000_000])
def test_round_trip_edge_bodies(harness: Harness, body: bytes) -> None:
    key = harness.store.put("src", "n", body, UTC_NOON)
    assert harness.store.get(key) == body


def test_stored_object_is_gzip(harness: Harness) -> None:
    key = harness.store.put("src", "n", b"hello hello hello", UTC_NOON)
    assert harness.read_stored(key)[:2] == b"\x1f\x8b"


def test_key_date_is_utc_not_local(harness: Harness) -> None:
    late_west = datetime(2026, 12, 1, 22, 30, tzinfo=timezone(timedelta(hours=-5)))  # 03:30Z next
    early_east = datetime(2026, 12, 2, 0, 30, tzinfo=timezone(timedelta(hours=2)))  # 22:30Z prev
    assert harness.store.put("src", "a", b"1", late_west).split("/")[2] == "2026-12-02"
    assert harness.store.put("src", "b", b"1", early_east).split("/")[2] == "2026-12-01"


def test_iter_keys_range_inclusive_and_is_iterator(harness: Harness) -> None:
    keys = {
        day: harness.store.put("src", f"n{day}", b"x", datetime(2026, 11, day, 9, tzinfo=UTC))
        for day in (9, 10, 11, 12, 13)
    }
    harness.store.put("other", "n", b"x", datetime(2026, 11, 11, 9, tzinfo=UTC))
    harness.store.put("src-extra", "n", b"x", datetime(2026, 11, 11, 9, tzinfo=UTC))
    result = harness.store.iter_keys("src", date(2026, 11, 10), date(2026, 11, 12))
    assert isinstance(result, Iterator)
    assert set(result) == {keys[10], keys[11], keys[12]}


def test_iter_keys_empty_when_no_data(harness: Harness) -> None:
    assert list(harness.store.iter_keys("nothing", date(2026, 1, 1), date(2026, 1, 3))) == []


BAD_NAMES = ["../x", "a/b", "", "UPPER", "..", ".", "-x", ".hidden", "a b", "abc\n", "ü", "a\\b"]


@pytest.mark.parametrize("bad", BAD_NAMES)
def test_bad_source_key_raises_value_error(harness: Harness, bad: str) -> None:
    with pytest.raises(ValueError):
        harness.store.put(bad, "ok", b"x", UTC_NOON)


@pytest.mark.parametrize("bad", BAD_NAMES)
def test_bad_name_raises_value_error(harness: Harness, bad: str) -> None:
    with pytest.raises(ValueError):
        harness.store.put("ok", bad, b"x", UTC_NOON)


@pytest.mark.parametrize("bad", ["../x", "a/b", "", "UPPER"])
def test_iter_keys_bad_source_key_raises_value_error(harness: Harness, bad: str) -> None:
    with pytest.raises(ValueError):
        list(harness.store.iter_keys(bad, date(2026, 12, 1), date(2026, 12, 1)))


def test_naive_datetime_raises_and_stores_nothing(harness: Harness) -> None:
    with pytest.raises(ValueError):
        harness.store.put("src", "n", b"x", datetime(2026, 12, 1, 12, 0))
    assert list(harness.store.iter_keys("src", date(2026, 11, 30), date(2026, 12, 2))) == []


def test_local_get_cannot_escape_base_dir(tmp_path: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    secret = tmp_path / "secret.json.gz"
    secret.write_bytes(b"top secret")
    store = LocalRawStore(base)
    for key in ("../secret.json.gz", "raw/../../secret.json.gz", str(secret)):
        with pytest.raises(Exception):  # noqa: B017
            store.get(key)


# ------------------------------------------------------------------ LocalRawStore only


def test_purge_before_removes_older_keeps_newer(tmp_path: Path) -> None:
    store = LocalRawStore(tmp_path)
    old1 = store.put("src", "a", b"1", datetime(2026, 11, 1, 5, tzinfo=UTC))
    old2 = store.put("src", "b", b"2", datetime(2026, 11, 1, 6, tzinfo=UTC))
    boundary = store.put("src", "c", b"3", datetime(2026, 11, 15, 6, tzinfo=UTC))
    new = store.put("other", "d", b"4", datetime(2026, 12, 1, 6, tzinfo=UTC))
    assert store.purge_before(date(2026, 11, 15)) == 2
    assert not (tmp_path / old1).exists()
    assert not (tmp_path / old2).exists()
    assert store.get(boundary) == b"3"
    assert store.get(new) == b"4"
    assert store.purge_before(date(2026, 11, 15)) == 0


def test_purge_before_on_empty_store(tmp_path: Path) -> None:
    assert LocalRawStore(tmp_path).purge_before(date(2026, 12, 1)) == 0


# ------------------------------------------------------------------ S3 lifecycle


def _rules(client: Any, bucket: str) -> list[dict[str, Any]]:
    config = client.get_bucket_lifecycle_configuration(Bucket=bucket)
    return list(config["Rules"])


@pytest.mark.integration
def test_ensure_raw_bucket_idempotent_with_one_rule(s3_client: Any) -> None:
    bucket = f"t-{uuid.uuid4().hex[:16]}"
    ensure_raw_bucket(s3_client, bucket, 30)
    s3_client.put_object(Bucket=bucket, Key="raw/keep/me", Body=b"x")
    ensure_raw_bucket(s3_client, bucket, 30)
    rules = _rules(s3_client, bucket)
    assert len(rules) == 1
    rule = rules[0]
    assert rule["Status"] == "Enabled"
    assert rule["Expiration"]["Days"] == 30
    prefix = rule.get("Filter", {}).get("Prefix", rule.get("Prefix"))
    assert prefix == "raw/"
    assert s3_client.get_object(Bucket=bucket, Key="raw/keep/me")["Body"].read() == b"x"


@pytest.mark.integration
def test_ensure_raw_bucket_updates_days_without_duplicating(s3_client: Any) -> None:
    bucket = f"t-{uuid.uuid4().hex[:16]}"
    ensure_raw_bucket(s3_client, bucket, 7)
    ensure_raw_bucket(s3_client, bucket, 14)
    rules = _rules(s3_client, bucket)
    assert len(rules) == 1
    assert rules[0]["Expiration"]["Days"] == 14


# ------------------------------------------------------------------ Postgres fixture


@dataclasses.dataclass(slots=True, frozen=True)
class Pg:
    owner: Engine
    core: Engine
    api: Engine
    owner_url: str


def _alembic(owner_url: str, action: str, target: str) -> None:
    command: Any = importlib.import_module("alembic.command")
    config_mod: Any = importlib.import_module("alembic.config")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("RADAR_DB_OWNER_URL", owner_url)
        mp.chdir(ROOT)
        cfg = config_mod.Config(str(ROOT / "alembic.ini"))
        getattr(command, action)(cfg, target)


@pytest.fixture(scope="module")
def pg() -> Iterator[Pg]:
    _docker_or_skip()
    pg_mod: Any = importlib.import_module("testcontainers.postgres")
    container = pg_mod.PostgresContainer(
        PG_IMAGE, username="radar_owner", password="owner-pw", dbname="radar", driver="psycopg"
    )
    with container:
        owner_url = str(container.get_connection_url())
        owner = make_engine(owner_url)
        with owner.begin() as conn:
            conn.execute(text("CREATE ROLE app_core NOLOGIN"))
            conn.execute(text("CREATE ROLE app_api NOLOGIN"))
            conn.execute(text("CREATE ROLE radar_core LOGIN PASSWORD 'core-pw' IN ROLE app_core"))
            conn.execute(text("CREATE ROLE radar_api LOGIN PASSWORD 'api-pw' IN ROLE app_api"))
            conn.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
        _alembic(owner_url, "upgrade", "head")
        base = make_url(owner_url)
        core_url = base.set(username="radar_core", password="core-pw")
        api_url = base.set(username="radar_api", password="api-pw")
        core = make_engine(core_url.render_as_string(hide_password=False))
        api = make_engine(api_url.render_as_string(hide_password=False))
        try:
            yield Pg(owner, core, api, owner_url)
        finally:
            for engine in (core, api, owner):
                engine.dispose()


def _scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.begin() as conn:
        return conn.execute(text(sql), params).scalar_one()


def _names(engine: Engine, sql: str) -> set[str]:
    with engine.connect() as conn:
        return {str(row[0]) for row in conn.execute(text(sql))}


def _new_company(engine: Engine) -> int:
    return int(
        _scalar(
            engine,
            "INSERT INTO core.company (name, first_seen_at, updated_at) "
            "VALUES ('Acme', now(), now()) RETURNING id",
        )
    )


def _board_sql(company_id: int, ats: str, token: str, **extra: str) -> tuple[str, dict[str, Any]]:
    cols = {"ats": ats, "token": token, **extra}
    names = ", ".join(["company_id", "found_by", *cols])
    marks = ", ".join([":company_id", "'test'", *[f":{c}" for c in cols]])
    return f"INSERT INTO core.ats_board ({names}) VALUES ({marks}) RETURNING id", {
        "company_id": company_id,
        **cols,
    }


def _error_name(exc: DBAPIError) -> str:
    return type(exc.orig).__name__


# ------------------------------------------------------------------ migration tests


@pytest.mark.integration
def test_schemas_and_tables_exist(pg: Pg) -> None:
    assert {"core", "ops", "pii"} <= _names(
        pg.owner, "SELECT schema_name FROM information_schema.schemata"
    )

    def tables(schema: str) -> set[str]:
        return _names(
            pg.owner,
            "SELECT table_name FROM information_schema.tables "
            f"WHERE table_schema = '{schema}' AND table_type = 'BASE TABLE'",
        )

    assert tables("core") == {
        "company",
        "company_source_row",
        "company_change",
        "ats_board",
        "posting",
        "posting_source_row",
        "posting_facts",
        "app_user",
        "watched_company",
        "watched_posting",
        "golden_label",
        "posting_embedding",
        "profile_embedding",
        "user_profile",
    }
    assert tables("ops") == {"source_cursor", "source_run", "outbox", "processed_event"}
    assert tables("pii") == set()


@pytest.mark.integration
def test_all_timestamps_are_timestamptz(pg: Pg) -> None:
    with pg.owner.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema IN ('core', 'ops')"
            )
        ).all()
    stamped = [r for r in rows if r[0] == "at" or str(r[0]).endswith("_at")]
    assert len(stamped) >= 15
    assert all(r[1] == "timestamp with time zone" for r in stamped)
    assert not [r for r in rows if r[1] == "timestamp without time zone"]


@pytest.mark.integration
def test_board_defaults_and_unique_ats_token(pg: Pg) -> None:
    company = _new_company(pg.owner)
    sql, params = _board_sql(company, "greenhouse", f"tok-{uuid.uuid4().hex[:8]}")
    board = _scalar(pg.owner, sql, **params)
    with pg.owner.connect() as conn:
        row = conn.execute(
            text("SELECT tier, status, consecutive_failures FROM core.ats_board WHERE id = :i"),
            {"i": board},
        ).one()
    assert tuple(row) == ("normal", "pending_review", 0)
    with pytest.raises(IntegrityError) as info:
        _scalar(pg.owner, sql, **params)
    assert _error_name(info.value) == "UniqueViolation"


@pytest.mark.integration
def test_check_constraints_accept_known_and_reject_unknown(pg: Pg) -> None:
    company = _new_company(pg.owner)
    for ats in Ats:
        sql, params = _board_sql(company, str(ats.value), f"ok-{uuid.uuid4().hex[:8]}")
        _scalar(pg.owner, sql, **params)
    for tier in ("fast", "normal", "stale"):
        sql, params = _board_sql(company, "lever", f"t-{uuid.uuid4().hex[:8]}", tier=tier)
        _scalar(pg.owner, sql, **params)
    for status in ("pending_review", "ok", "stale", "unhealthy", "paused", "off"):
        sql, params = _board_sql(company, "lever", f"s-{uuid.uuid4().hex[:8]}", status=status)
        _scalar(pg.owner, sql, **params)
    for bad in (
        {"ats": "bogus"},
        {"ats": "lever", "tier": "bogus"},
        {"ats": "lever", "status": "bogus"},
        {"ats": "GREENHOUSE"},
    ):
        extras = {k: v for k, v in bad.items() if k != "ats"}
        sql, params = _board_sql(company, bad["ats"], f"b-{uuid.uuid4().hex[:8]}", **extras)
        with pytest.raises(IntegrityError) as info:
            _scalar(pg.owner, sql, **params)
        assert _error_name(info.value) == "CheckViolation"


@pytest.mark.integration
def test_source_run_status_check(pg: Pg) -> None:
    ins = "INSERT INTO ops.source_run (source_key, started_at, status) VALUES ('s', now(), :st)"
    for status in ("running", "ok", "not_modified", "failed", "blocked"):
        with pg.owner.begin() as conn:
            conn.execute(text(ins), {"st": status})
    with pytest.raises(IntegrityError) as info, pg.owner.begin() as conn:
        conn.execute(text(ins), {"st": "bogus"})
    assert _error_name(info.value) == "CheckViolation"


@pytest.mark.integration
def test_posting_source_row_unique_source_and_external_id(pg: Pg) -> None:
    sql = (
        "INSERT INTO core.posting_source_row (source_key, external_id, title, url, payload, "
        "first_seen_at, last_seen_at) VALUES ('techmap_jobs', :ext, 't', 'u', '{}', now(), now())"
    )
    ext = uuid.uuid4().hex
    with pg.owner.begin() as conn:
        conn.execute(text(sql), {"ext": ext})
    with pytest.raises(IntegrityError) as info, pg.owner.begin() as conn:
        conn.execute(text(sql), {"ext": ext})
    assert _error_name(info.value) == "UniqueViolation"
    with pg.owner.connect() as conn:  # nullable board, defaults
        row = conn.execute(
            text(
                "SELECT board_id, missed_runs, location FROM core.posting_source_row "
                "WHERE external_id = :e"
            ),
            {"e": ext},
        ).one()
    assert tuple(row) == (None, 0, "")


@pytest.mark.integration
def test_company_source_row_partial_unique_on_current(pg: Pg) -> None:
    company = _new_company(pg.owner)
    ref = uuid.uuid4().hex
    sql = (
        "INSERT INTO core.company_source_row (company_id, source_key, source_ref, version, "
        "payload, seen_at, is_current) VALUES (:c, 'registry', :r, 'v1', '{}', now(), :cur)"
    )
    with pg.owner.begin() as conn:
        conn.execute(text(sql), {"c": company, "r": ref, "cur": False})
        conn.execute(text(sql), {"c": company, "r": ref, "cur": False})
        conn.execute(text(sql), {"c": company, "r": ref, "cur": True})
    with pytest.raises(IntegrityError) as info, pg.owner.begin() as conn:
        conn.execute(text(sql), {"c": company, "r": ref, "cur": True})
    assert _error_name(info.value) == "UniqueViolation"


# ------------------------------------------------------------------ privacy fence


@pytest.mark.integration
def test_core_role_can_write_core_and_ops(pg: Pg) -> None:
    company = _new_company(pg.core)
    assert _scalar(pg.core, "SELECT name FROM core.company WHERE id = :i", i=company) == "Acme"
    with pg.core.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.source_run (source_key, started_at, status) "
                "VALUES ('s', now(), 'running')"
            )
        )
    assert _scalar(pg.core, "SELECT count(*) FROM ops.source_run") >= 1


@pytest.mark.integration
def test_core_role_cannot_create_in_public_or_core(pg: Pg) -> None:
    for ddl in ("CREATE TABLE public.nope (i int)", "CREATE TABLE core.nope (i int)"):
        with pytest.raises(DBAPIError) as info, pg.core.begin() as conn:
            conn.execute(text(ddl))
        assert _error_name(info.value) == "InsufficientPrivilege"


@pytest.mark.integration
def test_privacy_fence_on_later_pii_table(pg: Pg) -> None:
    with pg.owner.begin() as conn:
        conn.execute(text("CREATE TABLE pii.fence_probe (id int)"))
        conn.execute(text("INSERT INTO pii.fence_probe VALUES (1)"))
    try:
        with pytest.raises(DBAPIError) as info, pg.core.begin() as conn:
            conn.execute(text("SELECT * FROM pii.fence_probe"))
        assert _error_name(info.value) == "InsufficientPrivilege"
        with pytest.raises(DBAPIError) as info, pg.core.begin() as conn:
            conn.execute(text("CREATE TABLE pii.x (i int)"))
        assert _error_name(info.value) == "InsufficientPrivilege"
        assert _scalar(pg.api, "SELECT count(*) FROM pii.fence_probe") == 1
    finally:
        with pg.owner.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS pii.fence_probe"))


@pytest.mark.integration
def test_later_core_table_gets_default_grants(pg: Pg) -> None:
    with pg.owner.begin() as conn:
        conn.execute(text("CREATE TABLE core.later_probe (id serial PRIMARY KEY)"))
    try:
        with pg.core.begin() as conn:
            conn.execute(text("INSERT INTO core.later_probe DEFAULT VALUES"))
        assert _scalar(pg.api, "SELECT count(*) FROM core.later_probe") == 1
    finally:
        with pg.owner.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS core.later_probe"))


# ------------------------------------------------------------------ downgrade (keep last)


@pytest.mark.integration
def test_downgrade_base_then_upgrade_head(pg: Pg) -> None:
    for pool_engine in (pg.core, pg.api, pg.owner):
        pool_engine.dispose()  # release locks before dropping schemas
    _alembic(pg.owner_url, "downgrade", "base")
    left = _names(
        pg.owner,
        "SELECT schema_name FROM information_schema.schemata "
        "WHERE schema_name IN ('core', 'ops', 'pii')",
    )
    assert left == set()
    assert {"app_core", "app_api"} <= _names(pg.owner, "SELECT rolname FROM pg_roles")
    _alembic(pg.owner_url, "upgrade", "head")
    assert _scalar(pg.owner, "SELECT count(*) FROM core.company") >= 0
