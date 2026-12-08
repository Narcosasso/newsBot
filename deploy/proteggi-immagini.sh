#!/usr/bin/env bash
# Protegge dalla pulizia del registro le immagini della revisione attiva e di quella precedente, con i tag
# "attiva" e "precedente": la regola deploy/artifact-cleanup.json non cancella mai le versioni con questi tag.
# Il deploy (GitHub e gcp.sh) lo lancia dopo aver spostato il traffico; a mano serve una volta, prima di attivare
# la pulizia (./deploy/gcp.sh immagini), o dopo un ritorno indietro.
#
#   PROJECT_ID=cardbot-123456 ./deploy/proteggi-immagini.sh [REVISIONE-ATTIVA [REVISIONE-PRECEDENTE]]
#
# Senza argomenti: attiva = la revisione con più traffico, precedente = quella creata subito prima.
# Le immagini vecchie (fino al deploy #1 compreso) sono indici OCI con manifest figli (immagine amd64,
# attestazione): anche i figli ricevono un tag (attiva-1, attiva-2, …), altrimenti la pulizia li cancellerebbe e
# l'indice protetto resterebbe inutilizzabile.
set -euo pipefail

: "${PROJECT_ID:?Imposta PROJECT_ID, es. PROJECT_ID=cardbot-123456}"
REGION="${REGION:-europe-west1}"
SERVICE="${SERVICE:-cardbot}"
HOST="${REGION}-docker.pkg.dev"
MAX_CHILDREN=4   # tag dei figli che togliamo quando l'immagine nuova ne ha meno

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

# Manifest figli di un indice (nessuno per un'immagine singola), dall'API del registro.
children() {
  local ref="$1" digest="$2" token
  token="$(gcloud auth print-access-token)"
  curl -fsS -H "Authorization: Bearer ${token}" \
    -H "Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json" \
    "https://${HOST}/v2/${ref#"${HOST}"/}/manifests/${digest}" \
    | python3 -c 'import json, sys; [print(m["digest"]) for m in json.load(sys.stdin).get("manifests", [])]'
}

protect() {
  local role="$1" revision="$2" full ref digest kids n=0 child k
  full="$(gc run revisions describe "$revision" --region "$REGION" --format 'value(status.imageDigest)')"
  [ -n "$full" ] || { echo "Revisione $revision: immagine non trovata" >&2; return 1; }
  ref="${full%@*}"
  digest="${full#*@}"
  gc artifacts docker tags add "$full" "${ref}:${role}" >/dev/null
  kids="$(children "$ref" "$digest")"   # se il registro non risponde lo script si ferma: meglio che un indice a metà
  for child in $kids; do
    n=$((n + 1))
    gc artifacts docker tags add "${ref}@${child}" "${ref}:${role}-${n}" >/dev/null
  done
  for ((k = n + 1; k <= MAX_CHILDREN; k++)); do
    gc artifacts docker tags delete "${ref}:${role}-${k}" >/dev/null 2>&1 || true
  done
  echo "${role}: ${revision} → ${full}$([ "$n" -gt 0 ] && echo " (indice, ${n} figli)")"
}

protect attiva "$attiva"
if [ -n "$precedente" ]; then
  protect precedente "$precedente"
else
  echo "Nessuna revisione precedente: tag \"precedente\" non spostato." >&2
fi
