#!/bin/sh
set -e

echo "Waiting for PostgreSQL..."
until python - <<'PY'
import os
import sys

import psycopg

try:
    psycopg.connect(
        dbname=os.environ.get("POSTGRES_DB", "twick"),
        user=os.environ.get("POSTGRES_USER", "twick_user"),
        password=os.environ.get("POSTGRES_PASSWORD", "twick_password"),
        host=os.environ.get("POSTGRES_HOST", "db"),
        port=os.environ.get("POSTGRES_PORT", "5432"),
        connect_timeout=3,
    ).close()
except Exception:
    sys.exit(1)
PY
do
    echo "Database unavailable - retrying in 2s..."
    sleep 2
done

echo "Applying migrations..."
python manage.py migrate --noinput

# Idempotent demo fixture so a fresh database always has content.
if [ "${SEED_DEMO_DATA:-1}" = "1" ]; then
    echo "Loading demo data..."
    python manage.py seed_demo_data
fi

echo "Collecting static files..."
python manage.py collectstatic --noinput

echo "Starting gunicorn..."
exec gunicorn --bind 0.0.0.0:8000 --workers 3 --access-logfile - twick.wsgi:application
