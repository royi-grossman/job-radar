install:
	uv sync

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .
	uv run ruff check --fix .

type:
	uv run mypy src tests

test:
	uv run pytest

check: lint type test

.PHONY: install lint format type test check
