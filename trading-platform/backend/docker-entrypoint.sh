#!/bin/sh
set -e
# Apply database migrations before starting (idempotent).
alembic upgrade head
# Single worker: the background scheduler and in-process event bus run inside this process.
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips="*"
