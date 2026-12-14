"""Job insights: similar postings and the model assessment from the local file."""

import json
import logging

import pytest

from tests.api.support import Api, add_logo

pytestmark = pytest.mark.integration


def _posting(api: Api, company: int, title: str, family: str = "backend", **kw: object) -> int:
    posting_id = api.seed.posting(company, title=title, **kw)  # type: ignore[arg-type]
    api.seed.facts(posting_id, role_family=family)
    return posting_id


def test_similar_postings_are_best_match_first_one_per_company(api: Api) -> None:
    add_logo(api.techmap, "31")
    acme = api.seed.company("Acme")
    bee = api.seed.company("Bee", number="31")
    cat = api.seed.company("Cat")
    dog = api.seed.company("Dog")
    me = _posting(api, acme, "Backend Developer")
    exact = _posting(api, bee, "Backend Developer")
    _posting(api, bee, "Backend Developer II")  # same company: only its best one shows
    near = _posting(api, cat, "Senior Backend Developer")
    far = _posting(api, dog, "Python Platform Wizard")
    body = api.get(f"/jobs/{me}/insights")
    assert body["model"] is None
    assert [s["id"] for s in body["similar"]] == [exact, near, far]
    first = body["similar"][0]
    assert first == {
        "id": exact,
        "title": "Backend Developer",
        "company_name": "Bee",
        "company_id": bee,
        "has_logo": True,
        "score": 100,
    }
    assert body["similar"][1]["has_logo"] is False
    assert body["similar"][0]["score"] >= body["similar"][1]["score"] >= body["similar"][2]["score"]


def test_similar_postings_match_the_family_and_skip_closed_foreign_and_itself(api: Api) -> None:
    acme = api.seed.company("Acme")
    me = _posting(api, acme, "Backend Developer")
    _posting(api, api.seed.company("Data Co"), "Backend Developer", family="data")
    _posting(api, api.seed.company("Closed Co"), "Backend Developer", closed=True)
    _posting(api, api.seed.company("Abroad Co"), "Backend Developer", in_israel=False)
    api.seed.posting(api.seed.company("No Facts Co"), title="Backend Developer")
    assert api.get(f"/jobs/{me}/insights")["similar"] == []


def test_at_most_five_similar_postings(api: Api) -> None:
    me = _posting(api, api.seed.company("Acme"), "Backend Developer")
    for i in range(8):
        _posting(api, api.seed.company(f"Co{i}"), f"Backend Developer {i}")
    assert len(api.get(f"/jobs/{me}/insights")["similar"]) == 5


def test_a_posting_of_unknown_family_or_without_facts_has_no_similar_ones(api: Api) -> None:
    acme = api.seed.company("Acme")
    _posting(api, api.seed.company("Other"), "Mystery Role", family="unknown")
    unknown = _posting(api, acme, "Mystery Role", family="unknown")
    bare = api.seed.posting(acme, title="Mystery Role")
    assert api.get(f"/jobs/{unknown}/insights")["similar"] == []
    assert api.get(f"/jobs/{bare}/insights")["similar"] == []


def test_an_unknown_posting_is_404(api: Api) -> None:
    assert api.client.get("/api/v1/jobs/999999/insights").status_code == 404


MODEL = {
    "model": "test-model",
    "verdict": "strong",
    "summary": "Good fit.",
    "quotes": ["a quote"],
    "strengths": ["one", "two"],
    "gaps": ["gap"],
    "private_note": "do not show",
}


def test_the_model_assessment_comes_from_the_local_file(api: Api) -> None:
    mine = _posting(api, api.seed.company("Acme"), "Backend Developer")
    other = _posting(api, api.seed.company("Bee"), "Other")
    (api.local / "insights.json").write_text(json.dumps({str(mine): MODEL}), encoding="utf-8")
    body = api.get(f"/jobs/{mine}/insights")
    assert body["model"] == {
        "model": "test-model",
        "verdict": "strong",
        "summary": "Good fit.",
        "quotes": ["a quote"],
        "strengths": ["one", "two"],
        "gaps": ["gap"],
    }
    assert api.get(f"/jobs/{other}/insights")["model"] is None


def test_missing_lists_in_a_model_entry_are_empty(api: Api) -> None:
    mine = _posting(api, api.seed.company("Acme"), "Backend Developer")
    entry = {"model": "m", "verdict": "v", "summary": "s"}
    (api.local / "insights.json").write_text(json.dumps({str(mine): entry}), encoding="utf-8")
    model = api.get(f"/jobs/{mine}/insights")["model"]
    assert (model["quotes"], model["strengths"], model["gaps"]) == ([], [], [])


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        "[]",
        '"text"',
        '{"1": "not an object"}',
        '{"1": {"model": "m"}}',
        "",
        "[" * 100_000,
    ],
)
def test_an_invalid_file_is_logged_and_gives_no_model(
    api: Api, content: str, caplog: pytest.LogCaptureFixture
) -> None:
    mine = _posting(api, api.seed.company("Acme"), "Backend Developer")
    content = content.replace('"1"', f'"{mine}"')
    (api.local / "insights.json").write_text(content, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        body = api.get(f"/jobs/{mine}/insights")
    assert body["model"] is None
    assert body["similar"] == []
    assert "insights.json" in caplog.text
