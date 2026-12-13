# Job radar

Finds relevant job postings from many sources.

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
| `make types` | Rewrites `openapi.json` and the web app's types from it |
| `make down` | Stops everything; the data volumes are kept |

Never run more than one Beat: a second one makes every task run twice.

## Development

`make check` runs the linter, the type checker and the tests.
