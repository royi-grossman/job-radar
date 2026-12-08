"""Read one techmap company file."""

import json
import logging
import re
from urllib.parse import urlsplit

from job_radar.companies.models import BoardRef, InvalidCompanyFile, TechmapCompany
from job_radar.feeds.api import Ats

log = logging.getLogger(__name__)

SIZES: frozenset[str] = frozenset({"xs", "s", "m", "l", "xl"})
_COMEET_ID = re.compile(r"^([^/\s]+)/([^/\s]+)$")
_WWW = "www."


def _text(value: object) -> str | None:
    """A non-blank string, stripped; anything else is None."""
    if isinstance(value, str) and (stripped := value.strip()):
        return stripped
    return None


def _domain(website: object) -> str | None:
    """Host of a website address: lower case, without ``www.``; None if it is not a host."""
    raw = _text(website)
    if raw is None:
        return None
    try:
        host = urlsplit(raw if "//" in raw else f"//{raw}").hostname
    except ValueError:
        return None
    if not host or "." not in host:
        return None
    host = host.lower()
    return host.removeprefix(_WWW) or None


def _token(company_number: str, data: dict[str, object], key: str) -> str | None:
    """A board id exactly as given; a present but non-string or empty id is ignored."""
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, str) and value.strip():
        return value
    log.warning("company %s: unusable %s %r ignored", company_number, key, value)
    return None


def _boards(company_number: str, data: dict[str, object]) -> tuple[BoardRef, ...]:
    boards: list[BoardRef] = []
    if (comeet := _token(company_number, data, "comeetId")) is not None:
        if match := _COMEET_ID.match(comeet):
            slug, uid = match.groups()
            boards.append(BoardRef(Ats.COMEET, comeet, {"slug": slug, "uid": uid}))
        else:
            log.warning("company %s: malformed comeetId %r ignored", company_number, comeet)
    if (token := _token(company_number, data, "greenhouseId")) is not None:
        boards.append(BoardRef(Ats.GREENHOUSE, token, {}))
    if (token := _token(company_number, data, "leverId")) is not None:
        boards.append(BoardRef(Ats.LEVER, token, {}))
    return tuple(boards)


def parse_company_file(company_number: str, raw: bytes) -> TechmapCompany:
    """Parse one ``companies/{company_number}.json``; raises ``InvalidCompanyFile``."""
    try:
        data = json.loads(raw)
    except ValueError as exc:  # includes bad UTF-8
        raise InvalidCompanyFile(f"company {company_number}: not valid JSON") from exc
    if not isinstance(data, dict):
        raise InvalidCompanyFile(f"company {company_number}: not a JSON object")
    name = _text(data.get("name"))
    if name is None:
        raise InvalidCompanyFile(f"company {company_number}: name is missing or empty")
    size = _text(data.get("size"))
    is_active = data.get("isActive")
    return TechmapCompany(
        company_number=company_number,
        name=name,
        category=_text(data.get("category")),
        size=size if size in SIZES else None,
        domain=_domain(data.get("website")),
        careers_url=_text(data.get("careersUrl")),
        is_active=is_active if isinstance(is_active, bool) else None,
        boards=_boards(company_number, data),
        payload=data,
    )
