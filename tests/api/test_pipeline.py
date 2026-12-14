"""The pipeline: cards from the local file, with posting details from the database."""

import json
import logging
from typing import Any

import pytest

from tests.api.support import Api, add_logo

pytestmark = pytest.mark.integration


def _write(api: Api, data: Any) -> None:
    (api.local / "pipeline.json").write_text(json.dumps(data), encoding="utf-8")


def _card(posting_id: int, **fields: Any) -> dict[str, Any]:
    return {"id": f"c{posting_id}", "stage": "saved", "posting_id": posting_id, **fields}


def test_no_file_gives_an_empty_pipeline(api: Api) -> None:
    assert api.get("/pipeline") == {"cards": [], "quota": {"used": 0, "limit": 0}}


def test_cards_show_their_posting_and_contact(api: Api) -> None:
    add_logo(api.techmap, "41")
    acme = api.seed.company("Acme", number="41")
    posting = api.seed.posting(acme, title="Backend Developer")
    _write(
        api,
        {
            "quota": {"used": 3, "limit": 10},
            "cards": [
                _card(
                    posting,
                    stage="contacted",
                    contact={"role": "Recruiter", "name": "Dana", "email": "dana@example.test"},
                    draft="Hello Dana",
                    updated_at="2026-12-10T08:00:00+00:00",
                    note="follow up",
                    extra_key="ignored",
                )
            ],
        },
    )
    body = api.get("/pipeline")
    assert body["quota"] == {"used": 3, "limit": 10}
    [card] = body["cards"]
    assert card == {
        "id": f"c{posting}",
        "stage": "contacted",
        "posting": {
            "id": posting,
            "title": "Backend Developer",
            "company_id": acme,
            "company_name": "Acme",
            "has_logo": True,
            "url": "https://example.test/p",
        },
        "contact": {"role": "Recruiter", "name": "Dana"},
        "draft": "Hello Dana",
        "updated_at": "2026-12-10T08:00:00Z",
        "note": "follow up",
    }
    assert "dana@example.test" not in api.client.get("/api/v1/pipeline").text


def test_optional_card_fields_may_be_missing_and_ids_may_be_numbers(api: Api) -> None:
    posting = api.seed.posting(api.seed.company("Acme"))
    _write(api, {"cards": [{"id": 7, "stage": "offer", "posting_id": posting}]})
    [card] = api.get("/pipeline")["cards"]
    assert card["id"] == "7"
    assert (card["contact"], card["draft"], card["updated_at"], card["note"]) == (
        None,
        None,
        None,
        None,
    )
    assert card["posting"]["has_logo"] is False


def test_a_card_for_a_missing_posting_is_dropped(api: Api) -> None:
    posting = api.seed.posting(api.seed.company("Acme"))
    _write(api, {"cards": [_card(999999), _card(posting, stage="applied")]})
    assert [c["stage"] for c in api.get("/pipeline")["cards"]] == ["applied"]


def test_cards_keep_the_file_order(api: Api) -> None:
    company = api.seed.company("Acme")
    ids = [api.seed.posting(company, title=f"P{i}") for i in range(3)]
    _write(api, {"cards": [_card(ids[2]), _card(ids[0]), _card(ids[1])]})
    assert [c["posting"]["id"] for c in api.get("/pipeline")["cards"]] == [ids[2], ids[0], ids[1]]


def test_unusable_cards_are_dropped_and_logged(api: Api, caplog: pytest.LogCaptureFixture) -> None:
    posting = api.seed.posting(api.seed.company("Acme"))
    _write(
        api,
        {
            "cards": [
                _card(posting, stage="dreaming"),
                {"id": "x", "stage": "saved"},
                "not an object",
                _card(posting),
                _card(posting, stage="offer"),  # same id again
            ]
        },
    )
    with caplog.at_level(logging.WARNING):
        cards = api.get("/pipeline")["cards"]
    assert [c["stage"] for c in cards] == ["saved"]
    assert "pipeline.json" in caplog.text


@pytest.mark.parametrize("content", ["{broken", "[]", '"x"', "", '{"cards": "no"}'])
def test_an_invalid_file_gives_an_empty_pipeline(
    api: Api, content: str, caplog: pytest.LogCaptureFixture
) -> None:
    (api.local / "pipeline.json").write_text(content, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert api.get("/pipeline") == {"cards": [], "quota": {"used": 0, "limit": 0}}
    assert "pipeline.json" in caplog.text


def test_an_unusable_quota_is_zero_but_the_cards_stay(api: Api) -> None:
    posting = api.seed.posting(api.seed.company("Acme"))
    _write(api, {"quota": {"used": "many"}, "cards": [_card(posting)]})
    body = api.get("/pipeline")
    assert body["quota"] == {"used": 0, "limit": 0}
    assert len(body["cards"]) == 1


def test_every_stage_is_accepted(api: Api) -> None:
    company = api.seed.company("Acme")
    stages = ["saved", "contacted", "applied", "interview", "offer"]
    ids = [api.seed.posting(company, title=stage) for stage in stages]
    _write(api, {"cards": [_card(i, stage=s) for i, s in zip(ids, stages, strict=True)]})
    assert [c["stage"] for c in api.get("/pipeline")["cards"]] == stages
