"""The label queue: Hebrew first, stable shuffle, skips, progress and validation."""

import dataclasses
import hashlib
from typing import Any

import pytest
from sqlalchemy.orm import Session

from job_radar.labels.api import Label, LabelProgress, next_in_queue, progress, save_label, skip
from tests.api.support import Api

pytestmark = pytest.mark.integration

HEBREW_TITLE = "מפתח/ת Backend לצוות הליבה"
HEBREW_BODY = "אנחנו מחפשים מפתחים ומפתחות מצוינים להצטרף אלינו, ניסיון של שנה לפחות"
ENGLISH_TITLE = "Backend Developer"
ENGLISH_BODY = "We are looking for great developers to join our team of engineers."


def _post(api: Api, company: int, board: int, hebrew: bool, **kwargs: Any) -> int:
    title, body = (HEBREW_TITLE, HEBREW_BODY) if hebrew else (ENGLISH_TITLE, ENGLISH_BODY)
    posting = api.seed.posting(company, board_id=board, title=title, body=body, **kwargs)
    api.seed.facts(posting, "backend", "entry", 1)
    return posting


def _shuffle_order(user: int, ids: list[int]) -> list[int]:
    return sorted(ids, key=lambda p: (hashlib.md5(f"{user}:{p}".encode()).hexdigest(), p))


def _posting_id(body: dict[str, Any]) -> int:
    assert set(body) == {"posting", "progress"}
    return int(body["posting"]["id"])


def _next(api: Api) -> int | None:
    response = api.client.get("/api/v1/labels/next")
    if response.status_code == 204:
        assert response.content == b""
        return None
    assert response.status_code == 200, response.text
    body = response.json()
    assert "progress" in body
    return _posting_id(body)


def _label(api: Api, posting: int, verdict: str = "fit") -> dict[str, Any]:
    response = api.put(
        f"/labels/{posting}", {"verdict": verdict, "role_family": "backend", "min_years": 1}
    )
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


@pytest.fixture
def world(api: Api) -> dict[str, list[int]]:
    company = api.seed.company()
    board = api.seed.board(company)
    hebrew = [_post(api, company, board, True) for _ in range(28)]
    english = [_post(api, company, board, False) for _ in range(6)]
    # Never in the queue: closed, abroad, and without facts.
    _post(api, company, board, True, closed=True)
    _post(api, company, board, True, in_israel=False)
    api.seed.posting(company, board_id=board, title=HEBREW_TITLE, body=HEBREW_BODY)
    return {"hebrew": hebrew, "english": english}


def test_hebrew_postings_come_first_in_a_stable_shuffle(
    api: Api, world: dict[str, list[int]]
) -> None:
    expected = _shuffle_order(api.user_id, world["hebrew"])
    assert _next(api) == expected[0]
    assert _next(api) == expected[0]  # the same across calls
    for posting in expected[:25]:
        assert _next(api) == posting
        _label(api, posting)


def test_after_25_hebrew_labels_everything_left_is_one_shuffled_group(
    api: Api, world: dict[str, list[int]]
) -> None:
    served: list[int] = []
    for _ in range(25):
        posting = _next(api)
        assert posting is not None
        assert posting in world["hebrew"]
        _label(api, posting)
        served.append(posting)
    remaining = [p for p in world["hebrew"] + world["english"] if p not in served]
    expected = _shuffle_order(api.user_id, remaining)
    rest: list[int] = []
    while (posting := _next(api)) is not None:
        rest.append(posting)
        _label(api, posting)
    assert rest == expected
    assert api.client.get("/api/v1/labels/next").status_code == 204


def test_english_comes_after_hebrew_before_25_labels(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    hebrew = _post(api, company, board, True)
    _post(api, company, board, False)
    assert _next(api) == hebrew
    api.post(f"/labels/{hebrew}/skip", {})
    assert _next(api) is not None  # the queue does not stall when Hebrew runs out


def test_skip_keeps_an_existing_label_and_unknown_postings_are_404(
    api: Api, world: dict[str, list[int]]
) -> None:
    posting = world["english"][0]
    _label(api, posting, "unfit")
    assert api.post(f"/labels/{posting}/skip", {}).json()["labelled"] == 1
    assert api.seed.count("SELECT count(*) FROM core.golden_label WHERE verdict = 'unfit'") == 1
    assert api.post("/labels/987654/skip", {}).status_code == 404
    body = {"verdict": "fit", "role_family": "backend", "min_years": None}
    assert api.put("/labels/987654", body).status_code == 404


def test_any_role_family_including_unknown_is_a_valid_label(
    api: Api, world: dict[str, list[int]]
) -> None:
    body = {"verdict": "unclear", "role_family": "unknown", "min_years": 99}
    assert api.put(f"/labels/{world['english'][0]}", body).status_code == 200


def test_skips_do_not_count_towards_the_hebrew_target(
    api: Api, world: dict[str, list[int]]
) -> None:
    order = _shuffle_order(api.user_id, world["hebrew"])
    for posting in order[:3]:
        assert _next(api) == posting
        response = api.post(f"/labels/{posting}/skip", {})
        assert response.status_code == 200
        assert response.json()["labelled"] == 0
    for posting in order[3:27]:  # 24 labels
        assert _next(api) == posting
        _label(api, posting)
    assert _next(api) == order[27]  # still Hebrew: only 24 labels were saved
    assert api.get("/labels/progress")["labelled_hebrew"] == 24


def test_a_skipped_or_labelled_posting_never_comes_back(
    api: Api, world: dict[str, list[int]]
) -> None:
    seen: set[int] = set()
    for turn in range(10):
        posting = _next(api)
        assert posting is not None
        assert posting not in seen
        seen.add(posting)
        if turn % 2:
            _label(api, posting)
        else:
            api.post(f"/labels/{posting}/skip", {})
    assert api.seed.count("SELECT count(*) FROM core.golden_label WHERE verdict = 'skipped'") == 5


def test_progress_counts_labels_without_skips_and_relabelling_replaces(
    api: Api, world: dict[str, list[int]]
) -> None:
    assert api.get("/labels/progress") == {
        "labelled": 0, "labelled_hebrew": 0, "target": 60, "target_hebrew": 25,
    }  # fmt: skip
    hebrew, english = world["hebrew"][0], world["english"][0]
    assert _label(api, hebrew)["labelled"] == 1
    assert _label(api, english, "unfit")["labelled"] == 2
    api.post(f"/labels/{world['hebrew'][1]}/skip", {})
    result = _label(api, hebrew, "unclear")
    assert result == {"labelled": 2, "labelled_hebrew": 1, "target": 60, "target_hebrew": 25}
    assert api.get("/labels/progress") == result
    stored = api.seed.count(
        "SELECT count(*) FROM core.golden_label WHERE posting_id = :p AND verdict = 'unclear'",
        p=hebrew,
    )
    assert stored == 1


def test_another_users_labels_change_nothing_here(api: Api, world: dict[str, list[int]]) -> None:
    other = api.seed.other_user()
    for posting in world["hebrew"][:5]:
        api.seed.label(other, posting)
    assert api.get("/labels/progress")["labelled"] == 0
    assert _next(api) == _shuffle_order(api.user_id, world["hebrew"])[0]


@pytest.mark.parametrize(
    "body",
    [
        {"verdict": "maybe", "role_family": "backend"},
        {"verdict": "skipped", "role_family": "backend"},
        {"verdict": "fit", "role_family": "wizard"},
        {"verdict": "fit"},
        {"verdict": "fit", "role_family": None},
        {"verdict": "fit", "role_family": "backend", "min_years": -1},
        {"verdict": "fit", "role_family": "backend", "min_years": "two"},
        {},
    ],
)
def test_invalid_labels_are_422_and_store_nothing(
    api: Api, world: dict[str, list[int]], body: dict[str, Any]
) -> None:
    assert api.put(f"/labels/{world['english'][0]}", body).status_code == 422
    assert api.seed.count("SELECT count(*) FROM core.golden_label") == 0


def test_min_years_may_be_null(api: Api, world: dict[str, list[int]]) -> None:
    response = api.put(
        f"/labels/{world['english'][0]}",
        {"verdict": "unclear", "role_family": "other", "min_years": None},
    )
    assert response.status_code == 200


def test_empty_queue_gives_204(api: Api) -> None:
    company = api.seed.company()
    only = _post(api, company, api.seed.board(company), False)
    assert _next(api) == only
    api.post(f"/labels/{only}/skip", {})
    assert api.client.get("/api/v1/labels/next").status_code == 204


# The module functions.


def test_label_validates_its_values_and_is_frozen_and_slotted() -> None:
    label = Label(verdict="fit", role_family="backend", min_years=0)
    assert not hasattr(label, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        label.verdict = "unfit"  # type: ignore[misc]
    for bad in (
        {"verdict": "skipped", "role_family": "backend", "min_years": None},
        {"verdict": "nope", "role_family": "backend", "min_years": None},
        {"verdict": "fit", "role_family": "wizard", "min_years": None},
        {"verdict": "fit", "role_family": "backend", "min_years": -1},
    ):
        with pytest.raises(ValueError):
            Label(**bad)


def test_module_functions_save_skip_and_report(api: Api, world: dict[str, list[int]]) -> None:
    user = api.user_id
    first, second = world["hebrew"][0], world["english"][0]
    with Session(api.db.api) as session:
        assert next_in_queue(session, user) == _shuffle_order(user, world["hebrew"])[0]
        save_label(session, user, first, Label(verdict="fit", role_family="backend", min_years=1))
        save_label(session, user, first, Label(verdict="unfit", role_family="qa", min_years=None))
        skip(session, user, second)
        result = progress(session, user)
        assert isinstance(result, LabelProgress)
        assert (result.labelled, result.labelled_hebrew) == (1, 1)
        assert (result.target, result.target_hebrew) == (60, 25)
        session.rollback()  # nothing was committed
    assert api.seed.count("SELECT count(*) FROM core.golden_label") == 0
