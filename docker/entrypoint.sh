#!/bin/sh
# Runs before the main command of every container.
# Only the web container sets RUN_MIGRATIONS=1, so migrations run once.
set -e

if [ "$RUN_MIGRATIONS" = "1" ]; then
    python manage.py migrate --noinput
    python manage.py collectstatic --noinput
fi

exec "$@"
