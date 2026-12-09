#!/usr/bin/env bash
# Smoke test sull'URL vero dopo il passaggio del traffico (deploy.yml). Solo pagine pubbliche, nessun accesso:
#   ./deploy/smoke.sh https://cardbot-xxxx.europe-west1.run.app
# Esce con errore al primo controllo che fallisce (il deploy riporta allora il traffico alla revisione precedente).
set -euo pipefail
URL="${1:?URL del servizio}"
URL="${URL%/}"

check() {   # check <nome> <percorso> <codice atteso> [testo che deve comparire]
  local name="$1" path="$2" want="$3" text="${4:-}" body code
  for i in 1 2 3; do
    body="$(mktemp)"
    code="$(curl -sS -o "$body" -w '%{http_code}' --max-time 20 "$URL$path" 2>/dev/null)" || true
    if [[ "$code" == "$want" ]] && { [[ -z "$text" ]] || grep -q -- "$text" "$body"; }; then
      echo "ok  $name ($path → $code)"; rm -f "$body"; return 0
    fi
    rm -f "$body"; sleep 5
  done
  echo "ERRORE $name: $path ha risposto $code (atteso $want${text:+ con «$text»})" >&2
  return 1
}

check "salute e schema del database" /health 200 '"ok"'
check "pagina dell'app"              /        200 '<title>PokeVault</title>'
check "manifest della PWA"           /manifest.webmanifest 200 'PokeVault'
check "service worker"               /sw.js   200 'notificationclick'
check "API privata senza accesso"    /api/me  401
echo "Smoke test superato su $URL"
