#!/usr/bin/env bash
# Protegge dalla pulizia del registro le immagini della revisione attiva e di quella precedente, con i tag
# "attiva" e "precedente": la regola deploy/artifact-cleanup.json non cancella mai le versioni con questi tag.
# Il deploy (GitHub e gcp.sh) lo lancia dopo aver spostato il traffico; a mano serve prima di attivare la pulizia
# (README, «Immagini nel registro e pulizia») o se il passo dei tag di un deploy è fallito.
#
#   PROJECT_ID=cardbot-123456 ./deploy/proteggi-immagini.sh [REVISIONE-ATTIVA [REVISIONE-PRECEDENTE]]
#
# Senza argomenti: attiva = la revisione con più traffico, precedente = quella creata subito prima.
# Il tag va sul digest che Cloud Run ha registrato per la revisione (status.imageDigest): è il manifest
# dell'immagine che la revisione esegue, anche per le immagini vecchie pubblicate come indice OCI (Cloud Run
# registra il digest della piattaforma amd64, non quello dell'indice).
set -euo pipefail

: "${PROJECT_ID:?Imposta PROJECT_ID, es. PROJECT_ID=cardbot-123456}"
REGION="${REGION:-europe-west1}"
SERVICE="${SERVICE:-cardbot}"

gc() { gcloud --project "$PROJECT_ID" --quiet "$@"; }

attiva="${1:-}"
precedente="${2:-}"
if [ -z "$attiva" ]; then
  attiva="$(gc run services describe "$SERVICE" --region "$REGION" --format json | python3 -c '
import json, sys
traffic = json.load(sys.stdin)["status"]["traffic"]
print(max(traffic, key=lambda t: t.get("percent", 0))["revisionName"])')"
fi
if [ -z "$precedente" ] && [ "$#" -lt 2 ]; then
  precedente="$(gc run revisions list --service "$SERVICE" --region "$REGION" \
    --sort-by '~metadata.creationTimestamp' --format 'value(metadata.name)' | sed -n "/^${attiva}\$/{n;p;q;}")"
fi

protect() {
  local role="$1" revision="$2" full
  full="$(gc run revisions describe "$revision" --region "$REGION" --format 'value(status.imageDigest)')"
  [ -n "$full" ] || { echo "Revisione $revision: immagine non trovata" >&2; return 1; }
  gc artifacts docker tags add "$full" "${full%@*}:${role}" >/dev/null
  echo "${role}: ${revision} → ${full}"
}

protect attiva "$attiva"
if [ -n "$precedente" ]; then
  protect precedente "$precedente"
else
  echo "Nessuna revisione precedente: tag \"precedente\" non spostato." >&2
fi
