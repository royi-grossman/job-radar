"""Behaviour every RawStore must have (run against the local and the S3 store)."""

import gzip
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from job_radar.rawstore.api import RawStore
from tests.rawstore.conftest import Backend

BODY = b'{"jobs": [{"id": 1, "title": "Backend engineer \xd7\x90"}]}'
T = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def test_put_then_get_round_trips_the_bytes(store: RawStore) -> None:
    key = store.put("greenhouse", "acme", BODY, T)
    assert store.get(key) == BODY


def test_key_has_documented_layout(store: RawStore) -> None:
    assert store.put("greenhouse", "acme", BODY, T) == "raw/greenhouse/2026-12-01/acme.json.gz"


def test_key_day_is_the_utc_day(store: RawStore) -> None:
    late_in_tel_aviv = datetime(2026, 12, 2, 1, 30, tzinfo=timezone(timedelta(hours=2)))
    assert store.put("comeet", "x", BODY, late_in_tel_aviv) == "raw/comeet/2026-12-01/x.json.gz"


def test_empty_body_round_trips(store: RawStore) -> None:
    assert store.get(store.put("lever", "empty", b"", T)) == b""


def test_stored_object_is_gzip(backend: Backend) -> None:
    key = backend.store.put("greenhouse", "acme", BODY, T)
    stored = backend.read_stored(key)
    assert stored[:2] == b"\x1f\x8b"
    assert gzip.decompress(stored) == BODY


def test_iter_keys_returns_only_the_date_range_and_is_an_iterator(store: RawStore) -> None:
    wanted = {
        store.put("greenhouse", "a", BODY, datetime(2026, 11, 29, tzinfo=UTC)),
        store.put("greenhouse", "b", BODY, datetime(2026, 11, 30, 23, 59, tzinfo=UTC)),
        store.put("greenhouse", "c", BODY, datetime(2026, 12, 1, 0, 0, tzinfo=UTC)),
    }
    store.put("greenhouse", "before", BODY, datetime(2026, 11, 28, tzinfo=UTC))
    store.put("greenhouse", "after", BODY, datetime(2026, 12, 2, tzinfo=UTC))
    store.put("lever", "other-source", BODY, datetime(2026, 11, 30, tzinfo=UTC))

    keys = store.iter_keys("greenhouse", date(2026, 11, 29), date(2026, 12, 1))

    assert isinstance(keys, Iterator)
    assert set(keys) == wanted


def test_iter_keys_on_empty_store_and_reversed_range_is_empty(store: RawStore) -> None:
    assert list(store.iter_keys("greenhouse", date(2026, 12, 1), date(2026, 12, 3))) == []
    store.put("greenhouse", "a", BODY, T)
    assert list(store.iter_keys("greenhouse", date(2026, 12, 2), date(2026, 12, 1))) == []


@pytest.mark.parametrize("bad", ["../x", "a/b", "", "UPPER", "a..b", ".hidden", "x\n", "sp ace"])
def test_bad_source_key_raises_value_error(store: RawStore, bad: str) -> None:
    with pytest.raises(ValueError, match="source_key"):
        store.put(bad, "ok", BODY, T)
    with pytest.raises(ValueError, match="source_key"):
        store.iter_keys(bad, date(2026, 12, 1), date(2026, 12, 1))


@pytest.mark.parametrize("bad", ["../x", "a/b", "", "UPPER", "a..b", "x\n"])
def test_bad_name_raises_value_error(store: RawStore, bad: str) -> None:
    with pytest.raises(ValueError, match="name"):
        store.put("greenhouse", bad, BODY, T)


def test_naive_fetched_at_raises_value_error(store: RawStore) -> None:
    with pytest.raises(ValueError, match="timezone"):
        store.put("greenhouse", "acme", BODY, datetime(2026, 12, 1, 9, 30))


@pytest.mark.parametrize(
    "bad", ["../etc/passwd", "raw/../x.json.gz", "raw/greenhouse/acme.json.gz", "x", ""]
)
def test_get_rejects_keys_outside_the_layout(store: RawStore, bad: str) -> None:
    with pytest.raises(ValueError, match="Invalid raw key"):
        store.get(bad)


def test_get_unknown_key_raises_file_not_found(store: RawStore) -> None:
    with pytest.raises(FileNotFoundError):
        store.get("raw/greenhouse/2026-12-01/missing.json.gz")
