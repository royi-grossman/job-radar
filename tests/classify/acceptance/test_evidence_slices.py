# ruff: noqa: RUF001
"""Every evidence item is an exact slice of the normalised field it points at."""

import pytest

from job_radar.classify.api import (
    Facts,
    Field,
    NormalisedPosting,
    PostingForClassify,
    RulesStage,
    run_chain,
)

from .support import EXAMPLE_POSTINGS, normalised

KNOWN_FACTS = {"role_family", "min_years", "seniority"}


def assert_slices_match(facts: Facts, posting: NormalisedPosting) -> None:
    for item in facts.evidence:
        assert item.fact in KNOWN_FACTS
        field_text = posting.title if item.field is Field.TITLE else posting.body_text
        assert 0 <= item.start < item.end <= len(field_text)
        assert item.text != ""
        assert field_text[item.start : item.end] == item.text


@pytest.mark.parametrize(("title", "body"), EXAMPLE_POSTINGS)
def test_evidence_text_equals_the_normalised_field_slice(title: str, body: str) -> None:
    posting = normalised(title, body)
    assert_slices_match(RulesStage().facts(posting), posting)


@pytest.mark.parametrize(("title", "body"), EXAMPLE_POSTINGS)
def test_chain_evidence_points_into_the_normalised_text(title: str, body: str) -> None:
    result = run_chain(PostingForClassify(title=title, body_text=body), [RulesStage()])
    assert_slices_match(result, normalised(title, body))


def test_offsets_refer_to_normalised_not_raw_text() -> None:
    posting = normalised("מפתח/ת  Backend", "ניסיון\u200f   ‘רב’\n3+ years of experience")
    facts = RulesStage().facts(posting)
    assert facts.evidence
    assert_slices_match(facts, posting)
