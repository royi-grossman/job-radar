"""Local, git-ignored files the screens read: model insights and the outreach pipeline.

A missing file is an empty result; a file that does not parse is logged and also an empty result.
"""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Final

from pydantic import BaseModel, BeforeValidator, ConfigDict, ValidationError

from job_radar.api.schemas import ModelInsight, Stage

log = logging.getLogger(__name__)

INSIGHTS_FILE: Final = "insights.json"
PIPELINE_FILE: Final = "pipeline.json"
MAX_FILE_BYTES: Final = 8 * 1024 * 1024


def _text(value: object) -> object:
    """A number or text where text is expected becomes text; anything else is left to fail."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return value


def _aware(value: object) -> object:
    if isinstance(value, str):
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return value
        return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return value


class CardContact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role: str | None = None
    name: str | None = None


class CardFile(BaseModel):
    """One card of ``pipeline.json``; keys we do not show are ignored."""

    model_config = ConfigDict(extra="ignore")

    id: Annotated[str, BeforeValidator(_text)]
    stage: Stage
    posting_id: int
    contact: CardContact | None = None
    draft: str | None = None
    updated_at: Annotated[datetime | None, BeforeValidator(_aware)] = None
    note: str | None = None


class QuotaFile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    used: int = 0
    limit: int = 0


def _read(folder: Path, name: str) -> Any:
    """The parsed JSON of one file, or None when it is missing, too big or not JSON."""
    path = folder / name
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            log.warning("%s is larger than %d bytes; ignored", path, MAX_FILE_BYTES)
            return None
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as exc:
        log.warning("cannot read %s (%s); ignored", path, exc)
        return None


def read_insight(folder: Path, posting_id: int) -> ModelInsight | None:
    """The model assessment of one posting, from ``insights.json``."""
    data = _read(folder, INSIGHTS_FILE)
    if data is None:
        return None
    if not isinstance(data, dict):
        log.warning("%s is not an object keyed by posting id; ignored", INSIGHTS_FILE)
        return None
    entry = data.get(str(posting_id))
    if entry is None:
        return None
    try:
        return ModelInsight.model_validate(entry)
    except ValidationError:
        log.warning(
            "the entry of posting %s in %s is not usable; ignored", posting_id, INSIGHTS_FILE
        )
        return None


def read_pipeline(folder: Path) -> tuple[list[CardFile], QuotaFile]:
    """The cards (unusable ones dropped, in file order) and the quota of ``pipeline.json``."""
    data = _read(folder, PIPELINE_FILE)
    if data is None:
        return [], QuotaFile()
    if not isinstance(data, dict):
        log.warning("%s is not an object; ignored", PIPELINE_FILE)
        return [], QuotaFile()
    try:
        quota = QuotaFile.model_validate(data.get("quota") or {})
    except ValidationError:
        log.warning("the quota in %s is not usable; taken as empty", PIPELINE_FILE)
        quota = QuotaFile()
    raw_cards = data.get("cards")
    if not isinstance(raw_cards, list):
        if raw_cards is not None:
            log.warning("the cards in %s are not a list; ignored", PIPELINE_FILE)
        return [], quota
    cards: list[CardFile] = []
    seen: set[str] = set()
    for position, raw in enumerate(raw_cards):
        try:
            card = CardFile.model_validate(raw)
        except ValidationError:
            log.warning("card %d of %s is not usable; dropped", position, PIPELINE_FILE)
            continue
        if card.id in seen:
            log.warning(
                "card %d of %s repeats the id %s; dropped", position, PIPELINE_FILE, card.id
            )
            continue
        seen.add(card.id)
        cards.append(card)
    return cards, quota
