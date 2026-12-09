#!/usr/bin/env bash
# Account per la notifica «deploy da approvare», una volta sola. Da lanciare in Cloud Shell DOPO deploy/github-wif.sh
# (usa lo stesso pool di Workload Identity Federation):
#
#   PROJECT_ID=cardbot-514522 GITHUB_REPO_ID=1222941256 ./deploy/notificatore.sh
#
# Il job «riepilogo» del workflow Deploy gira PRIMA della tua approvazione, quindi non usa l'account del deploy:
# usa questo, che può solo avviare il job cardbot-poll con argomenti diversi (Cloud Run Jobs Executor With
# Overrides, solo su quel job). Non può cambiare immagini, servizio, job o permessi.
# ATTENZIONE, rischio da accettare consapevolmente: "argomenti diversi" vuol dire qualunque comando, eseguito
# dall'immagine già in produzione con l'account cardbot-runtime (database e segreti dell'app). Lo può usare
# qualunque job di GitHub Actions su main del repository: quindi solo codice già entrato in main, cioè rivisto
# e mergiato. Se non ti va, non lanciare questo script: avrai solo la notifica di GitHub per l'approvazione.
# Alla fine stampa la variabile GCP_NOTIFY_SA da impostare su GitHub. Finché non la imposti, la notifica prima
# dell'approvazione viene saltata (il deploy funziona lo stesso).
# Si può rilanciare: ciò che esiste già viene lasciato com'è.
set -euo pipefail

: "${PROJECT_ID:?Imposta PROJECT_ID, es. PROJECT_ID=cardbot-514522}"
: "${GITHUB_REPO_ID:?Imposta GITHUB_REPO_ID: ID numerico del repository, es. 1222941256}"
case "$GITHUB_REPO_ID" in
  ''|*[!0-9]*) echo "GITHUB_REPO_ID deve essere un numero" >&2; exit 1 ;;
esac
REGION="${REGION:-europe-west1}"
JOB="${JOB:-cardbot-poll}"
POOL="github"
NOTIFIER="cardbot-notifier@${PROJECT_ID}.iam.gserviceaccount.com"

gc() { gcloud --project "$PROJECT_ID" "$@"; }

NUMBER="$(gc projects describe "$PROJECT_ID" --format 'value(projectNumber)')"

gc iam service-accounts describe "$NOTIFIER" >/dev/null 2>&1 \
  || gc iam service-accounts create cardbot-notifier --display-name "Notifica del deploy da GitHub Actions"

# Solo i token di GitHub di questo repository (e del branch main: condizione del provider in github-wif.sh).
POOL_ID="projects/${NUMBER}/locations/global/workloadIdentityPools/${POOL}"
gc iam service-accounts add-iam-policy-binding "$NOTIFIER" --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/${POOL_ID}/attribute.repository_id/${GITHUB_REPO_ID}" >/dev/null

gc run jobs add-iam-policy-binding "$JOB" --region "$REGION" \
  --member "serviceAccount:${NOTIFIER}" --role roles/run.jobsExecutorWithOverrides >/dev/null

echo
echo "Fatto. Su GitHub (Settings > Secrets and variables > Actions > Variables) aggiungi:"
echo "  GCP_NOTIFY_SA = ${NOTIFIER}"
