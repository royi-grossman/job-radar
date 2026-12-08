"""The company module reaches other modules only through their ``api`` modules."""

import ast
from pathlib import Path

COMPANIES = Path(__file__).resolve().parents[3] / "src" / "job_radar" / "companies"


def _imported_modules(path: Path) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.append(node.module)
    return modules


def test_companies_imports_only_api_modules_of_other_packages() -> None:
    files = sorted(COMPANIES.rglob("*.py"))
    assert files
    for path in files:
        for module in _imported_modules(path):
            parts = module.split(".")
            if parts[0] != "job_radar" or len(parts) < 3:
                continue
            package, submodule = parts[1], parts[2]
            allowed = package in {"companies", "db"} or submodule == "api"
            assert allowed, f"{path.name} imports {module}"
            assert package != "postings" or submodule == "api"
