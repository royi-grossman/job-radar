"""Public surface of the poller module; other modules import only from here."""

from job_radar.poller.check import BoardCheck, CheckOutcome, check_board, check_pending_boards
from job_radar.poller.endpoints import fetch_board
from job_radar.poller.http import FetchResult, HttpSettings, PoliteClient
from job_radar.poller.poll import PollRunSummary, poll_boards

__all__ = [
    "BoardCheck",
    "CheckOutcome",
    "FetchResult",
    "HttpSettings",
    "PoliteClient",
    "PollRunSummary",
    "check_board",
    "check_pending_boards",
    "fetch_board",
    "poll_boards",
]
