"""Opaque list cursors: URL-safe base64 of JSON holding the last row's sort value and id."""

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Final

__all__ = ["Cursor", "CursorError", "decode", "encode"]

MAX_LENGTH: Final = 1000
_SORTS: Final = frozenset({"score", "date", "company", "name", "roles"})
_ORDERS: Final = frozenset({"asc", "desc"})


class CursorError(ValueError):
    """The cursor is malformed, tampered with, or belongs to another list."""


@dataclass(slots=True, frozen=True)
class Cursor:
    """Where a list stopped: the sort, its direction, the last row's sort value and id.

    ``as_of`` pins the moment scores were computed, so later pages use the same one.
    """

    sort: str
    order: str
    value: Decimal | str | datetime
    id: int
    as_of: datetime | None = None


def encode(cursor: Cursor) -> str:
    value = cursor.value.isoformat() if isinstance(cursor.value, datetime) else str(cursor.value)
    body = {
        "sort": cursor.sort,
        "order": cursor.order,
        "value": value,
        "id": cursor.id,
        "as_of": None if cursor.as_of is None else cursor.as_of.isoformat(),
    }
    raw = json.dumps(body, separators=(",", ":"), allow_nan=False).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _aware(value: object) -> datetime:
    if not isinstance(value, str):
        raise CursorError("bad time in cursor")
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise CursorError("bad time in cursor") from None
    if moment.utcoffset() is None:
        raise CursorError("bad time in cursor")
    return moment


def _storable(text: str) -> bool:
    """Whether Postgres can take this text: no NUL and no half of a surrogate pair."""
    return "\x00" not in text and not any("\ud800" <= char <= "\udfff" for char in text)


def decode(token: str, *, sort: str, order: str) -> Cursor:
    """Read a cursor for the list with this sort and order; anything else raises ``CursorError``."""
    if not token or len(token) > MAX_LENGTH:
        raise CursorError("bad cursor")
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        body = json.loads(raw)
    except (binascii.Error, ValueError):  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        raise CursorError("bad cursor") from None
    if not isinstance(body, dict):
        raise CursorError("bad cursor")
    found_sort, found_order = body.get("sort"), body.get("order")
    if not isinstance(found_sort, str) or not isinstance(found_order, str):
        raise CursorError("bad cursor")
    if found_sort not in _SORTS or found_order not in _ORDERS:
        raise CursorError("bad cursor")
    if found_sort != sort or found_order != order:
        raise CursorError("the cursor belongs to a list sorted another way")
    posting_id = body.get("id")
    if isinstance(posting_id, bool) or not isinstance(posting_id, int):
        raise CursorError("bad cursor")
    if not 0 <= posting_id < 2**63:
        raise CursorError("bad cursor")
    value = body.get("value")
    if sort == "score":
        if not isinstance(value, str) or len(value) > 30:
            raise CursorError("bad cursor")
        try:
            value = Decimal(value)
        except InvalidOperation:
            raise CursorError("bad cursor") from None
        if not value.is_finite() or abs(value) > 10**9:
            raise CursorError("bad cursor")
    elif sort == "date":
        value = _aware(value)
    elif not isinstance(value, str) or not _storable(value):
        raise CursorError("bad cursor")
    as_of = None if body.get("as_of") is None else _aware(body["as_of"])
    return Cursor(sort, order, value, posting_id, as_of)
