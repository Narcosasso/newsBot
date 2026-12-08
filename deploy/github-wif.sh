#!/usr/bin/env bash
# Collega GitHub Actions a Google Cloud senza chiavi (Workload Identity Federation), una volta sola.
# Da lanciare in Cloud Shell, dopo almeno un deploy manuale (servizio, job e repository delle immagini esistono già):
#
#   PROJECT_ID=cardbot-514522 GITHUB_REPO=proprietario/repo ./deploy/github-wif.sh
#
# Crea un service account "cardbot-deployer" che può SOLO:
#   - caricare immagini nel repository cloud-run-source-deploy (Artifact Registry Writer, su quel repository);
#   - aggiornare il servizio cardbot e il job cardbot-poll (Cloud Run Developer, solo su quei due);
#   - farli girare con l'account cardbot-runtime (Service Account User, solo su quell'account).
# Nessun permesso sul progetto, sui segreti o sul database. Solo il branch main di quel repository può usarlo.
# Si può rilanciare: ciò che esiste già viene lasciato com'è.
set -euo pipefail

: "${PROJECT_ID:?Imposta PROJECT_ID, es. PROJECT_ID=cardbot-514522}"
: "${GITHUB_REPO:?Imposta GITHUB_REPO, es. GITHUB_REPO=proprietario/repo}"
REGION="${REGION:-europe-west1}"
SERVICE="${SERVICE:-cardbot}"
JOB="${JOB:-cardbot-poll}"
POOL="github"
PROVIDER="github-actions"
DEPLOYER="cardbot-deployer@${PROJECT_ID}.iam.gserviceaccount.com"
RUNTIME_SA="cardbot-runtime@${PROJECT_ID}.iam.gserviceaccount.com"

gc() { gcloud --project "$PROJECT_ID" "$@"; }

gc services enable iamcredentials.googleapis.com sts.googleapis.com artifactregistry.googleapis.com
NUMBER="$(gc projects describe "$PROJECT_ID" --format 'value(projectNumber)')"

gc iam service-accounts describe "$DEPLOYER" >/dev/null 2>&1 \
  || gc iam service-accounts create cardbot-deployer --display-name "Deploy da GitHub Actions"

gc iam workload-identity-pools describe "$POOL" --location global >/dev/null 2>&1 \
  || gc iam workload-identity-pools create "$POOL" --location global --display-name "GitHub Actions"

# Il token di GitHub è accettato solo se viene da quel repository e dal branch main.
CONDITION="assertion.repository == '${GITHUB_REPO}' && assertion.ref == 'refs/heads/main'"
if gc iam workload-identity-pools providers describe "$PROVIDER" --location global \
     --workload-identity-pool "$POOL" >/dev/null 2>&1; then
  gc iam workload-identity-pools providers update-oidc "$PROVIDER" --location global \
    --workload-identity-pool "$POOL" --attribute-condition "$CONDITION"
else
  gc iam workload-identity-pools providers create-oidc "$PROVIDER" --location global \
    --workload-identity-pool "$POOL" --display-name "GitHub" \
    --issuer-uri "https://token.actions.githubusercontent.com" \
    --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition "$CONDITION"
fi

POOL_ID="projects/${NUMBER}/locations/global/workloadIdentityPools/${POOL}"
gc iam service-accounts add-iam-policy-binding "$DEPLOYER" --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/${POOL_ID}/attribute.repository/${GITHUB_REPO}" >/dev/null

# Permessi minimi, ognuno sulla sola risorsa che serve.
gc artifacts repositories add-iam-policy-binding cloud-run-source-deploy --location "$REGION" \
  --member "serviceAccount:${DEPLOYER}" --role roles/artifactregistry.writer >/dev/null
gc run services add-iam-policy-binding "$SERVICE" --region "$REGION" \
  --member "serviceAccount:${DEPLOYER}" --role roles/run.developer >/dev/null
gc run jobs add-iam-policy-binding "$JOB" --region "$REGION" \
  --member "serviceAccount:${DEPLOYER}" --role roles/run.developer >/dev/null
gc iam service-accounts add-iam-policy-binding "$RUNTIME_SA" \
  --member "serviceAccount:${DEPLOYER}" --role roles/iam.serviceAccountUser >/dev/null

cat <<OUT

Fatto. Su GitHub: repository ${GITHUB_REPO} > Settings > Secrets and variables > Actions > Variables,
crea queste variabili (non sono segreti):

  GCP_PROJECT_ID    ${PROJECT_ID}
  GCP_REGION        ${REGION}
  GCP_WIF_PROVIDER  ${POOL_ID}/providers/${PROVIDER}
  GCP_DEPLOY_SA     ${DEPLOYER}

Poi Settings > Environments > New environment "production" (facoltativo: "Required reviewers" se vuoi
approvare a mano ogni pubblicazione). Il deploy parte a ogni modifica che entra in main.
OUT
