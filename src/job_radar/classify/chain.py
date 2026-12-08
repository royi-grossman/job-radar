"""Runs classifier stages in order; the first stage that decides wins."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

from job_radar.classify.models import (
    Facts,
    Method,
    NormalisedPosting,
    PostingForClassify,
    RoleFamily,
    Seniority,
)
from job_radar.classify.normalise import normalise_posting
from job_radar.classify.rules import RulesStage


class ClassifierStage(Protocol):
    name: str

    def decide(self, p: NormalisedPosting) -> Facts | None:
        """Facts when this stage is sure, else `None` so the next stage can try."""
        ...


_NO_FACTS = Facts(RoleFamily.UNKNOWN, None, Seniority.UNKNOWN, Method.NONE, (), "none")


def run_chain(p: PostingForClassify, stages: Sequence[ClassifierStage]) -> Facts:
    """Normalise once, then ask each stage in order.

    When no stage decides, the rules stage's partial facts are kept with method NONE
    ("needs a look"); without a rules stage there are no facts to keep.
    """
    normalised = normalise_posting(p)
    for stage in stages:
        facts = stage.decide(normalised)
        if facts is not None:
            return facts
    for stage in stages:
        if isinstance(stage, RulesStage):
            return replace(stage.facts(normalised), method=Method.NONE)
    return _NO_FACTS
