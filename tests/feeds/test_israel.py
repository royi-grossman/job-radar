# ruff: noqa: RUF001  # Hebrew letters and quote marks are intended here
import pytest

from job_radar.feeds.israel import (
    ALIASES,
    AMBIGUOUS_NAMES,
    COUNTRY_NAMES,
    ENGLISH_LOCALITIES,
    HEBREW_LOCALITIES,
    is_in_israel,
    normalise_place,
)


@pytest.mark.parametrize(
    "location",
    [
        "Israel",
        "ישראל",
        "Tel Aviv",
        "Tel-Aviv",
        "Tel Aviv-Yafo",
        "תל אביב",
        "Tel Aviv, Israel",
        "Herzliya",
        "Herzelia",
        "הרצליה",
        "Petah Tikva",
        "Petach Tikva, Israel",
        "Be'er Sheva",
        "Beersheba",
        "Rosh HaAyin",
        "Tel Aviv - Israel",
        "Israel - Remote",
        "Remote, Israel",
        "Remote / Israel",
        "Tel Aviv / London",
        "London or Tel Aviv",
        "TEL AVIV",
        "  haifa  ",
        "Modi’in",
        "Herzliya, IL",
        "Arad, Israel",
        "Arad, IL",
        "אשדוד",
    ],
)
def test_israeli_locations(location: str) -> None:
    assert is_in_israel(location) is True


@pytest.mark.parametrize(
    "location",
    [
        "",
        "   ",
        "Remote",
        "London",
        "New York, NY",
        "Remote, United States",
        "Poland",
        "Berlin / Paris",
        "Portland, Oregon",
        "IL",
        "Chicago, IL",
        "Remote, IL",
        "IL, IL",
        "Arad",
        "Arad / arad",
        "Carmel, Indiana",
    ],
)
def test_other_locations(location: str) -> None:
    assert is_in_israel(location) is False


def test_places_are_normalised() -> None:
    for names in (COUNTRY_NAMES, ALIASES, AMBIGUOUS_NAMES, HEBREW_LOCALITIES, ENGLISH_LOCALITIES):
        assert all(place == normalise_place(place) for place in names)


def test_locality_lists_are_loaded_from_the_data_files() -> None:
    assert len(HEBREW_LOCALITIES) > 1000
    assert len(ENGLISH_LOCALITIES) > 1000
    assert {"אשדוד", "קריית גת"} <= HEBREW_LOCALITIES
    assert {"tel aviv yafo", "kiryat gat"} <= ENGLISH_LOCALITIES
    assert not any(name.startswith("#") for name in HEBREW_LOCALITIES | ENGLISH_LOCALITIES)


def test_scripts_are_kept_apart() -> None:
    assert not any("a" <= char <= "z" for name in HEBREW_LOCALITIES for char in name)
    assert not any("א" <= char <= "ת" for name in ENGLISH_LOCALITIES for char in name)


@pytest.mark.parametrize(
    "location", ["Nov", "Dalton", "Nesher", "Ofra", "Jerusalem, Ohio", "Dalton, GA"]
)
def test_weak_or_vetoed_english_names(location: str) -> None:
    assert is_in_israel(location) is False


@pytest.mark.parametrize(
    "location", ["Dalton, Israel", "Remote (Israel)", "Ramat-Gan", "Herzliya Pituach", "חיפה, NY"]
)
def test_revision_2_true(location: str) -> None:
    assert is_in_israel(location) is True


def test_company_is_israeli_upgrades_only_weak_parts() -> None:
    assert is_in_israel("Remote, IL", company_is_israeli=True) is True
    assert is_in_israel("Arad", company_is_israeli=True) is True
    assert is_in_israel("Remote", company_is_israeli=True) is False
    assert is_in_israel("London", company_is_israeli=True) is False
