"""Event topics, consumer groups, and DLQ naming (§3.11 5b, ADR 0003).

Five event topics, each with a dedicated consumer group. Dead-letter topics
follow the ``<topic>.dlq`` convention.
"""

from __future__ import annotations

TOPICS: frozenset[str] = frozenset(
    {
        "company.changed",
        "posting.discovered",
        "posting.classified",
        "lead.ranked",
        "source.run",
    }
)

GROUPS: dict[str, frozenset[str]] = {
    "classifier": frozenset({"posting.discovered"}),
    "embedder": frozenset({"posting.discovered"}),
    "scorer": frozenset({"posting.classified", "company.changed"}),
}


def dlq(topic: str) -> str:
    """Dead-letter topic for ``topic``: ``<topic>.dlq``."""
    return f"{topic}.dlq"


def consumer_group(stage: str) -> str:
    """Consumer group name for a processing stage (same as the stage name)."""
    return stage


def sse_group() -> None:
    """SSE fan-out uses no consumer group (reads latest offset only)."""
    return None


def sse_offset_policy() -> str:
    """SSE fan-out reads from the latest offset."""
    return "latest"
