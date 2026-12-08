"""The matcher module is pure: only the standard library, rapidfuzz and itself."""

import ast
import sys
from pathlib import Path

RESOLVE = Path(__file__).resolve().parents[3] / "src" / "job_radar" / "resolve"


def _imported_modules(path: Path) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.append(node.module)
    return modules


def test_resolve_imports_only_stdlib_rapidfuzz_and_itself() -> None:
    files = sorted(RESOLVE.rglob("*.py"))
    assert files
    for path in files:
        for module in _imported_modules(path):
            top = module.split(".")[0]
            allowed = (
                top in sys.stdlib_module_names
                or top == "rapidfuzz"
                or module == "job_radar.resolve"
                or module.startswith("job_radar.resolve.")
            )
            assert allowed, f"{path.name} imports {module}"
