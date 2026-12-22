"""Configurazione letta da variabili d'ambiente (vedi .env.example)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- WhatsApp Cloud API ---
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_api_version: str = "v25.0"
    # Numeri autorizzati (formato wa_id, es. 393331234567), separati da virgola. Vuoto = nessun filtro.
    allowed_wa_ids: str = ""

    # --- Lettura delle foto ---
    # google: Google Cloud Vision, gratis fino a 1.000 foto/mese (su Cloud Run nessuna chiave da configurare)
    # claude: Claude vision (serve ANTHROPIC_API_KEY) · off: foto disattivate, solo ricerca testuale
    photo_reader: str = "google"
    google_vision_api_key: str = ""  # solo per provare in locale; su Cloud Run si usa il service account
    anthropic_api_key: str = ""
    # --- Prezzi PSA 10 (PokemonPriceTracker, piano gratuito: 100 crediti/giorno). Vuoto = niente PSA 10 ---
    pokemonpricetracker_api_key: str = ""
    # --- Prezzi CardTrader (token API del profilo; solo chiamate GET). Vuoto = niente prezzi CardTrader ---
    cardtrader_token: str = ""
    vision_model: str = "claude-opus-5-5"
    vision_effort: str = "medium"

    # --- Dati ---
    database_url: str = "sqlite:///./cardbot.db"
    tcgdex_base_url: str = "https://api.tcgdex.net/v2"
    tcgdex_max_rps: float = 5.0
    cardmarket_price_guide_url: str = (
        "https://downloads.s3.cardmarket.com/productCatalog/priceGuide/price_guide_6.json"
    )

    # --- App PokeVault ---
    app_pin: str = ""        # PIN di accesso all'app (almeno 6 cifre). Vuoto = app disattivata
    app_wa_id: str = ""      # utente WhatsApp con cui l'app condivide le carte seguite (default: primo ALLOWED_WA_IDS)
    web_dist: str = "web/dist"  # cartella dell'interfaccia compilata
    # Notifiche push dell'app: chiavi create in automatico e salvate nel database se lasciate vuote.
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:pokevault@example.com"
    # Tetto mensile alle letture delle foto con Google Vision (gratis fino a 1.000): oltre, niente costi a sorpresa.
    vision_monthly_limit: int = 950
    slow_request_ms: int = 1000  # oltre questa durata una richiesta HTTP finisce nel log (WARNING)
    vision_friend_limit: int = 150  # letture al mese per ogni amico invitato (il totale resta vision_monthly_limit)

    # --- Bot ---
    default_langs: str = "ita,eng"
    timezone: str = "Europe/Rome"

    @property
    def allowed_wa_id_set(self) -> set[str]:
        return {x.strip().lstrip("+") for x in self.allowed_wa_ids.split(",") if x.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
