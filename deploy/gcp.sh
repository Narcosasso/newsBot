#!/usr/bin/env bash
# Deploy su Google Cloud: Cloud Run (webhook) + Cloud Run job (controllo prezzi) + Cloud Scheduler + Secret Manager.
#
#   PROJECT_ID=mio-progetto ./deploy/gcp.sh all        # tutto, nell'ordine
#   PROJECT_ID=mio-progetto ./deploy/gcp.sh setup      # API, service account e permessi
#   PROJECT_ID=mio-progetto ./deploy/gcp.sh secrets    # copia i segreti dal .env in Secret Manager
#   PROJECT_ID=mio-progetto ./deploy/gcp.sh deploy     # build dell'immagine, servizio e job
#   PROJECT_ID=mio-progetto ./deploy/gcp.sh schedule   # job ogni giorno alle 04:00 e alle 14:00 ora italiana
#   PROJECT_ID=mio-progetto ./deploy/gcp.sh url        # URL del webhook da inserire su Meta
#   PROJECT_ID=mio-progetto ./deploy/gcp.sh immagini   # tag "attiva" e "precedente" sulle immagini in uso
#   PROJECT_ID=mio-progetto ./deploy/gcp.sh pulizia-on # attiva la pulizia del registro (una volta, a mano)
#   PROJECT_ID=mio-progetto ./deploy/gcp.sh pulizia-off # la rimette in prova (dry run): non cancella niente
#
# Ogni comando si può rilanciare: aggiorna ciò che esiste già.
set -euo pipefail

: "${PROJECT_ID:?Imposta PROJECT_ID, es. PROJECT_ID=cardbot-123456}"
REGION="${REGION:-europe-west1}"        # regione di livello 1 (quota gratuita piena)
SERVICE="${SERVICE:-cardbot}"
JOB="${JOB:-cardbot-poll}"
REPO="${REPO:-cloud-run-source-deploy}"   # repository delle immagini (nome storico di "run deploy --source")
ENV_FILE="${ENV_FILE:-.env}"
SCHEDULE="${SCHEDULE:-0 4,14 * * *}"   # 04:00 prezzi nuovi del giorno; 14:00 PSA 10 e controllo di riserva
TIME_ZONE="${TIME_ZONE:-Europe/Rome}"

RUNTIME_SA="cardbot-runtime@${PROJECT_ID}.iam.gserviceaccount.com"
SCHEDULER_SA="cardbot-scheduler@${PROJECT_ID}.iam.gserviceaccount.com"

SECRETS=(WHATSAPP_TOKEN WHATSAPP_APP_SECRET WHATSAPP_VERIFY_TOKEN DATABASE_URL
         ANTHROPIC_API_KEY POKEMONPRICETRACKER_API_KEY APP_PIN CARDTRADER_TOKEN)
# Facoltativi: senza, il bot funziona lo stesso (foto con Google Vision, niente prezzi PSA 10, app PokeVault spenta).
OPTIONAL_SECRETS=" ANTHROPIC_API_KEY POKEMONPRICETRACKER_API_KEY APP_PIN CARDTRADER_TOKEN "
PLAIN_VARS=(WHATSAPP_PHONE_NUMBER_ID WHATSAPP_API_VERSION ALLOWED_WA_IDS WHATSAPP_ALERT_TEMPLATE
            WHATSAPP_TEMPLATE_LANG PHOTO_READER VISION_MODEL VISION_EFFORT TIMEZONE TCGDEX_MAX_RPS APP_WA_ID VISION_MONTHLY_LIMIT VISION_FRIEND_LIMIT)

gc() { gcloud --project "$PROJECT_ID" "$@"; }

# Valore di una variabile nel file .env (senza eseguirlo), togliendo eventuali virgolette.
env_value() {
  local line
  line="$(grep -E "^$1=" "$ENV_FILE" | tail -n 1 || true)"
  line="${line#*=}"
  line="${line%\"}"; line="${line#\"}"
  line="${line%\'}"; line="${line#\'}"
  printf '%s' "$line"
}

cmd_setup() {
  gc services enable run.googleapis.com cloudscheduler.googleapis.com secretmanager.googleapis.com \
    artifactregistry.googleapis.com cloudbuild.googleapis.com vision.googleapis.com
  for sa in cardbot-runtime cardbot-scheduler; do
    gc iam service-accounts describe "${sa}@${PROJECT_ID}.iam.gserviceaccount.com" >/dev/null 2>&1 \
      || gc iam service-accounts create "$sa" --display-name "$sa"
  done
  # Il servizio e il job leggono i segreti e usano le API del progetto (Cloud Vision per le foto).
  for role in roles/secretmanager.secretAccessor roles/serviceusage.serviceUsageConsumer; do
    gc projects add-iam-policy-binding "$PROJECT_ID" --member "serviceAccount:${RUNTIME_SA}" \
      --role "$role" --condition None >/dev/null
  done
  # Nei progetti nuovi l'account che esegue le build ("run deploy --source") non riceve più i permessi in
  # automatico: gli diamo il ruolo Cloud Run Builder e l'uso dei servizi del progetto.
  local number build_sa
  number="$(gc projects describe "$PROJECT_ID" --format 'value(projectNumber)')"
  build_sa="${number}-compute@developer.gserviceaccount.com"
  for role in roles/run.builder roles/serviceusage.serviceUsageConsumer; do
    gc projects add-iam-policy-binding "$PROJECT_ID" --member "serviceAccount:${build_sa}" \
      --role "$role" --condition None >/dev/null
  done
  echo "Setup completato (i permessi nuovi possono impiegare qualche minuto ad attivarsi)."
}

cmd_secrets() {
  [ -f "$ENV_FILE" ] || { echo "File $ENV_FILE non trovato" >&2; exit 1; }
  for name in "${SECRETS[@]}"; do
    value="$(env_value "$name")"
    if [ -z "$value" ]; then
      echo "ATTENZIONE: $name vuoto in $ENV_FILE, salto" >&2
      continue
    fi
    gc secrets describe "$name" >/dev/null 2>&1 || gc secrets create "$name" --replication-policy automatic
    # Nuova versione solo se il valore è cambiato (le versioni attive oltre la quota gratuita si pagano).
    if [ "$(gc secrets versions access latest --secret "$name" 2>/dev/null || true)" = "$value" ]; then
      echo "Segreto $name invariato."
      continue
    fi
    # Il valore passa da stdin: non compare nella riga di comando né nella cronologia.
    printf '%s' "$value" | gc secrets versions add "$name" --data-file=- >/dev/null
    echo "Segreto $name aggiornato."
  done
}

write_env_yaml() {
  local file="$1"
  : > "$file"
  for name in "${PLAIN_VARS[@]}"; do
    value="$(env_value "$name")"
    [ -n "$value" ] && printf '%s: "%s"\n' "$name" "${value//\"/\\\"}" >> "$file"
  done
  return 0
}

cmd_deploy() {
  local envfile secrets_flag="" image
  envfile="$(mktemp)"
  write_env_yaml "$envfile"
  # Collega solo i segreti presenti; quelli facoltativi possono mancare.
  for name in "${SECRETS[@]}"; do
    if gc secrets versions describe latest --secret "$name" >/dev/null 2>&1; then
      secrets_flag+="${name}=${name}:latest,"
    elif [[ "$OPTIONAL_SECRETS" != *" $name "* ]]; then
      echo "Manca il segreto $name: compilalo nel $ENV_FILE e lancia prima '$0 secrets'." >&2
      rm -f "$envfile"
      exit 1
    else
      echo "$name assente (facoltativo): funzione relativa disattivata." >&2
    fi
  done
  secrets_flag="${secrets_flag%,}"   # es. WHATSAPP_TOKEN=WHATSAPP_TOKEN:latest,…

  # Ordine (come il deploy da GitHub): immagine e revisione nuova senza traffico → job sull'immagine nuova →
  # migrazioni (bloccanti) → /health della revisione nuova → traffico. Il servizio non migra all'avvio.
  # Webhook: pubblico (Meta deve raggiungerlo; ogni richiesta è verificata con la firma X-Hub-Signature-256).
  # CPU sempre allocata: la foto si elabora dopo aver risposto 200 a Meta. Scala a zero quando non lo usi.
  # --cpu-boost: più CPU durante l'avvio, così l'app si apre prima dopo una pausa.
  local first=1 traffic_flag=() revision url prima=""
  if gc run services describe "$SERVICE" --region "$REGION" >/dev/null 2>&1; then
    first=0
    traffic_flag=(--no-traffic --tag candidata)
  fi
  # Immagine costruita qui (Cloud Shell ha Docker), con la stessa ricetta del deploy da GitHub: senza attestazioni
  # (provenance, SBOM) ogni deploy crea una sola versione nel registro invece di un indice OCI con tre versioni.
  image="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${SERVICE}:manuale-$(date -u +%Y%m%d-%H%M%S)"
  gc artifacts repositories describe "$REPO" --location "$REGION" >/dev/null 2>&1 \
    || gc artifacts repositories create "$REPO" --repository-format docker --location "$REGION"
  gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet
  docker build --provenance=false --sbom=false -t "$image" .
  docker push "$image"
  docker buildx imagetools inspect --raw "$image" \
    | python3 -c 'import json, sys; sys.exit("Immagine pubblicata come indice: controlla il build" if "manifests" in json.load(sys.stdin) else 0)'

  gc run deploy "$SERVICE" --image "$image" --region "$REGION" "${traffic_flag[@]}" \
    --service-account "$RUNTIME_SA" --allow-unauthenticated \
    --no-cpu-throttling --cpu-boost --min-instances 0 --max-instances 1 --cpu 1 --memory 512Mi --timeout 120 \
    --env-vars-file "$envfile" --set-secrets "$secrets_flag"
  revision="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.latestCreatedRevisionName)')"

  # Il job usa la stessa immagine appena costruita.
  gc run jobs deploy "$JOB" --image "$image" --region "$REGION" --args job \
    --service-account "$RUNTIME_SA" --cpu 1 --memory 1Gi --task-timeout 15m --max-retries 1 \
    --env-vars-file "$envfile" --set-secrets "$secrets_flag"

  if ! gc run jobs execute "$JOB" --region "$REGION" --args=alembic,upgrade,head --wait; then
    echo "Migrazioni fallite: il traffico resta sulla revisione precedente (README, «Tornare indietro»)." >&2
    rm -f "$envfile"; exit 1
  fi

  if [ "$first" = 0 ]; then
    url="$(gc run services describe "$SERVICE" --region "$REGION" --format json \
      | python3 -c 'import json,sys; print(next(t["url"] for t in json.load(sys.stdin)["status"]["traffic"] if t.get("tag") == "candidata"))')"
    local ok=0
    for _ in 1 2 3 4 5 6; do
      if curl -fsS --max-time 30 "$url/health"; then ok=1; break; fi
      sleep 10
    done
    echo
    if [ "$ok" != 1 ]; then
      echo "La revisione $revision non risponde su /health: il traffico resta sulla precedente." >&2
      rm -f "$envfile"; exit 1
    fi
    prima="$(gc run services describe "$SERVICE" --region "$REGION" --format json | python3 -c '
import json, sys
traffic = json.load(sys.stdin)["status"]["traffic"]
print(max(traffic, key=lambda t: t.get("percent", 0))["revisionName"])')"
    gc run services update-traffic "$SERVICE" --region "$REGION" --to-revisions "$revision=100"
  fi
  rm -f "$envfile"
  cmd_url
  protect_images "$revision" "$prima"
}

# Tag "attiva" e "precedente" sulle immagini in uso (deploy/proteggi-immagini.sh). Non tocca la regola di pulizia:
# quella si attiva solo a mano, con "pulizia-on". Se fallisce lo dice e il comando esce con errore.
protect_images() {
  PROJECT_ID="$PROJECT_ID" REGION="$REGION" SERVICE="$SERVICE" "$(dirname "$0")/proteggi-immagini.sh" "$@" || {
    echo "ATTENZIONE: tag sulle immagini in uso non aggiornati. Non attivare la pulizia del registro finché" \
         "'$0 immagini' non va a buon fine." >&2
    return 1
  }
}

# Regola di pulizia (deploy/artifact-cleanup.json): tiene attiva*, precedente* e le ultime 5 versioni, cancella il
# resto dopo un giorno. Nessun deploy la attiva: è un passo esplicito, dopo aver controllato i tag.
cleanup_policy() {
  gc artifacts repositories set-cleanup-policies "$REPO" --location "$REGION" \
    --policy "$(dirname "$0")/artifact-cleanup.json" "$1"
}

cmd_cleanup_on() {
  local answer
  echo "Immagini nel registro e loro tag (devono esserci \"attiva\" e \"precedente\"):"
  gc artifacts docker images list "${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${SERVICE}" \
    --include-tags --format 'table(version, tags, createTime)'
  read -r -p "Attivo la pulizia? Cancellerà davvero le versioni non protette [s/N] " answer
  [ "$answer" = "s" ] || { echo "Nessuna modifica."; return 0; }
  cleanup_policy --no-dry-run
  echo "Pulizia attiva. Per rimetterla in prova: $0 pulizia-off"
}

cmd_schedule() {
  local uri="https://run.googleapis.com/v2/projects/${PROJECT_ID}/locations/${REGION}/jobs/${JOB}:run"
  gc run jobs add-iam-policy-binding "$JOB" --region "$REGION" \
    --member "serviceAccount:${SCHEDULER_SA}" --role roles/run.invoker >/dev/null
  if gc scheduler jobs describe "${JOB}-daily" --location "$REGION" >/dev/null 2>&1; then
    action=update
  else
    action=create
  fi
  gc scheduler jobs "$action" http "${JOB}-daily" --location "$REGION" \
    --schedule "$SCHEDULE" --time-zone "$TIME_ZONE" --uri "$uri" --http-method POST \
    --oauth-service-account-email "$SCHEDULER_SA"
  echo "Job pianificato: '$SCHEDULE' ($TIME_ZONE). Per provarlo subito:"
  echo "  gcloud --project $PROJECT_ID run jobs execute $JOB --region $REGION --wait"
}

cmd_url() {
  local url
  url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')"
  echo "Callback URL per Meta: ${url}/webhook"
}

case "${1:-}" in
  setup) cmd_setup ;;
  secrets) cmd_secrets ;;
  deploy) cmd_deploy ;;
  schedule) cmd_schedule ;;
  url) cmd_url ;;
  immagini) shift; protect_images "$@" ;;   # [ATTIVA [PRECEDENTE]]; senza: quella con il traffico e la precedente
  pulizia-on) cmd_cleanup_on ;;
  pulizia-off) cleanup_policy --dry-run; echo "Pulizia in prova (dry run): non cancella niente." ;;
  all) cmd_setup; cmd_secrets; cmd_deploy; cmd_schedule ;;
  *) sed -n '2,13p' "$0"; exit 1 ;;
esac
