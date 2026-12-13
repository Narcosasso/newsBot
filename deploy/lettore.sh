#!/usr/bin/env bash
# Account in sola lettura per i controlli di produzione (log, stato di servizio e job, immagini).
# Da lanciare in Cloud Shell, con un account che può gestire IAM, dopo deploy/github-wif.sh (pool WIF esistente).
#
# Primo tempo (si può rilanciare):
#   PROJECT_ID=cardbot-514522 GITHUB_REPO=Narcosasso/newsBot ./deploy/lettore.sh
# Secondo tempo, dopo il primo run riuscito del workflow Operazioni (subject verificato): cancella le chiavi JSON
# dell'account, che non servono più:
#   PROJECT_ID=cardbot-514522 GITHUB_REPO=Narcosasso/newsBot SENZA_CHIAVI=1 ./deploy/lettore.sh
#
# Crea il service account "cardbot-reader" che può SOLO:
#   - leggere i log del progetto (Logs Viewer: niente log di accesso ai dati, niente scrittura né esportazioni);
#   - vedere servizi, revisioni, job ed esecuzioni di Cloud Run (Cloud Run Viewer: niente deploy, avvii o modifiche);
#   - leggere le immagini del solo repository cloud-run-source-deploy (Artifact Registry Reader, su quel repository).
# Nessun accesso a Secret Manager, IAM, database né a modifiche. Attenzione: Cloud Run Viewer vede la configurazione
# dei servizi, comprese le variabili d'ambiente scritte in chiaro; i segreti montati da Secret Manager appaiono
# solo per nome. Per questo i segreti vanno sempre in Secret Manager, mai come variabili normali.
#
# Collegamento senza chiavi (Workload Identity Federation): l'account lo può usare SOLO un job GitHub nell'ambiente
# "operazioni" di quel repository (subject repo:<repository>:environment:operazioni; il provider accetta già solo
# il branch main, vedi deploy/github-wif.sh). Il confronto distingue le maiuscole: il workflow Operazioni stampa
# il subject vero nel passo «Identità del token GitHub».
set -euo pipefail

: "${PROJECT_ID:?Imposta PROJECT_ID, es. PROJECT_ID=cardbot-514522}"
: "${GITHUB_REPO:?Imposta GITHUB_REPO con le maiuscole esatte, es. GITHUB_REPO=Narcosasso/newsBot}"
REGION="${REGION:-europe-west1}"
REPOSITORY="${REPOSITORY:-cloud-run-source-deploy}"
POOL="github"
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

NUMBER="$(gc projects describe "$PROJECT_ID" --format 'value(projectNumber)')"
POOL_ID="projects/${NUMBER}/locations/global/workloadIdentityPools/${POOL}"
gc iam workload-identity-pools describe "$POOL" --location global >/dev/null \
  || { echo "Manca il pool WIF \"$POOL\": lancia prima deploy/github-wif.sh" >&2; exit 1; }
OPS_SUBJECT="repo:${GITHUB_REPO}:environment:${GITHUB_ENVIRONMENT:-operazioni}"
gc iam service-accounts add-iam-policy-binding "$READER" --role roles/iam.workloadIdentityUser \
  --member "principal://iam.googleapis.com/${POOL_ID}/subject/${OPS_SUBJECT}" >/dev/null
echo "Account in sola lettura usabile da GitHub solo con il subject ${OPS_SUBJECT}."

if [ "${SENZA_CHIAVI:-0}" = 1 ]; then
  KEYS="$(gc iam service-accounts keys list --iam-account "$READER" --managed-by user --format 'value(name.basename())')"
  for k in $KEYS; do
    gc iam service-accounts keys delete "$k" --iam-account "$READER" --quiet
  done
  echo "Chiavi JSON cancellate: $(printf '%s\n' $KEYS | grep -c . || true)."
  echo "Togli anche la variabile GCP_READER_KEY_B64 dall'ambiente cloud di Claude, se c'è."
fi

echo
echo "Fatto: ${READER}"
echo "Ruoli sul progetto:"
gc projects get-iam-policy "$PROJECT_ID" --flatten "bindings[].members" \
  --filter "bindings.members:serviceAccount:${READER}" --format "value(bindings.role)"
echo "Chiavi JSON ancora presenti: $(gc iam service-accounts keys list --iam-account "$READER" --managed-by user \
  --format 'value(name)' | grep -c . || true)"
cat <<OUT

Su GitHub (Settings > Environments > operazioni > Environment variables, oppure variabili del repository):
  GCP_READER_SA     ${READER}
(GCP_PROJECT_ID, GCP_REGION e GCP_WIF_PROVIDER ci sono già, da deploy/github-wif.sh.)
OUT
