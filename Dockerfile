# One image for every Python process of the project (workers, Beat, the relay, the CLI).
# Each Compose service sets its own command.

# Build stage: install the locked dependencies and the package into a virtual environment.
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
# Same path as in the runtime stage: the editable install records /app/src, so a bind mount
# over /app/src is what the package imports in development.
WORKDIR /app

# Dependencies first, so this layer is cached until the lockfile changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY LICENSE README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev \
    && python -m compileall -q src

# Runtime stage: the virtual environment and the source, nothing else.
FROM python:3.12-slim
# git is needed by the company list sync, which clones a public repository.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin radar \
    && mkdir -p /var/lib/job-radar/techmap \
    && chown radar /var/lib/job-radar/techmap
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY --from=build /app/src /app/src
USER radar
