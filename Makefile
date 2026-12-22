# Settings come from .env (copy .env.example first). Values must not contain
# '#' or '$', which make reads as special.
ENV_FILE ?= .env
-include $(ENV_FILE)
export

COMPOSE = docker compose --env-file $(ENV_FILE)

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

# Start the stack, wait until it is healthy, then migrate and create the bucket and topics.
# Safe to run again: nothing changes the second time.
up:
	$(COMPOSE) up -d --wait
	$(MAKE) migrate init-storage init-events

# Stop the stack. Volumes (the data) are kept.
down:
	$(COMPOSE) --profile scheduler --profile obs down

migrate:
	uv run alembic upgrade head

init-storage:
	uv run python -m job_radar.rawstore.setup

# Create the Kafka topics (with .retry and .dlq). Safe to run again.
init-events:
	uv run python -m job_radar.events.topics

# Run the read-only MCP server on stdio (an AI client normally starts it from .mcp.json).
mcp:
	uv run --no-sync job-radar mcp

# Match postings to your CV with local embeddings (needs `uv sync --extra embed`; the first
# time run `uv run job-radar embed --download`). RADAR_CV_PATH names the CV file.
embed:
	uv run --extra embed job-radar embed

# A language model reads the postings the rules leave undecided (needs RADAR_LLM_BASE_URL and
# RADAR_LLM_MODEL, and RADAR_LLM_API_KEY for a hosted provider). Pass flags with ARGS=, for example
# make classify-llm ARGS="--limit 20" or ARGS="--export prompts.jsonl".
classify-llm:
	uv run job-radar classify-llm $(ARGS)

# Send the dead letters of a topic back to it: make redrive TOPIC=posting.discovered
redrive:
	uv run python -m job_radar.events.redrive $(TOPIC)

SCHEDULER_SERVICES = worker-greenhouse worker-comeet worker-lever worker-control beat relay classifier

# The scheduler: four Celery workers (one per hiring system, plus one for the timetable
# work), Beat and the relay, as containers in the `scheduler` profile. They need `make up`
# first (migrations, bucket, topics). Beat polls real job boards as soon as boards exist.
# Pick one service with S=, for example: make scheduler-logs S=worker-lever
scheduler-up:
	$(COMPOSE) --profile scheduler up -d --build

# Stops only the scheduler services; the infrastructure keeps running.
scheduler-down:
	$(COMPOSE) --profile scheduler stop $(SCHEDULER_SERVICES)
	$(COMPOSE) --profile scheduler rm -f $(SCHEDULER_SERVICES)

# Starts only the relay and the classifier (no Beat, no polling) and classifies the
# posting.discovered events already waiting in the outbox. Needs `make up` first.
classify-up:
	$(COMPOSE) --profile scheduler up -d --build relay classifier

classify-missing:
	uv run job-radar classify-missing

classify-down:
	$(COMPOSE) --profile scheduler stop relay classifier
	$(COMPOSE) --profile scheduler rm -f relay classifier

# After a code change under src/ (it is mounted into the containers, no rebuild).
scheduler-restart:
	$(COMPOSE) --profile scheduler restart $(or $(S),$(SCHEDULER_SERVICES))

scheduler-logs:
	$(COMPOSE) --profile scheduler logs -f --tail=100 $(or $(S),$(SCHEDULER_SERVICES))

# Metrics, traces and one dashboard: Prometheus, Jaeger and Grafana in the `obs` profile, off by
# default. The scheduler services send to them by container name. For a process on the host
# (the API, `job-radar poll`) set RADAR_OTLP_TRACES_ENDPOINT and RADAR_OTLP_METRICS_ENDPOINT
# as in .env.example. Grafana: http://127.0.0.1:3000, traces: http://127.0.0.1:16686
obs-up:
	$(COMPOSE) --profile obs up -d --wait prometheus jaeger grafana

# Stops only the three services; the metrics volume is kept.
obs-down:
	$(COMPOSE) --profile obs stop prometheus jaeger grafana
	$(COMPOSE) --profile obs rm -f prometheus jaeger grafana

# The HTTP API for the web UI, on localhost only. Needs `make up` first.
api:
	uv run uvicorn --factory job_radar.api.app:create_app --reload --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 2

# Rewrite openapi.json from the app; a test fails when the file is out of date.
openapi:
	uv run python -m job_radar.api.openapi > openapi.json

# The web app in web/ (needs Node; the version is in web/.nvmrc). `web` is the dev server on
# 127.0.0.1:5173, which forwards /api to `make api`.
web-install:
	cd web && npm ci

web:
	cd web && npm run dev

web-build:
	cd web && npm run build

web-check:
	cd web && npm run check

# A real browser drives the built app over a throwaway PostgreSQL (needs Docker; the first time run
# `cd web && npx playwright install chromium`, or set PLAYWRIGHT_CHANNEL=msedge to use Edge).
web-e2e:
	cd web && npm run build && npm run e2e

# Rewrite openapi.json and the web app's types from it.
types: openapi
	cd web && npm run gen

.PHONY: install lint format type test check up down migrate init-storage init-events redrive mcp embed classify-llm scheduler-up scheduler-down classify-up classify-down classify-missing obs-up obs-down scheduler-restart scheduler-logs api openapi web-install web web-build web-check web-e2e types
