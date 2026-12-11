#!/bin/sh
# Container startup script, shared by the web and worker services.
# web    (RUN_MIGRATIONS=1): prepares the database, then starts Gunicorn.
# worker (RUN_MIGRATIONS=0): skips straight to its command (python manage.py run_worker).
set -e

if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
    echo "==> Applying database migrations..."
    python manage.py migrate --noinput

    echo "==> Creating default folders..."
    python manage.py seed_categories

    # Optional: create an admin account for /admin/ if the variables are set in .env
    if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
        echo "==> Ensuring admin user '$DJANGO_SUPERUSER_USERNAME' exists..."
        python manage.py createsuperuser --noinput 2>/dev/null || echo "    (admin user already exists)"
    fi
fi

echo "==> Starting: $*"
exec "$@"
