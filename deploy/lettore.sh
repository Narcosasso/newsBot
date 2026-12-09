#!/usr/bin/env bash
# Account in sola lettura per i controlli dopo il deploy (log, stato di servizio e job, immagini), una volta sola.
# Da lanciare in Cloud Shell, con un account che può gestire IAM:
#
#   PROJECT_ID=cardbot-514522 ./deploy/lettore.sh
#
# Crea il service account "cardbot-reader" che può SOLO:
#   - leggere i log del progetto (Logs Viewer: niente log di accesso ai dati, niente scrittura né esportazioni);
#   - vedere servizi, revisioni, job ed esecuzioni di Cloud Run (Cloud Run Viewer: niente deploy, avvii o modifiche);
#   - leggere le immagini del solo repository cloud-run-source-deploy (Artifact Registry Reader, su quel repository).
# Nessun accesso a Secret Manager, IAM, database né a modifiche. Attenzione: Cloud Run Viewer vede la configurazione
# dei servizi, comprese le variabili d'ambiente scritte in chiaro; i segreti montati da Secret Manager appaiono
# solo per nome. Per questo i segreti vanno sempre in Secret Manager, mai come variabili normali.
#
# La chiave NON viene creata da questo script: va creata a mano e consegnata come spiegato nel README
# («Account in sola lettura»), con la procedura di rotazione e cancellazione. Si può rilanciare.
set -euo pipefail

: "${PROJECT_ID:?Imposta PROJECT_ID, es. PROJECT_ID=cardbot-514522}"
REGION="${REGION:-europe-west1}"
REPOSITORY="${REPOSITORY:-cloud-run-source-deploy}"
READER="cardbot-reader@${PROJECT_ID}.iam.gserviceaccount.com"

gc() { gcloud --project "$PROJECT_ID" "$@"; }

gc iam service-accounts describe "$READER" >/dev/null 2>&1 \
  || gc iam service-accounts create cardbot-reader --display-name "Sola lettura: controlli dopo il deploy"

for role in roles/logging.viewer roles/run.viewer; do
  gc projects add-iam-policy-binding "$PROJECT_ID" --member "serviceAccount:${READER}" --role "$role" \
    --condition None >/dev/null
done
gc artifacts repositories add-iam-policy-binding "$REPOSITORY" --location "$REGION" \
  --member "serviceAccount:${READER}" --role roles/artifactregistry.reader >/dev/null

echo "Fatto: ${READER}"
echo "Ruoli sul progetto:"
gc projects get-iam-policy "$PROJECT_ID" --flatten "bindings[].members" \
  --filter "bindings.members:serviceAccount:${READER}" --format "value(bindings.role)"
echo
echo "Prossimo passo (chiave, consegna, rotazione): README, «Account in sola lettura»."
