"""Acceptance tests written from the task spec only (revision 1)."""

import dataclasses
import inspect
import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from job_radar.feeds.api import (
    PARSERS,
    Ats,
    FeedParseError,
    Posting,
    ReconcileResult,
    is_in_israel,
    reconcile,
)

# ---------------------------------------------------------------- is_in_israel

TRUE_CASES = (
    "Israel",
    "ISRAEL",
    "ישראל",
    "Remote, Israel",
    "Tel Aviv / London",
    "London / Tel Aviv",
    "Tel Aviv or London",
    "London or Tel Aviv",
    "London; Tel Aviv",
    "London | Tel Aviv",
    "Tel Aviv, Israel",
    "Tel Aviv - Israel",
    "Tel-Aviv",
    "Tel Aviv-Yafo",
    "Tel Aviv-Jaffa",
    "Herzliya",
    "Herzelia",
    "Herzliya, IL",
    "Petah Tikva",
    "Petach Tikva",
    "Petah Tikvah",
    "Be'er Sheva",
    "Beersheba",
    "Beer Sheva",
    "Ra'anana",
    "Ra’anana",  # noqa: RUF001
    "Raanana",
    "Kfar Saba",
    "Kfar Sava",
    "Rishon LeZion",
    "Rishon Le-Zion",
    "Rosh HaAyin",
    "Rosh Ha'ayin",
    "Modi'in",
    "Modiin",
    "Hod Hasharon",
    "Yokneam",
    "Yokneam Illit",
    "Airport City",
    "Or Yehuda",
    "Bnei Brak",
    "Givatayim",
    "Ramat Gan",
    "tel aviv",
    "TEL AVIV",
    "  Tel   Aviv  ",
    "Tel Aviv,Israel",
    "אשדוד",
    "נס ציונה",
    "קריית גת",
    "Remote, אשדוד",
    "אשדוד, ישראל",
    "Arad, Israel",
    "Arad, IL",
    "Arad, Tel Aviv",
    "Nazareth, Israel",
    "Carmel, Israel",
    "Eden, Israel",
    "Omer, Israel",
    "Omer, Herzliya",
    "Tel Aviv, IL",
)

FALSE_CASES = (
    "",
    "   ",
    "IL",
    "il",
    " IL ",
    "Chicago, IL",
    "Springfield, IL",
    "Remote, IL",
    "Remote",
    "London",
    "New York, NY",
    "Arad",
    "Nazareth",
    "Carmel",
    "Eden",
    "Omer",
    "ARAD",
    "Carmel, Indiana",
    "Nazareth, Pennsylvania",
    "Berlin, Germany",
)


@pytest.mark.parametrize("location", TRUE_CASES)
def test_is_in_israel_true(location: str) -> None:
    assert is_in_israel(location) is True


@pytest.mark.parametrize("location", FALSE_CASES)
def test_is_in_israel_false(location: str) -> None:
    assert is_in_israel(location) is False


@pytest.mark.parametrize(
    "location",
    ("Remote, IL", "IL", "Chicago, IL", "Arad", "Nazareth", "Eden", "Omer", "Carmel"),
)
def test_company_is_israeli_upgrades_weak_parts(location: str) -> None:
    assert is_in_israel(location, company_is_israeli=True) is True


@pytest.mark.parametrize("location", ("Remote", "London", "", "Berlin, Germany"))
def test_company_is_israeli_does_not_upgrade_nothing(location: str) -> None:
    assert is_in_israel(location, company_is_israeli=True) is False


def test_company_is_israeli_is_keyword_only() -> None:
    param = inspect.signature(is_in_israel).parameters["company_is_israeli"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert param.default is False
    positional: Any = is_in_israel
    with pytest.raises(TypeError):
        positional("Remote, IL", True)


def test_two_weak_parts_support_each_other() -> None:
    assert is_in_israel("Arad, IL") is True
    assert is_in_israel("Arad, Nazareth") is True


def test_weak_names_do_not_pool_across_locations() -> None:
    # revision 3: "/" separates locations; weak rules apply within one location
    assert is_in_israel("Arad / Nazareth") is False
    assert is_in_israel("Nov / Dalton") is False
    assert is_in_israel("Dalton / Nov / Haifa, NY") is False


def test_repeated_weak_part_does_not_support_itself() -> None:
    assert is_in_israel("IL, IL") is False
    assert is_in_israel("Arad / arad") is False


@pytest.mark.parametrize("location", ("State of Israel", "מדינת ישראל", "Remote, State of Israel"))
def test_long_country_names_count(location: str) -> None:
    assert is_in_israel(location) is True


# ---------------------------------------------------------------- parsers


def _first(ats: Ats, payload: object) -> Posting:
    data = json.dumps(payload).encode()
    return next(iter(PARSERS[ats].parse("board", data)))


def _comeet(location: dict[str, Any] | None) -> dict[str, Any]:
    job: dict[str, Any] = {
        "name": "Dev",
        "uid": "X.1",
        "url_comeet_hosted_page": "https://c.example/x1",
        "details": [{"name": "Description", "value": "<p>Hi</p>", "order": 1}],
    }
    if location is not None:
        job["location"] = location
    return job


def _lever(location: str, country: str | None) -> dict[str, Any]:
    job: dict[str, Any] = {
        "id": "abc",
        "text": "Dev",
        "categories": {"location": location, "team": "R&D"},
        "createdAt": 1790000000000,
        "descriptionPlain": "Hi",
        "lists": [],
        "hostedUrl": "https://l.example/abc",
        "applyUrl": "https://l.example/abc/apply",
    }
    if country is not None:
        job["country"] = country
    return job


@pytest.mark.parametrize(
    ("name", "country"),
    (
        ("Tel Aviv", "IL"),
        ("tel aviv", "IL"),
        ("Remote", "IL"),
        ("", "IL"),
    ),
)
def test_comeet_il_adds_israel(name: str, country: str) -> None:
    loc = {"name": name, "country": country, "city": None}
    posting = _first(Ats.COMEET, [_comeet(loc)])
    assert "israel" in posting.location.casefold()
    assert is_in_israel(posting.location)


@pytest.mark.parametrize("name", ("Israel", "israel", "ISRAEL", "Tel Aviv, Israel"))
def test_comeet_il_does_not_duplicate_israel(name: str) -> None:
    loc = {"name": name, "country": "IL", "city": "Tel Aviv"}
    posting = _first(Ats.COMEET, [_comeet(loc)])
    assert posting.location.casefold().count("israel") == 1


@pytest.mark.parametrize(
    ("name", "country"),
    (("Poland", "PL"), ("Chicago", "US"), ("London", "GB"), ("Remote", "ILL")),
)
def test_comeet_other_codes_add_nothing(name: str, country: str) -> None:
    loc = {"name": name, "country": country, "city": None}
    posting = _first(Ats.COMEET, [_comeet(loc)])
    assert "israel" not in posting.location.casefold()
    assert not is_in_israel(posting.location)


def test_comeet_basic_fields() -> None:
    job = _comeet({"name": "Tel Aviv", "country": "IL"})
    job["url_active_page"] = "https://c.example/apply"
    job["department"] = "Eng"
    job["time_updated"] = "2026-11-30T21:37:03Z"
    posting = _first(Ats.COMEET, [job])
    assert posting.ats is Ats.COMEET
    assert posting.board == "board"
    assert posting.external_id == "X.1"
    assert posting.title == "Dev"
    assert posting.url == "https://c.example/x1"
    assert posting.apply_url == "https://c.example/apply"
    assert posting.published_at is None
    assert "Description" in posting.body_text
    assert "Hi" in posting.body_text
    assert "<" not in posting.body_text


@pytest.mark.parametrize(
    ("location", "country"),
    (
        ("Tel Aviv", "IL"),
        ("Remote", "IL"),
        ("", "IL"),
        ("Haifa", "IL"),
    ),
)
def test_lever_il_adds_israel(location: str, country: str) -> None:
    posting = _first(Ats.LEVER, [_lever(location, country)])
    assert "israel" in posting.location.casefold()
    assert is_in_israel(posting.location)


@pytest.mark.parametrize("location", ("Israel", "israel", "Tel Aviv, Israel"))
def test_lever_il_does_not_duplicate_israel(location: str) -> None:
    posting = _first(Ats.LEVER, [_lever(location, "IL")])
    assert posting.location.casefold().count("israel") == 1


@pytest.mark.parametrize(
    ("location", "country"),
    (("London", "GB"), ("Chicago, IL", "US"), ("Berlin", "DE"), ("Paris", None)),
)
def test_lever_other_codes_add_nothing(location: str, country: str | None) -> None:
    posting = _first(Ats.LEVER, [_lever(location, country)])
    assert "israel" not in posting.location.casefold()
    assert not is_in_israel(posting.location)


def test_lever_basic_fields() -> None:
    posting = _first(Ats.LEVER, [_lever("Tel Aviv", "IL")])
    assert posting.ats is Ats.LEVER
    assert posting.external_id == "abc"
    assert posting.title == "Dev"
    assert posting.url == "https://l.example/abc"
    assert posting.apply_url == "https://l.example/abc/apply"
    assert posting.department == "R&D"
    assert posting.published_at is not None
    offset = posting.published_at.utcoffset()
    assert offset is not None
    assert offset.total_seconds() == 0
    assert posting.published_at.year == 2026


def test_greenhouse_basic_and_no_israel_added() -> None:
    job = {
        "id": 7,
        "title": "Dev",
        "absolute_url": "https://g.example/7",
        "location": {"name": "Chicago, IL"},
        "first_published": "2026-07-06T12:59:11-04:00",
        "content": "&lt;p&gt;Hi &amp;amp; bye&lt;/p&gt;",
        "departments": [{"id": 1, "name": "Eng"}],
    }
    posting = _first(Ats.GREENHOUSE, {"jobs": [job]})
    assert posting.external_id == "7"
    assert posting.location == "Chicago, IL"
    assert posting.department == "Eng"
    assert posting.body_text.strip() == "Hi & bye"
    assert posting.published_at is not None
    offset = posting.published_at.utcoffset()
    assert offset is not None
    assert offset.total_seconds() == 0


def test_posting_is_frozen() -> None:
    posting = _first(Ats.LEVER, [_lever("Tel Aviv", "IL")])
    with pytest.raises(dataclasses.FrozenInstanceError):
        posting.title = "x"  # type: ignore[misc]


@pytest.mark.parametrize("ats", tuple(Ats))
def test_parse_returns_iterator(ats: Ats) -> None:
    payload = b'{"jobs": []}' if ats is Ats.GREENHOUSE else b"[]"
    result = PARSERS[ats].parse("b", payload)
    assert isinstance(result, Iterator)
    assert not isinstance(result, list)
    assert list(result) == []


@pytest.mark.parametrize("ats", tuple(Ats))
def test_parsers_registered(ats: Ats) -> None:
    assert PARSERS[ats].ats is ats


@pytest.mark.parametrize(
    ("ats", "payload"),
    (
        (Ats.GREENHOUSE, b'{"nope": []}'),
        (Ats.GREENHOUSE, b'{"jobs": {}}'),
        (Ats.GREENHOUSE, b"[]"),
        (Ats.COMEET, b'{"jobs": []}'),
        (Ats.COMEET, b'"text"'),
        (Ats.LEVER, b'{"jobs": []}'),
        (Ats.LEVER, b"42"),
    ),
)
def test_wrong_top_level_shape_raises(ats: Ats, payload: bytes) -> None:
    with pytest.raises(FeedParseError):
        list(PARSERS[ats].parse("b", payload))


def _gh_wrap(jobs: list[dict[str, Any]]) -> object:
    return {"jobs": jobs}


def _list_wrap(jobs: list[dict[str, Any]]) -> object:
    return jobs


@pytest.mark.parametrize(
    ("ats", "wrap", "good", "bad"),
    (
        (
            Ats.GREENHOUSE,
            _gh_wrap,
            {"id": 1, "title": "Dev", "absolute_url": "u", "location": {"name": "X"}},
            {"title": "B", "absolute_url": "u", "location": {"name": "X"}},
        ),
        (
            Ats.COMEET,
            _list_wrap,
            _comeet({"name": "X", "country": "PL"}),
            {"name": "B", "url_comeet_hosted_page": "u", "location": {"name": "X"}},
        ),
        (
            Ats.LEVER,
            _list_wrap,
            _lever("X", "GB"),
            {"text": "B", "categories": {"location": "X"}, "hostedUrl": "u"},
        ),
    ),
)
def test_job_without_id_is_skipped(
    ats: Ats,
    wrap: Callable[[list[dict[str, Any]]], object],
    good: dict[str, Any],
    bad: dict[str, Any],
) -> None:
    payload = json.dumps(wrap([bad, good])).encode()
    postings = list(PARSERS[ats].parse("b", payload))
    assert len(postings) == 1
    assert postings[0].title == "Dev"


# ---------------------------------------------------------------- reconcile


def test_reconcile_missed_once_stays_open() -> None:
    result = reconcile({"a": 0}, set())
    assert result.misses == {"a": 1}
    assert result.to_close == frozenset()


def test_reconcile_missed_twice_closes() -> None:
    result = reconcile({"a": 1}, set())
    assert result.misses == {"a": 2}
    assert result.to_close == frozenset({"a"})


def test_reconcile_seen_again_resets() -> None:
    result = reconcile({"a": 1, "b": 0}, {"a", "b"})
    assert result.misses == {"a": 0, "b": 0}
    assert result.to_close == frozenset()


def test_reconcile_new_ids() -> None:
    result = reconcile({"a": 0}, {"a", "n1", "n2"})
    assert result.new_ids == frozenset({"n1", "n2"})
    assert isinstance(result.new_ids, frozenset)
    assert isinstance(result.to_close, frozenset)


def test_reconcile_custom_threshold() -> None:
    assert reconcile({"a": 1}, set(), threshold=3).to_close == frozenset()
    assert reconcile({"a": 2}, set(), threshold=3).to_close == frozenset({"a"})
    assert reconcile({"a": 0}, set(), threshold=1).to_close == frozenset({"a"})


def test_reconcile_empty_fetch_does_not_close_all_at_once() -> None:
    result = reconcile({"a": 0, "b": 0, "c": 0}, set())
    assert result.to_close == frozenset()
    assert result.misses == {"a": 1, "b": 1, "c": 1}


def test_reconcile_empty_inputs() -> None:
    result = reconcile({}, set())
    assert result.misses == {}
    assert result.to_close == frozenset()
    assert result.new_ids == frozenset()


def test_reconcile_does_not_mutate_input() -> None:
    misses = {"a": 1}
    reconcile(misses, set())
    assert misses == {"a": 1}


def test_reconcile_result_is_frozen_and_slotted() -> None:
    result = reconcile({}, set())
    assert isinstance(result, ReconcileResult)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.misses = {}  # type: ignore[misc]
    assert not hasattr(result, "__dict__")


def test_reconcile_accepts_frozenset_fetched() -> None:
    result = reconcile({"a": 1}, frozenset({"a"}))
    assert result.misses == {"a": 0}


# ---------------------------------------------------------------- revision 2

REV2_TRUE_CASES = (
    # parentheses split parts
    "Remote (Israel)",
    "Israel (Remote)",
    "Tel Aviv (Israel)",
    "Haifa (Hybrid)",
    "Tel Aviv (Hybrid)",
    "תל אביב (היברידי)",
    # hyphenated names looked up whole
    "Ramat-Gan",
    "Be'er-Sheva",
    # leading-words fallback
    "Herzliya Pituach",
    "Tel Aviv District",
    "Haifa Bay",
    # expanded aliases
    "Jerusalem",
    "Sderot",
    "Ness Ziona",
    "Nes Ziona",
    "Zichron Yaakov",
    "Rosh Pina",
    "Mevaseret Zion",
    "Tzfat",
    "Jaffa",
    "Yafo",
    "Hertzliya",
    "Rehovoth",
    "Yehud",
    "Nazareth Illit",
    "Nof HaGalil",
    "Kiryat Gat",
    "Yavne",
    "Karmiel",
    # weak official English names with Israeli context
    "Nesher, Israel",
    "Dalton, Israel",
    # separate locations; the US veto applies per location
    "Tel Aviv / New York, NY",
    "New York, NY or Haifa",
    # country names survive the US veto
    "Haifa, Israel, NY",
    # Hebrew names survive the US veto
    "חיפה, NY",
    # IL is not a veto
    "Haifa, IL",
)

REV2_FALSE_CASES = (
    # official English names alone are weak
    "Nov",
    "Hadid",
    "Natur",
    "Dalton",
    "Nesher",
    "Ofra",
    # US veto
    "Jerusalem, Ohio",
    "Jerusalem, NJ",
    "Nesher, Missouri",
    "Dalton, GA",
    "Ofra, FL",
    "Haifa, United States",
    "Haifa, USA",
    "Herzliya, CA",
    # parentheses alone do not make a place
    "Remote (Hybrid)",
    "(IL)",
)


@pytest.mark.parametrize("location", REV2_TRUE_CASES)
def test_rev2_true(location: str) -> None:
    assert is_in_israel(location) is True


@pytest.mark.parametrize("location", REV2_FALSE_CASES)
def test_rev2_false(location: str) -> None:
    assert is_in_israel(location) is False


@pytest.mark.parametrize("location", ("Nov", "Dalton", "Nesher", "Remote (IL)"))
def test_rev2_company_context_upgrades_weak_names(location: str) -> None:
    assert is_in_israel(location, company_is_israeli=True) is True


@pytest.mark.parametrize("location", ("Jerusalem, Ohio", "Dalton, GA"))
def test_rev2_us_veto_beats_company_context(location: str) -> None:
    assert is_in_israel(location, company_is_israeli=True) is False


# ---------------------------------------------------------------- revision 3

REV3_TRUE_CASES = (
    "Herzliya Pituach",
    "Tel Aviv, ME",
    "Haifa, DE",
    "תֵּל אָבִיב",
    'ת"א',
    "ת״א",
    "TLV",
    "Tel Aviv, Israel or Remote",
)

REV3_FALSE_CASES = (
    "Ariel Corp, London",
    "Jaffa Road, London",
    "Acre Street, Brazil",
    "Lod Hill, UK",
    "Tel Aviv - NY",
    "Tel Aviv (NY)",
)


@pytest.mark.parametrize("location", REV3_TRUE_CASES)
def test_rev3_true(location: str) -> None:
    assert is_in_israel(location) is True


@pytest.mark.parametrize("location", REV3_FALSE_CASES)
def test_rev3_false(location: str) -> None:
    assert is_in_israel(location) is False


def test_rev3_long_input_is_fast() -> None:
    text = " ".join(f"word{i}" for i in range(100_000))
    start = time.perf_counter()
    assert is_in_israel(text) is False
    assert time.perf_counter() - start < 2.0


@pytest.mark.parametrize("filler", (" ", "\t", " - ", " , "))
def test_rev3_long_separator_runs_are_fast(filler: str) -> None:
    text = "a" + filler * 50_000 + "b"
    start = time.perf_counter()
    assert is_in_israel(text) is False
    assert time.perf_counter() - start < 2.0
