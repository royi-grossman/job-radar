"""Company logos from the local techmap clone, found once per process."""

import json
import logging
import os
from collections.abc import Mapping
from pathlib import Path
from threading import Lock, Thread
from types import MappingProxyType

log = logging.getLogger(__name__)

LOGO_DIR = "logos"
LOGO_SUFFIXES = frozenset({".webp", ".png", ".jpg", ".jpeg", ".gif", ".svg"})


def _logo_names(logos: Path) -> frozenset[str]:
    """The logo files directly inside ``logos`` (no folders, no odd extensions)."""
    try:
        with os.scandir(logos) as entries:
            return frozenset(
                entry.name
                for entry in entries
                if entry.is_file() and Path(entry.name).suffix.lower() in LOGO_SUFFIXES
            )
    except OSError:
        return frozenset()


def _logo_name(data: object, names: frozenset[str]) -> str | None:
    """The file name a company file's ``logoFile`` points at, if it is a file in ``logos``."""
    if not isinstance(data, dict):
        return None
    value = data.get("logoFile")
    if not isinstance(value, str):
        return None
    parts = value.split("/")
    if len(parts) != 2 or parts[0] != LOGO_DIR or parts[1] not in names:
        return None
    return parts[1]


def _read_index(root: Path) -> Mapping[str, str]:
    names = _logo_names(root / LOGO_DIR)
    if not names:
        return MappingProxyType({})
    found: dict[str, str] = {}
    try:
        entries = sorted(os.scandir(root / "companies"), key=lambda e: e.name)
    except OSError:
        return MappingProxyType({})
    for entry in entries:
        number, suffix = os.path.splitext(entry.name)
        if suffix != ".json" or not number.isdigit():
            continue
        try:
            with open(entry.path, "rb") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            log.warning("cannot read company file %s for its logo", entry.name)
            continue
        if (name := _logo_name(data, names)) is not None:
            found[number] = name
    return MappingProxyType(found)


class LogoIndex:
    """Which company numbers have a logo file in the techmap clone at ``root``.

    The company files are read once, on first use; the clone is not looked at again until the
    process restarts. Only files directly inside ``logos/`` count.
    """

    __slots__ = ("_index", "_lock", "root")

    def __init__(self, root: Path) -> None:
        self.root = root
        self._index: Mapping[str, str] | None = None
        self._lock = Lock()

    def _names(self) -> Mapping[str, str]:
        index = self._index
        if index is None:
            with self._lock:
                if self._index is None:
                    self._index = _read_index(self.root)
                index = self._index
        return index

    def warm(self) -> None:
        """Read the index now; a failure is logged and the index is read again on first use."""
        try:
            self._names()
        except Exception:
            log.exception("could not read the logo index of %s", self.root)

    def warm_in_background(self) -> Thread:
        """Start ``warm`` on a daemon thread, so the first request does not wait for it."""
        thread = Thread(target=self.warm, name="logo-index", daemon=True)
        thread.start()
        return thread

    def has(self, company_number: str | None) -> bool:
        return company_number is not None and company_number in self._names()

    def path(self, company_number: str | None) -> Path | None:
        """The logo file of a company, or None when it has none or the file left ``logos/``."""
        if company_number is None:
            return None
        name = self._names().get(company_number)
        if name is None:
            return None
        logos = (self.root / LOGO_DIR).resolve()
        file = (logos / name).resolve()
        if file.parent != logos or not file.is_file():
            return None
        return file
