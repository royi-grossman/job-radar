# Job Radar

**Israel's tech job market, on one live screen.**

Tracks 7,950 companies, understands job posts in Hebrew and English, and explains why each role
ranks where it does. Event-driven, built with Python, FastAPI, Kafka, Celery, PostgreSQL, React and
TypeScript.

[![CI](https://github.com/royi-grossman/job-radar/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/royi-grossman/job-radar/actions/workflows/ci.yml)
[![Kubernetes](https://github.com/royi-grossman/job-radar/actions/workflows/k8s.yml/badge.svg?branch=main)](https://github.com/royi-grossman/job-radar/actions/workflows/k8s.yml)

![Dashboard with live counts, hiring charts and the feed of new roles]

https://github.com/user-attachments/assets/d5c2b719-08eb-4e8d-aa7e-445860c9a8ee



## What it does

- **Finds roles at the source.** Polls company hiring boards on Greenhouse, Comeet and Lever
  directly, politely and on a schedule.
- **Reads the post, not just the title.** Extracts role family, seniority and required years from
  Hebrew and English text.
- **Asks a language model only when it has to.** Fast rules decide most posts; a model reads the
  rest with `make classify-llm`, and every quote it gives is checked against the post before it
  counts. Works with any OpenAI-compatible provider and your own key.
- **Explains every score.** Each role shows the factors behind its rank and the evidence in the text.
- **Matches your CV, locally.** A small multilingual model runs on your own machine and scores how
  close each role is to your CV; the CV never leaves it.
- **Updates live.** New roles appear on the dashboard without a refresh.
- **Answers questions from an AI assistant.** An MCP server lets Claude and other clients search
  the same data.

<p align="center">
  <img src=".github/assets/posting.png" width="640" alt="A software role with its verdict, CV match, evidence and score">
</p>

## Architecture

```mermaid
flowchart TB
    boards["Hiring boards<br/>Greenhouse · Comeet · Lever"] --> workers["Celery workers<br/>scheduled by Beat, queued in Redis"]
    workers -- "raw responses" --> s3[("S3 storage")]
    workers -- "postings + events" --> pg[("PostgreSQL")]
    pg -- "outbox relay" --> kafka{{"Kafka"}}
    kafka --> classifier["Classifier<br/>Hebrew + English"]
    classifier -- "role, seniority, years" --> pg
    pg <-- "undecided posts" --> llm["LLM classifier<br/>quotes checked"]
    pg --> api["FastAPI"]
    pg --> mcp["MCP server"]
    kafka -- "live updates" --> api
    api --> web["React app"]
    mcp --> ai["AI assistants"]
```

- **No lost events.** A posting and its event are saved in one PostgreSQL transaction (the outbox
  pattern), then a relay publishes to Kafka.
- **Safe to retry.** Consumers record what they handled, so a repeated event has no second effect.
  Failures go to retry topics, then to a dead-letter topic.
- **One trace from end to end.** OpenTelemetry context travels through the outbox and the Kafka
  headers, so Jaeger shows a posting's whole path from poll to classification.
- **Proven on Kubernetes.** CI installs the Helm chart on a real cluster, sends a posting through
  the pipeline, deletes the classifier and checks that the next posting still gets through.
- **Tested against the real thing.** Over 4,000 automated tests, with PostgreSQL and S3 storage
  running in containers.

## Stack

| | |
|---|---|
| **Backend** | ![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white) ![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-D71F00?style=flat-square&logo=sqlalchemy&logoColor=white) ![Celery](https://img.shields.io/badge/Celery-37814A?style=flat-square&logo=celery&logoColor=white) ![MCP](https://img.shields.io/badge/MCP-000000?style=flat-square&logo=modelcontextprotocol&logoColor=white) |
| **Data and events** | ![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white) ![Apache Kafka](https://img.shields.io/badge/Apache%20Kafka-231F20?style=flat-square&logo=apachekafka&logoColor=white) ![pgvector](https://img.shields.io/badge/pgvector-336791?style=flat-square&logo=postgresql&logoColor=white) ![ONNX Runtime](https://img.shields.io/badge/ONNX%20Runtime-005CED?style=flat-square&logo=onnx&logoColor=white) ![Redis](https://img.shields.io/badge/Redis-FF4438?style=flat-square&logo=redis&logoColor=white) ![S3 storage](https://img.shields.io/badge/S3%20storage-569A31?style=flat-square&logo=files&logoColor=white) |
| **Frontend** | ![React](https://img.shields.io/badge/React-20232A?style=flat-square&logo=react&logoColor=61DAFB) ![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white) ![Tailwind CSS](https://img.shields.io/badge/Tailwind%20CSS-06B6D4?style=flat-square&logo=tailwindcss&logoColor=white) ![TanStack](https://img.shields.io/badge/TanStack-FF4154?style=flat-square&logo=tanstack&logoColor=white) ![Vite](https://img.shields.io/badge/Vite-646CFF?style=flat-square&logo=vite&logoColor=white) |
| **Observability** | ![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-425CC7?style=flat-square&logo=opentelemetry&logoColor=white) ![Prometheus](https://img.shields.io/badge/Prometheus-E6522C?style=flat-square&logo=prometheus&logoColor=white) ![Grafana](https://img.shields.io/badge/Grafana-F46800?style=flat-square&logo=grafana&logoColor=white) ![Jaeger](https://img.shields.io/badge/Jaeger-66CFE3?style=flat-square&logo=jaeger&logoColor=white) |
| **Platform** | ![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white) ![Kubernetes](https://img.shields.io/badge/Kubernetes-326CE5?style=flat-square&logo=kubernetes&logoColor=white) ![Helm](https://img.shields.io/badge/Helm-0F1689?style=flat-square&logo=helm&logoColor=white) ![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-2088FF?style=flat-square&logo=githubactions&logoColor=white) |
| **Quality** | ![Pytest](https://img.shields.io/badge/Pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white) ![Vitest](https://img.shields.io/badge/Vitest-6E9F18?style=flat-square&logo=vitest&logoColor=white) ![Playwright](https://img.shields.io/badge/Playwright-2EAD33?style=flat-square&logo=playwright&logoColor=white) ![Ruff](https://img.shields.io/badge/Ruff-D7FF64?style=flat-square&logo=ruff&logoColor=black) ![mypy strict](https://img.shields.io/badge/mypy%20strict-2A6DB2?style=flat-square&logo=python&logoColor=white) |

Company data: [techmap](https://github.com/mluggy/techmap) (ODbL).

## Run it locally

Everything runs in containers; you need Docker and Git, plus `uv` for the host commands.

1. Copy `.env.example` to `.env` and change the passwords.
2. `make up` starts the infrastructure (Postgres, S3, Kafka, Redis), runs the migrations and
   creates the bucket and the Kafka topics. Run it before anything else.
3. `make scheduler-up` builds the image and starts the scheduler: one Celery worker per hiring
   system (greenhouse, comeet, lever), a worker for the timetable work, Beat, the relay and the classifier.
   Once boards are in the database, Beat polls the real job boards.

The source in `src/` is mounted into the containers, so after a code change run
`make scheduler-restart`; a rebuild is only needed when the dependencies change.

| Command | What it does |
|---|---|
| `make classify-up` | Starts only the relay and the classifier, which stores facts for the `posting.discovered` events already waiting (no polling) |
| `make classify-missing` | Queues the open postings that were never classified, such as roles abroad stored by an older version; the relay and the classifier must be running |
| `make classify-down` | Stops the relay and the classifier |
| `make scheduler-logs` | Follows the logs of the scheduler services; pick one with `S=worker-lever` |
| `make scheduler-restart` | Restarts the scheduler services (optionally one, `S=beat`) |
| `make scheduler-down` | Stops the scheduler services and leaves the infrastructure running |
| `make api` | Runs the HTTP API on `127.0.0.1:8000` with reload (needs `make up` first) |
| `make openapi` | Rewrites `openapi.json`, the API schema the web UI generates its types from |
| `make web-install` | Installs the web app's dependencies (needs Node, version in `web/.nvmrc`) |
| `make web` | Runs the web app's dev server on `127.0.0.1:5173` (needs `make api`) |
| `make web-build` | Builds the web app, which `make api` then serves on `127.0.0.1:8000` |
| `make web-check` | Checks the generated types, type-checks, lints, tests and builds the web app |
| `make web-e2e` | Builds the web app and drives it in a real browser, served by the API over a throwaway PostgreSQL (needs Docker) |
| `make types` | Rewrites `openapi.json` and the web app's types from it |
| `make embed` | Embeds your CV (`RADAR_CV_PATH` in `.env`) and the open roles with a local model, so the score shows a CV match; `uv sync --extra embed` and `job-radar embed --download` come first |
| `make classify-llm` | Asks a language model about the open roles in Israel the rules left undecided; set `RADAR_LLM_BASE_URL`, `RADAR_LLM_MODEL` and `RADAR_LLM_API_KEY` in `.env` first |
| `make mcp` | Runs the MCP server over stdio |
| `make obs-up` | Starts Prometheus, Jaeger and Grafana (`127.0.0.1:3000`) |
| `make obs-down` | Stops them |
| `make down` | Stops everything; the data volumes are kept |

Never run more than one Beat: a second one makes every task run twice.

## Development

`make check` runs the linter, the type checker and the tests.
