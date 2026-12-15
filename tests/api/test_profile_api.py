"""The profile endpoints: read, replace, reset, validation, and the effect on verdicts."""

import json
from typing import Any

import pytest

from job_radar.classify.api import DEFAULT_PROFILE
from tests.api.support import Api

pytestmark = pytest.mark.integration

DEFAULT_BODY = {
    "target_families": sorted(f.value for f in DEFAULT_PROFILE.target_families),
    "seniority": sorted(s.value for s in DEFAULT_PROFILE.seniority),
    "min_years": DEFAULT_PROFILE.min_years,
    "max_years": DEFAULT_PROFILE.max_years,
    "is_default": True,
}
SENIOR_ONLY = {
    "target_families": ["backend", "full_stack"],
    "seniority": ["senior"],
    "min_years": 0,
    "max_years": None,
}


def _rows(api: Api) -> int:
    return api.seed.count("SELECT count(*) FROM core.user_profile")


def _delete(api: Api) -> Any:
    return api.client.delete("/api/v1/profile", headers={"Content-Type": "application/json"})


def _senior_posting(api: Api, title: str = "Senior Backend Engineer") -> int:
    company = api.seed.company("Acme")
    board = api.seed.board(company)
    posting = api.seed.posting(company, board_id=board, title=title)
    api.seed.facts(posting, role_family="backend", seniority="senior")
    return posting


def test_without_a_row_the_default_profile_is_returned(api: Api) -> None:
    assert api.get("/profile") == DEFAULT_BODY
    assert _rows(api) == 0


def test_put_stores_the_profile_and_returns_it(api: Api) -> None:
    response = api.put("/profile", SENIOR_ONLY)
    assert response.status_code == 200, response.text
    expected = {**SENIOR_ONLY, "is_default": False}
    assert response.json() == expected
    assert api.get("/profile") == expected
    assert _rows(api) == 1


def test_put_again_replaces_the_row(api: Api) -> None:
    api.put("/profile", SENIOR_ONLY)
    body = {
        "target_families": ["qa"],
        "seniority": ["entry", "mid"],
        "min_years": 1,
        "max_years": 4,
    }
    response = api.put("/profile", body)
    assert response.status_code == 200
    assert api.get("/profile") == {**body, "is_default": False}
    assert _rows(api) == 1


def test_lists_are_returned_sorted_and_without_duplicates(api: Api) -> None:
    response = api.put(
        "/profile",
        {
            "target_families": ["qa", "backend", "backend"],
            "seniority": ["senior", "mid"],
            "min_years": 0,
            "max_years": None,
        },
    )
    assert response.status_code == 200
    assert response.json()["target_families"] == ["backend", "qa"]
    assert response.json()["seniority"] == ["mid", "senior"]


def test_missing_keys_take_the_defaults(api: Api) -> None:
    response = api.put("/profile", {"seniority": ["senior"], "max_years": None})
    assert response.status_code == 200
    body = response.json()
    assert body["target_families"] == DEFAULT_BODY["target_families"]
    assert body["seniority"] == ["senior"]
    assert body["min_years"] == 0
    assert body["max_years"] is None


def test_an_empty_object_gives_the_default_values(api: Api) -> None:
    response = api.put("/profile", {})
    assert response.status_code == 200
    body = response.json()
    assert {k: v for k, v in body.items() if k != "is_default"} == {
        k: v for k, v in DEFAULT_BODY.items() if k != "is_default"
    }


def test_delete_goes_back_to_the_default(api: Api) -> None:
    api.put("/profile", SENIOR_ONLY)
    response = _delete(api)
    assert response.status_code == 200, response.text
    assert response.json() == DEFAULT_BODY
    assert api.get("/profile") == DEFAULT_BODY
    assert _rows(api) == 0


def test_delete_without_a_row_is_fine(api: Api) -> None:
    response = _delete(api)
    assert response.status_code == 200
    assert response.json() == DEFAULT_BODY


@pytest.mark.parametrize(
    ("body", "word"),
    [
        ({"colour": "red"}, "colour"),
        ({"target_families": []}, "target_families"),
        ({"target_families": ["chef"]}, "chef"),
        ({"target_families": ["unknown"]}, "unknown"),
        ({"seniority": []}, "seniority"),
        ({"seniority": ["unknown"]}, "seniority"),
        ({"seniority": ["wizard"]}, "wizard"),
        ({"min_years": -1}, "min_years"),
        ({"min_years": "x"}, "min_years"),
        ({"max_years": -2}, "max_years"),
        ({"max_years": 2.5}, "max_years"),
        ({"min_years": 5, "max_years": 4}, "max_years"),
    ],
)
def test_bad_input_gives_422_with_the_message_and_stores_nothing(
    api: Api, body: dict[str, Any], word: str
) -> None:
    response = api.put("/profile", body)
    assert response.status_code == 422
    assert word in response.text
    assert _rows(api) == 0
    assert api.get("/profile") == DEFAULT_BODY


@pytest.mark.parametrize("body", [[], "text", 3, None])
def test_a_body_that_is_not_an_object_gives_422(api: Api, body: Any) -> None:
    response = api.client.put(
        "/api/v1/profile", content=json.dumps(body), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert _rows(api) == 0


def test_a_failed_put_keeps_the_stored_profile(api: Api) -> None:
    api.put("/profile", SENIOR_ONLY)
    assert api.put("/profile", {"seniority": []}).status_code == 422
    assert api.get("/profile") == {**SENIOR_ONLY, "is_default": False}


def test_each_user_has_their_own_row(api: Api) -> None:
    other = api.seed.other_user()
    api.seed.run(
        "INSERT INTO core.user_profile (user_id, target_families, seniority) "
        "VALUES (:u, ARRAY['qa'], ARRAY['mid'])",
        u=other,
    )
    assert api.get("/profile") == DEFAULT_BODY
    api.put("/profile", SENIOR_ONLY)
    assert _delete(api).status_code == 200
    stored = api.seed.count(
        "SELECT count(*) FROM core.user_profile WHERE user_id = :u AND seniority = ARRAY['mid']",
        u=other,
    )
    assert stored == 1
    assert (
        api.seed.count("SELECT count(*) FROM core.user_profile WHERE user_id = :u", u=api.user_id)
        == 0
    )


def test_a_stored_row_that_is_not_valid_falls_back_to_the_default(api: Api) -> None:
    api.seed.run(
        "INSERT INTO core.user_profile (user_id, target_families, seniority) "
        "VALUES (:u, ARRAY['no_such_family'], ARRAY['mid'])",
        u=api.user_id,
    )
    assert api.get("/profile") == DEFAULT_BODY
    assert api.client.get("/api/v1/jobs").status_code == 200


def test_the_verdict_and_score_in_the_jobs_list_follow_the_profile(api: Api) -> None:
    posting = _senior_posting(api)
    (before,) = api.jobs(tab="all")["items"]
    assert before["id"] == posting
    assert before["verdict"] == "unfit"
    assert api.job_ids(tab="for_me") == []

    api.put("/profile", SENIOR_ONLY)
    (after,) = api.jobs(tab="all")["items"]
    assert after["verdict"] == "fit"
    assert after["score"] != before["score"]
    assert api.job_ids(tab="for_me") == [posting]
    assert api.job_ids(tab="all", verdict="fit") == [posting]

    _delete(api)
    (reset,) = api.jobs(tab="all")["items"]
    assert reset["verdict"] == "unfit"
    assert reset["score"] == before["score"]
    assert api.job_ids(tab="for_me") == []


def test_the_family_list_of_the_profile_changes_the_for_me_tab(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    posting = api.seed.posting(company, board_id=board, title="QA Engineer")
    api.seed.facts(posting, role_family="qa", seniority="entry")
    assert api.job_ids(tab="for_me") == []
    api.put("/profile", {"target_families": ["qa"]})
    assert api.job_ids(tab="for_me") == [posting]


def test_the_drawer_shows_the_verdict_of_the_profile(api: Api) -> None:
    posting = _senior_posting(api)
    assert api.get(f"/jobs/{posting}")["verdict"] == "unfit"
    api.put("/profile", SENIOR_ONLY)
    assert api.get(f"/jobs/{posting}")["verdict"] == "fit"
