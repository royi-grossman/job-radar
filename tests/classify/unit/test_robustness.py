import time

import pytest

from job_radar.classify.api import PostingForClassify, RulesStage, run_chain

_BUDGET_SECONDS = 0.5


@pytest.mark.parametrize(
    "body",
    [
        "You will lead " + "-" * 50,
        "mentor " + "a-" * 400,
        "mentor " + "'" * 100_000,
        "lead " + "=" * 100_000,
        "train " + "*" * 100_000,
        "lead " * 20_000,
        "הנחיית " + "ג'" * 20_000,
        "3-4" + " " * 50_000 + "x",
        "experience " + "1 " * 30_000,
        "Nice to have:\n" * 5_000,
    ],
)
def test_classifying_adversarial_bodies_stays_fast(body: str) -> None:
    started = time.perf_counter()
    run_chain(PostingForClassify("Backend Developer", body), [RulesStage()])
    assert time.perf_counter() - started < _BUDGET_SECONDS
