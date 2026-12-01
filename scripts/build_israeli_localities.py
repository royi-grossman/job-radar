"""Build ``src/job_radar/feeds/israeli_localities.txt`` from the official localities list.

Source: the Population and Immigration Authority's "רשימת ישובים בישראל" on data.gov.il
(resource 8f714b6f-c35c-4b40-a0e7-547b675eee0e). Fetch the input once, by hand:

    curl -o localities.json \
      "https://data.gov.il/api/3/action/datastore_search?resource_id=8f714b6f-c35c-4b40-a0e7-547b675eee0e&limit=5000"

Then run (from the repository root, so that ``job_radar`` is importable):

    uv run python scripts/build_israeli_localities.py localities.json \
        --data-date 2026-11-08 --fetched 2026-12-01

The output has ``#`` header lines, then one normalised name per line, sorted and unique:
the Hebrew and English names, plus the form with each hyphen replaced by a space and the
common modern spellings of a few leading words (Qiryat -> Kiryat/Kiriat, Bet -> Beit,
Kefar -> Kfar, Hebrew קרית -> קריית), because the official English uses an older scheme.
Names are normalised with the same function ``israel.py`` uses to look places up.
The raw JSON is not committed.
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from job_radar.feeds.israel import normalise_place

API_URL = "https://data.gov.il/api/3/action/datastore_search"
OUTPUT = Path(__file__).resolve().parents[1] / "src/job_radar/feeds/israeli_localities.txt"


# Leading words that the official list spells differently from everyday usage.
_PREFIX_VARIANTS = (
    ("qiryat ", ("kiryat ", "kiriat ")),
    ("bet ", ("beit ",)),
    ("kefar ", ("kfar ",)),
    ("קרית ", ("קריית ",)),
)


def _variants(name: str) -> set[str]:
    out = {name}
    for prefix, replacements in _PREFIX_VARIANTS:
        if name.startswith(prefix):
            out.update(replacement + name[len(prefix) :] for replacement in replacements)
    return out


def build_names(records: list[Any]) -> list[str]:
    """Sorted unique normalised names (Hebrew, English, and the hyphen-free forms)."""
    names: set[str] = set()
    for record in records:
        for field in ("city_name_he", "city_name_en"):
            raw = record.get(field)
            if not isinstance(raw, str):
                continue
            name = normalise_place(raw)
            if not name:
                continue
            names |= _variants(name)
            if "-" in name:
                names |= _variants(normalise_place(name.replace("-", " ")))
    return sorted(names)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("input", type=Path, help="datastore_search JSON response")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--data-date", default="unknown", help="date the dataset was updated")
    parser.add_argument("--fetched", default=date.today().isoformat(), help="date of the download")
    args = parser.parse_args()

    result = json.loads(args.input.read_text(encoding="utf-8"))["result"]
    names = build_names(result["records"])
    resource_id = result["resource_id"]
    header = (
        "# Israeli localities, normalised (casefolded; Hebrew and English; hyphen forms added).",
        "# Source: Population and Immigration Authority, list of localities, data.gov.il.",
        f"# Resource id: {resource_id}",
        f"# API URL: {API_URL}?resource_id={resource_id}&limit=5000",
        f"# Data date: {args.data_date}",
        f"# Fetched: {args.fetched}",
        "# Built by scripts/build_israeli_localities.py; do not edit by hand.",
    )
    args.output.write_text("\n".join((*header, *names)) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {len(names)} names to {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
