#!/bin/sh
# AnyBot backend entrypoint: apply migrations (once Alembic is present), then start uvicorn.
set -e

if [ -f alembic.ini ]; then
  echo "Running database migrations (alembic upgrade head)..."
  alembic upgrade head
else
  echo "No alembic.ini found; skipping migrations."
fi

exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port 8000 \
  --proxy-headers \
  --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-*}" \
  --no-server-header \
  "$@"
