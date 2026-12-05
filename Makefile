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

# Start the stack, wait until it is healthy, then migrate and create the bucket.
# Safe to run again: nothing changes the second time.
up:
	$(COMPOSE) up -d --wait
	$(MAKE) migrate init-storage

# Stop the stack. Volumes (the data) are kept.
down:
	$(COMPOSE) down

migrate:
	uv run alembic upgrade head

init-storage:
	uv run python -m job_radar.rawstore.setup

.PHONY: install lint format type test check up down migrate init-storage replay-classifier

# [Seaglass] Replay `classifier`: reset consumer-group offset to earliest on
# posting.discovered, then re-run classifier. Reset Kafka offset AND re-apply:
# `handle_event(..., bypass_idempotency=True)` (spec-pinned `bypass_idempotency`;
# processed_event insert stays ON CONFLICT DO NOTHING; old verdicts kept as
# history). Requires kafka-consumer-groups on PATH + a running Kafka.
# Env overrides: RADAR_KAFKA_BOOTSTRAP_SERVERS, CLASSIFIER_CONSUMER_GROUP.
RADAR_KAFKA_BOOTSTRAP_SERVERS ?= localhost:9092
CLASSIFIER_CONSUMER_GROUP ?= classifier
CLASSIFIER_TOPIC ?= posting.discovered

replay-classifier:
	# Stop the classifier worker first so offsets are not committed concurrently.
	kafka-consumer-groups \
	  --bootstrap-server $(RADAR_KAFKA_BOOTSTRAP_SERVERS) \
	  --group $(CLASSIFIER_CONSUMER_GROUP) \
	  --topic $(CLASSIFIER_TOPIC) \
	  --reset-offsets --to-earliest --execute
	# Restart classifier; handle_event(..., bypass_idempotency=True) re-processes
	# already-processed events while processed_event insert stays ON CONFLICT DO NOTHING.
	@echo "Reset $(CLASSIFIER_CONSUMER_GROUP) offset to earliest on $(CLASSIFIER_TOPIC); restart classifier with bypass_idempotency=True"
