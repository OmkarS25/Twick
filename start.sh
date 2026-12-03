#!/bin/bash

set -e

echo "Starting Django application..."

# Wait for PostgreSQL to be ready
echo "Waiting for database to be ready..."
until python - <<'EOF'
import os, sys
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
sys.exit(0)
EOF
do
  echo "Database unavailable - sleeping 2s..."
  sleep 2
done
echo "Database is ready!"

# Run migrations
echo "Running database migrations..."
python manage.py migrate --noinput

# Load the committed demo fixture (idempotent) so a fresh/ephemeral database
# always shows the showcase data. Set SEED_DEMO_DATA=0 to disable.
if [ "${SEED_DEMO_DATA:-1}" = "1" ]; then
  echo "Loading demo data..."
  python manage.py seed_demo_data
fi

# Collect static files (in case of changes)
echo "Collecting static files..."
python manage.py collectstatic --noinput

# Create superuser if it doesn't exist (optional)
# python manage.py shell -c "from django.contrib.auth import get_user_model; User = get_user_model(); User.objects.filter(username='admin').exists() or User.objects.create_superuser('admin', 'admin@example.com', 'admin')"

# Start the Django development server
echo "Starting Django server..."
python manage.py runserver 0.0.0.0:8000
