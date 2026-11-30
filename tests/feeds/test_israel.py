# ruff: noqa: RUF001  # Hebrew letters and quote marks are intended here
import pytest

from job_radar.feeds.israel import ISRAELI_PLACES, is_in_israel


@pytest.mark.parametrize(
    "location",
    [
        "Israel",
        "ישראל",
        "IL",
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
    ],
)
def test_other_locations(location: str) -> None:
    assert is_in_israel(location) is False


def test_places_are_normalised() -> None:
    assert all(place == place.casefold().strip() for place in ISRAELI_PLACES)
