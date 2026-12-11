"""The pure classifier files stay free of the database and the events module."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from job_radar.classify import consumer
from job_radar.classify.api import RULES_VERSION

CLASSIFY_DIR = Path(__file__).resolve().parents[3] / "src" / "job_radar" / "classify"
PURE_MODULES = (
    "api",
    "chain",
    "family",
    "matching",
    "models",
    "normalise",
    "profile",
    "rules",
    "sections",
    "seniority",
    "years",
)
FORBIDDEN = ("sqlalchemy", "job_radar.db", "job_radar.events")


def _imported_names(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _is_forbidden(name: str) -> bool:
    return any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN)


@pytest.mark.parametrize("module", PURE_MODULES)
def test_pure_file_does_not_import_the_database_or_events(module: str) -> None:
    path = CLASSIFY_DIR / f"{module}.py"
    bad = sorted(name for name in _imported_names(path) if _is_forbidden(name))
    assert bad == []


def test_importing_the_pure_modules_loads_no_database_code() -> None:
    code = (
        "import sys\n"
        + "".join(f"import job_radar.classify.{m}\n" for m in PURE_MODULES)
        + "loaded = [m for m in sys.modules if m == 'sqlalchemy' or m.startswith("
        "('sqlalchemy.', 'job_radar.db', 'job_radar.events'))]\n"
        "print(sorted(loaded))\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"


def test_every_rules_version_has_its_consumer_name() -> None:
    assert RULES_VERSION in consumer.RULES_CONSUMER
    assert consumer.RULES_CONSUMER[RULES_VERSION] == consumer.CONSUMER_NAME


def test_the_mapping_holds_today_s_pair() -> None:
    assert dict(consumer.RULES_CONSUMER) == {"rules-1": "classifier-v1"}


def test_no_two_rules_versions_share_a_consumer_name() -> None:
    names = list(consumer.RULES_CONSUMER.values())
    assert len(names) == len(set(names))
