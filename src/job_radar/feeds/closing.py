"""The closing rule: a posting is closed after it is missing from N runs in a row (D-016)."""

from collections.abc import Mapping, Set
from dataclasses import dataclass
from typing import Final

# Fixed for now; reading it from config comes later (needs the config loader).
CLOSE_AFTER_MISSED_RUNS: Final = 2


@dataclass(slots=True, frozen=True)
class ReconcileResult:
    misses: Mapping[str, int]
    to_close: frozenset[str]
    new_ids: frozenset[str]


def reconcile(
    open_misses: Mapping[str, int],
    fetched_ids: Set[str],
    threshold: int = CLOSE_AFTER_MISSED_RUNS,
) -> ReconcileResult:
    """Compare one fetch with the open postings.

    ``open_misses`` maps each open posting's external id to how many runs in a row it has
    been missing. Seen ids reset to 0, missing ids go up by 1, and ids that reach
    ``threshold`` are returned in ``to_close``. ``new_ids`` are fetched ids never seen
    before (D-015).
    """
    open_ids = open_misses.keys()
    seen = open_ids & fetched_ids
    missing = open_ids - fetched_ids
    misses = dict.fromkeys(seen, 0)
    misses.update({posting_id: open_misses[posting_id] + 1 for posting_id in missing})
    return ReconcileResult(
        misses=misses,
        to_close=frozenset(i for i in missing if misses[i] >= threshold),
        new_ids=frozenset(fetched_ids - open_ids),
    )
