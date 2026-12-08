#!/bin/sh
# Avvio del container: webhook (predefinito), job del controllo prezzi, oppure un comando qualsiasi.
#
# Il servizio web NON applica migrazioni: le esegue il deploy prima di dare il traffico alla revisione nuova
#   gcloud run jobs execute cardbot-poll --args=alembic,upgrade,head --wait
# e /health risponde 503 finché il database non è alla versione del codice.
set -e

case "${1:-web}" in
  web)
    exec uvicorn cardbot.app:app --host 0.0.0.0 --port "${PORT:-8080}" --proxy-headers --forwarded-allow-ips "*"
    ;;
  job)
    # Controllo notturno: se lo schema non è aggiornato si ferma qui (bloccante), senza lavorare su uno schema vecchio.
    shift
    alembic upgrade head
    exec python -m cardbot.jobs.poll "$@"
    ;;
  *)
    exec "$@"   # es. alembic upgrade head, alembic downgrade 0007, python -m cardbot.images ...
    ;;
esac
