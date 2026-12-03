#!/bin/sh
set -e

# After a reboot or a Docker Desktop restart, Docker starts the containers on its
# own and ignores depends_on, so "db" may not resolve yet. Wait up to a minute
# instead of crashing on migrate (which Sentry reports as an error).
# shortcut: checks the port is open, not that Postgres accepts queries yet; switch
# to a real connection if "the database system is starting up" errors show up.
python - <<'PY'
import os, socket, sys, time
host, port = os.environ.get("POSTGRES_HOST", "db"), int(os.environ.get("POSTGRES_PORT", "5432"))
for _ in range(30):
    try:
        socket.create_connection((host, port), timeout=2).close()
        sys.exit(0)
    except OSError:  # name not resolvable yet, or port not open
        time.sleep(2)
sys.exit(f"Database {host}:{port} not reachable after 60 s")
PY

python manage.py migrate --noinput
python manage.py collectstatic --noinput

exec gunicorn main.wsgi:application --bind 0.0.0.0:8000 --workers 3 --worker-class gthread --threads 2
