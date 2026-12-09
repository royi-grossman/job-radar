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
	$(COMPOSE) down

migrate:
	uv run alembic upgrade head

init-storage:
	uv run python -m job_radar.rawstore.setup

# Create the Kafka topics (with .retry and .dlq). Safe to run again.
init-events:
	uv run python -m job_radar.events.topics

# Send the dead letters of a topic back to it: make redrive TOPIC=posting.discovered
redrive:
	uv run python -m job_radar.events.redrive $(TOPIC)

# Run the relay until interrupted: publishes the outbox to Kafka.
relay:
	uv run python -m job_radar.events.relay

# Celery workers, one per hiring system, each with a single process, plus one for the
# timetable work. Start each in its own terminal; they need `make up` first.
# Celery's default prefork pool does not run on Windows: use POOL=solo there (the task time
# limit and the worker shutdown hooks then do not apply).
POOL ?= prefork
worker-greenhouse:
	uv run celery -A job_radar.scheduler.app worker -P $(POOL) -Q poll.greenhouse -c 1 -n greenhouse@%h

worker-comeet:
	uv run celery -A job_radar.scheduler.app worker -P $(POOL) -Q poll.comeet -c 1 -n comeet@%h

worker-lever:
	uv run celery -A job_radar.scheduler.app worker -P $(POOL) -Q poll.lever -c 1 -n lever@%h

worker-control:
	uv run celery -A job_radar.scheduler.app worker -P $(POOL) -Q control -c 1 -n control@%h

# The timetable. Run exactly ONE beat: a second one makes every task run twice.
beat:
	uv run celery -A job_radar.scheduler.app beat

.PHONY: install lint format type test check up down migrate init-storage init-events redrive relay worker-greenhouse worker-comeet worker-lever worker-control beat
