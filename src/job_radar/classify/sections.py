"""Section headings in posting bodies: "Nice to have:" and "Requirements:" blocks."""

import re
from enum import StrEnum

from job_radar.classify.matching import build_matcher


class SectionKind(StrEnum):
    NICE_TO_HAVE = "nice_to_have"
    REQUIREMENTS = "requirements"
    OTHER = "other"


_NICE_HEADINGS = build_matcher(
    ("nice to have", "advantages", "advantage", "bonus", "preferred", "יתרונות", "יתרון", "רצוי")
)
_REQUIREMENT_HEADINGS = build_matcher(
    (
        "requirements",
        "qualifications",
        "what you need",
        "what we're looking for",
        "דרישות",
        "דרישות התפקיד",
        "דרישות המשרה",
        "מה אנחנו מחפשים",
        "כישורים",
    )
)
# Bullet characters and spaces around a line, which do not belong to a heading's wording.
_DECORATION = re.compile(r"^[\s\-\u2022\u00b7*#>]+|[\s\-\u2022\u00b7*#]+$")
_MAX_HEADING_LENGTH = 60


def _heading_kind(line: str) -> SectionKind | None:
    """The kind of section a line opens, or `None` when the line is not a heading."""
    text = _DECORATION.sub("", line)
    if not text or len(text) > _MAX_HEADING_LENGTH:
        return None
    bare = text.rstrip(":").strip()
    nice, requirement = _NICE_HEADINGS.first(bare), _REQUIREMENT_HEADINGS.first(bare)
    names_only_a_heading = (0, len(bare)) in (nice, requirement)
    if not text.endswith(":") and not names_only_a_heading:
        return None
    if nice is not None:
        return SectionKind.NICE_TO_HAVE
    if requirement is not None:
        return SectionKind.REQUIREMENTS
    return SectionKind.OTHER


def line_kinds(text: str) -> list[tuple[int, str, SectionKind | None]]:
    """Every line with its start offset and the section it sits in (`None` outside any).

    A heading line starts a section that lasts until the next heading or a blank line.
    """
    result: list[tuple[int, str, SectionKind | None]] = []
    current: SectionKind | None = None
    offset = 0
    for line in text.split("\n"):
        heading = _heading_kind(line)
        if not line.strip():
            current = None
        elif heading is not None:
            current = None if heading == SectionKind.OTHER else heading
        result.append((offset, line, current))
        offset += len(line) + 1
    return result
