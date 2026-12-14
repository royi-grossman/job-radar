#!/bin/bash
# Runs once on a fresh database volume, as the owner (POSTGRES_USER).
set -euo pipefail

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v core_password="$APP_CORE_PASSWORD" \
  -v api_password="$APP_API_PASSWORD" \
  -f /etc/radar/roles.sql
