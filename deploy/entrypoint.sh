#!/bin/sh
# Avvio del container: applica le migrazioni del database, poi avvia il webhook o il job.
set -e

case "${1:-web}" in
  web)
    # Le migrazioni girano mentre il server parte: aprendo l'app dopo una pausa non si aspetta anche
    # il loro avvio (Python + risveglio del database). Se ce n'è una nuova, si applica in pochi secondi.
    (alembic upgrade head || echo "ATTENZIONE: migrazioni del database non applicate" >&2) &
    exec uvicorn cardbot.app:app --host 0.0.0.0 --port "${PORT:-8080}" --proxy-headers --forwarded-allow-ips "*"
    ;;
  job)
    shift
    alembic upgrade head
    exec python -m cardbot.jobs.poll "$@"
    ;;
  *)
    alembic upgrade head
    exec "$@"
    ;;
esac
