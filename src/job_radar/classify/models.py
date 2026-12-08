"""Plain values passed into the classifier."""

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class PostingForClassify:
    title: str
    body_text: str


@dataclass(slots=True, frozen=True)
class NormalisedPosting:
    title: str
    body_text: str
