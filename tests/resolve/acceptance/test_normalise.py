"""Company-name normalising: legal suffixes, quote marks, punctuation, spaces."""

import pytest

from job_radar.resolve.api import normalise_company_name


@pytest.mark.parametrize(
    "name",
    [
        "Acme Ltd",
        "ACME LTD.",
        "Acme Limited",
        "Acme Inc",
        "Acme Inc.",
        "Acme Incorporated",
        "Acme LLC",
        "Acme L.L.C.",
        "Acme Corp",
        "Acme Corp.",
        "Acme Corporation",
        "Acme Co",
        "Acme Co.",
        "Acme GmbH",
        "Acme PLC",
        "Acme S.A.",
        "Acme B.V.",
        "Acme (Israel)",
        "Acme Israel",
        "Acme Israel Ltd",
        "Acme Co. Ltd.",
        "Acme Ltd Inc",
        "Acme, Ltd",
        "Acme Ltd,",
        "Acme Inc.,",
        "Acme (Israel),",
        "  Acme \t Ltd  ",
        "Acme\u00a0Ltd",
        "\uff21\uff43\uff4d\uff45 Ltd",
    ],
)
def test_legal_suffixes_at_the_end_are_dropped(name: str) -> None:
    assert normalise_company_name(name) == "acme"


@pytest.mark.parametrize(
    "name",
    [
        'אקמי בע"מ',
        "אקמי בעמ",
        "אקמי בע''מ",
        "אקמי בע\u05f4מ",  # gershayim
        "אקמי בע\u201dמ",  # right double quote
        "אקמי בע\u05f3\u05f3מ",  # two geresh marks
        "אקמי בע\u2019\u2019מ",  # two right single quotes
    ],
)
def test_hebrew_suffix_is_dropped_in_every_quote_style(name: str) -> None:
    assert normalise_company_name(name) == "אקמי"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Acme Labs", "acme labs"),
        ("Ltd Acme", "ltd acme"),
        ("Acme Incorporated Labs", "acme incorporated labs"),
        ("Alco", "alco"),
        ("Acme Dltd", "acme dltd"),
        ("Israel", "israel"),
        ("Israel Ltd", "israel"),
        ("Ltd", "ltd"),
        ("Inc.", "inc"),
        ("Ltd Inc", "ltd"),
        ("Corp.", "corp"),
        ("Acme-Labs, Inc.", "acme labs"),
        ("AT&T", "at t"),
        ("Acme.io", "acme io"),
        ("3M Co", "3m"),
        ("Acme    Labs", "acme labs"),
        ("Straße GmbH", "strasse"),
        ("אקמי  מעבדות", "אקמי מעבדות"),
    ],
)
def test_other_names_keep_their_words_and_lose_punctuation(name: str, expected: str) -> None:
    assert normalise_company_name(name) == expected


@pytest.mark.parametrize("name", ["", "   ", "!!!", "...", "-"])
def test_names_without_any_word_become_empty(name: str) -> None:
    assert normalise_company_name(name) == ""


@pytest.mark.parametrize("name", ["Acme Co. Ltd.", 'אקמי בע"מ', "AT&T Israel Ltd", "Acme Labs"])
def test_normalising_twice_changes_nothing(name: str) -> None:
    once = normalise_company_name(name)
    assert normalise_company_name(once) == once
