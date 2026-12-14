"""The fixed sets that metric labels and span attributes come from.

A value outside its set becomes ``other``, so no label can grow without a bound. A test
compares these sets with the enums they mirror.
"""

from __future__ import annotations

from typing import Final

HIRING_SYSTEMS: Final = frozenset({"greenhouse", "comeet", "lever"})
POLL_OUTCOMES: Final = frozenset(
    {"ok", "not_modified", "failed", "blocked", "error", "not_fetched"}
)
POSTING_CHANGES: Final = ("new", "changed", "closed")
TOPICS: Final = frozenset(
    {"posting.discovered", "posting.classified", "company.changed", "lead.ranked", "source.run"}
)
HANDLE_OUTCOMES: Final = frozenset({"processed", "duplicate", "parked", "dead_lettered"})
VERDICTS: Final = frozenset({"fit", "unknown", "unfit"})
BOARD_STATUSES: Final = frozenset({"pending_review", "ok", "stale", "unhealthy", "paused", "off"})

# The only attributes a span of this application carries (the first group), and the
# only ones an instrumentation library may add to its spans (the second group). Everything
# else is dropped before export: posting text, titles, URLs, tokens and SQL never get out.
OWN_ATTRIBUTES: Final = frozenset(
    {"board_id", "hiring_system", "posting_id", "event_id", "topic", "outcome", "consumer"}
)
SPAN_ATTRIBUTES: Final = frozenset(f"radar.{name}" for name in OWN_ATTRIBUTES)
LIBRARY_SPAN_ATTRIBUTES: Final = frozenset(
    {
        "http.request.method",
        "http.route",
        "http.response.status_code",
        "url.scheme",
        "network.protocol.version",
        "error.type",
    }
)
MAX_VALUE_LENGTH: Final = 64


def pick(value: str, allowed: frozenset[str]) -> str:
    """``value`` when it is in ``allowed``, else ``other``."""
    return value if value in allowed else "other"
