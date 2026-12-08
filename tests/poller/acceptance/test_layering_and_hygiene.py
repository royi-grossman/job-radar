"""The poller reaches other modules only through their public surface; no stray references."""

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "job_radar"
POLLER = SRC / "poller"
# sqlalchemy is allowed: the board check and the poll take sessions and run queries.
ALLOWED_THIRD_PARTY = {"httpx", "sqlalchemy"}
ALLOWED_WHOLE_PACKAGES = {"db", "settings", "poller"}

# Patterns are built in pieces so this file does not match its own scan.
FORBIDDEN = [
    re.compile(r"\bD-" + r"\d{2,3}\b"),
    re.compile(r"\bADR " + r"\d"),
    re.compile(r"docs" + r"/"),
    re.compile(r"\b[Tt]ask " + r"\d"),
    re.compile(r"\b[Pp]art " + r"\d"),
    re.compile(r"acceptance criterion"),
    re.compile(r"\btest_ac\d"),
]


def _imports(path: Path) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.append(node.module)
    return modules


def test_poller_imports_only_standard_library_httpx_and_other_api_modules() -> None:
    files = sorted(POLLER.rglob("*.py"))
    assert files
    for path in files:
        for module in _imports(path):
            top = module.split(".")[0]
            if top in sys.stdlib_module_names or top in ALLOWED_THIRD_PARTY:
                continue
            assert top == "job_radar", f"{path.name} imports {module}"
            parts = module.split(".")
            if len(parts) == 1:
                continue
            package = parts[1]
            if package in ALLOWED_WHOLE_PACKAGES:
                continue
            assert len(parts) >= 3 and parts[2] == "api", f"{path.name} imports {module}"


def test_sources_and_tests_do_not_point_at_local_notes() -> None:
    this_file = Path(__file__).resolve()
    files = [
        *SRC.joinpath("poller").rglob("*.py"),
        SRC / "cli.py",
        SRC / "__main__.py",
        *(p for p in (ROOT / "tests" / "poller").rglob("*.py") if p.resolve() != this_file),
    ]
    for path in files:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in FORBIDDEN:
            match = pattern.search(text)
            assert match is None, f"{path.name}: {match.group(0) if match else ''}"
