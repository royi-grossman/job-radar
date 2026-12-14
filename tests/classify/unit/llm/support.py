"""Shared helpers for the language model stage tests."""

import json
from typing import Any

from job_radar.classify.api import (
    NormalisedPosting,
    PostingForClassify,
    RulesStage,
    normalise_posting,
)
from job_radar.classify.models import Facts

TITLE = "Backend Developer"
BODY = (
    "Join our team and build payment services.\n"
    "You will own services end to end. We ask for four years of experience with Python."
)
UNDECIDED_BODY = "Join our team and build payment services.\nYou will own services end to end."


def posting(title: str = TITLE, body: str = BODY) -> NormalisedPosting:
    return normalise_posting(PostingForClassify(title, body))


def rules_for(p: NormalisedPosting) -> Facts:
    return RulesStage().facts(p)


def answer(**overrides: Any) -> str:
    data: dict[str, Any] = {
        "role_family": "backend",
        "min_years": 4,
        "seniority": "mid",
        "quotes": {
            "role_family": "Backend Developer",
            "seniority": "own services end to end",
            "min_years": "four years of experience",
        },
    }
    data.update(overrides)
    return json.dumps(data)
