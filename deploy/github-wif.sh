#!/usr/bin/env bash
# Collega GitHub Actions a Google Cloud senza chiavi (Workload Identity Federation), una volta sola.
# Da lanciare in Cloud Shell, dopo almeno un deploy manuale (servizio, job e repository delle immagini esistono già):
#
#   PROJECT_ID=cardbot-514522 GITHUB_REPO=Narcosasso/newsBot GITHUB_REPO_ID=1222941256 ./deploy/github-wif.sh
#
# GITHUB_REPO va scritto con le maiuscole esatte (il confronto di Google distingue maiuscole e minuscole).
# GITHUB_REPO_ID è l'ID numerico del repository: non cambia se il repository viene rinominato o ricreato con lo
# stesso nome, quindi un repository omonimo creato da altri non può usare questo accesso.
# Per leggerlo: curl -s https://api.github.com/repos/Narcosasso/newsBot | grep '"id"' | head -1
# (repository privato: GitHub > Settings del repository, oppure gh api repos/Narcosasso/newsBot --jq .id).
#
# Crea un service account "cardbot-deployer" che può SOLO:
#   - caricare immagini nel repository cloud-run-source-deploy (Artifact Registry Writer, su quel repository);
#   - spostare i tag "attiva" e "precedente" in quel repository (ruolo personalizzato con tags.create/update/delete,
#     su quel repository: spostare un tag esistente richiede tags.delete, che Artifact Registry Writer non ha);
#   - aggiornare il servizio cardbot e il job cardbot-poll (Cloud Run Developer, solo su quei due);
#   - avviare il job cardbot-poll con argomenti diversi, per le migrazioni del deploy (incluso in Cloud Run Developer);
#   - farli girare con l'account cardbot-runtime (Service Account User, solo su quell'account).
# Nessun permesso sul progetto, sui segreti o sul database. Solo i job del branch main di quel repository
# nell'ambiente production (dopo la tua approvazione) possono usarlo.
# Si può rilanciare: ciò che esiste già viene lasciato com'è.
set -euo pipefail

: "${PROJECT_ID:?Imposta PROJECT_ID, es. PROJECT_ID=cardbot-514522}"
: "${GITHUB_REPO:?Imposta GITHUB_REPO, es. GITHUB_REPO=Narcosasso/newsBot}"
: "${GITHUB_REPO_ID:?Imposta GITHUB_REPO_ID: ID numerico del repository, es. 1222941256}"
case "$GITHUB_REPO_ID" in
  ''|*[!0-9]*) echo "GITHUB_REPO_ID deve essere un numero" >&2; exit 1 ;;
esac
REGION="${REGION:-europe-west1}"
SERVICE="${SERVICE:-cardbot}"
JOB="${JOB:-cardbot-poll}"
TAG_ROLE_ID="${TAG_ROLE_ID:-cardbotTagMover}"   # ruolo personalizzato del progetto per spostare i tag
TAG_PERMISSIONS="artifactregistry.tags.create,artifactregistry.tags.update,artifactregistry.tags.delete"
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

# Il token di GitHub è accettato solo se viene da quel repository (nome e ID numerico) e dal branch main.
CONDITION="assertion.repository_id == '${GITHUB_REPO_ID}' && assertion.repository == '${GITHUB_REPO}' && assertion.ref == 'refs/heads/main'"
MAPPING="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.repository_id=assertion.repository_id,attribute.ref=assertion.ref"
if gc iam workload-identity-pools providers describe "$PROVIDER" --location global \
     --workload-identity-pool "$POOL" >/dev/null 2>&1; then
  gc iam workload-identity-pools providers update-oidc "$PROVIDER" --location global \
    --workload-identity-pool "$POOL" --attribute-mapping "$MAPPING" --attribute-condition "$CONDITION"
else
  gc iam workload-identity-pools providers create-oidc "$PROVIDER" --location global \
    --workload-identity-pool "$POOL" --display-name "GitHub" \
    --issuer-uri "https://token.actions.githubusercontent.com" \
    --attribute-mapping "$MAPPING" \
    --attribute-condition "$CONDITION"
fi

POOL_ID="projects/${NUMBER}/locations/global/workloadIdentityPools/${POOL}"
# L'account del deploy lo può usare SOLO un job nell'ambiente "production" (quello che aspetta la tua approvazione):
# il token di GitHub di quei job ha subject repo:<repository>:environment:<ambiente>. Così l'approvazione vale
# anche dal lato Google, non solo nel workflow. Il confronto distingue maiuscole e minuscole: il passo
# «Identità del token GitHub» del deploy stampa il subject vero, da confrontare con DEPLOY_SUBJECT qui sotto.
DEPLOY_SUBJECT="repo:${GITHUB_REPO}:environment:${GITHUB_ENVIRONMENT:-production}"
gc iam service-accounts add-iam-policy-binding "$DEPLOYER" --role roles/iam.workloadIdentityUser \
  --member "principal://iam.googleapis.com/${POOL_ID}/subject/${DEPLOY_SUBJECT}" >/dev/null
# La vecchia regola (qualunque job di main) si toglie solo quando lo chiedi, dopo aver verificato il subject:
#   SOLO_PRODUCTION=1 ... ./deploy/github-wif.sh
# Finché resta, il deploy funziona comunque; se il subject non coincidesse, toglierla fermerebbe i deploy.
OLD_MEMBER="principalSet://iam.googleapis.com/${POOL_ID}/attribute.repository_id/${GITHUB_REPO_ID}"
if [ "${SOLO_PRODUCTION:-0}" = 1 ]; then
  gc iam service-accounts remove-iam-policy-binding "$DEPLOYER" --role roles/iam.workloadIdentityUser \
    --member "$OLD_MEMBER" >/dev/null 2>&1 || true
  echo "Account del deploy: solo ${DEPLOY_SUBJECT}."
else
  gc iam service-accounts add-iam-policy-binding "$DEPLOYER" --role roles/iam.workloadIdentityUser \
    --member "$OLD_MEMBER" >/dev/null
  echo "Account del deploy: ${DEPLOY_SUBJECT} e, per ora, qualunque job di main (SOLO_PRODUCTION=1 per toglierlo)."
fi

# Ruolo personalizzato per spostare i tag delle immagini (deploy/proteggi-immagini.sh): creato, o riportato a questi
# soli permessi se esiste già; se era stato cancellato (resta recuperabile per qualche giorno) viene ripristinato.
role_state="$(gcloud iam roles describe "$TAG_ROLE_ID" --project "$PROJECT_ID" --format 'value(deleted)' 2>/dev/null || echo assente)"
if [ "$role_state" = assente ]; then
  gcloud iam roles create "$TAG_ROLE_ID" --project "$PROJECT_ID" --title "Cardbot: spostare i tag delle immagini" \
    --description "Creare, spostare e togliere tag in Artifact Registry, per il deploy da GitHub" \
    --permissions "$TAG_PERMISSIONS" --stage GA >/dev/null
else
  [ "$role_state" = True ] && gcloud iam roles undelete "$TAG_ROLE_ID" --project "$PROJECT_ID" >/dev/null
  gcloud iam roles update "$TAG_ROLE_ID" --project "$PROJECT_ID" --permissions "$TAG_PERMISSIONS" --quiet >/dev/null
fi

# Permessi minimi, ognuno sulla sola risorsa che serve.
gc artifacts repositories add-iam-policy-binding cloud-run-source-deploy --location "$REGION" \
  --member "serviceAccount:${DEPLOYER}" --role roles/artifactregistry.writer >/dev/null
gc artifacts repositories add-iam-policy-binding cloud-run-source-deploy --location "$REGION" \
  --member "serviceAccount:${DEPLOYER}" --role "projects/${PROJECT_ID}/roles/${TAG_ROLE_ID}" >/dev/null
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
