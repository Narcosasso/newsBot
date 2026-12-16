"""API dell'app PokeVault (/api/...). Accesso con PIN, poi cookie di sessione."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import deque
from datetime import timedelta
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from cardbot import images
from cardbot.alerts.tracking import CARDMARKET, PSA10, graded_specs, target_specs, upsert_tracking
from cardbot.accounts import PIN_RE, display_name, is_owner, owner_wa_id, user_by_pin
from cardbot.db import AppSession, CtImage, RecentView, Tracking, User, get_or_create_user, utcnow
from cardbot.langs import LANGS
from cardbot.session_expiry import SESSION_DAYS, is_expired
from cardbot.recognition.quota import bump_user, user_usage
from cardbot.recognition.vision import VisionError
from cardbot.web.cards import card_detail, card_image, card_label, graded_detail
from cardbot.prices.ct_prices import history as ct_history
from cardbot.web.history import cardmarket_history
from cardbot.web.browse import add_browse_routes, owned_by_card
from cardbot.web.ratelimit import RateLimiter
from cardbot.web.friends_api import add_friend_routes
from cardbot.web.news_api import add_news_routes
from cardbot.web.push_api import add_push_routes
from cardbot.web.collections_api import add_collection_routes, owned_for
from cardbot.web.custom_images import add_custom_image_routes, apply_custom, custom_map
from cardbot.web.search import image_url, search, summary

COOKIE = "pv_session"
MAX_FAILURES, LOCK_SECONDS = 5, 15 * 60
MAX_RECENT = 30
MAX_IMAGE_BYTES = 8 * 1024 * 1024


MAX_GLOBAL_FAILURES = 50    # ultima difesa: errori di tutti gli IP insieme in LOCK_SECONDS
MAX_TRACKED_IPS = 5000


class LoginGuard:
    """Blocca i tentativi di indovinare il PIN: dopo 5 errori in 15 minuti, stop di 15 minuti solo per
    quell'IP. In più un blocco globale, con soglia alta, come ultima difesa."""

    def __init__(self) -> None:
        self.failures: dict[str, deque[float]] = {}
        self.locked: dict[str, float] = {}
        self.global_failures: deque[float] = deque()
        self.global_locked_until = 0.0

    @staticmethod
    def client_ip(request: Request) -> str:
        """L'ULTIMO valore di X-Forwarded-For (aggiunto dal front end di Google; il primo è falsificabile),
        altrimenti l'indirizzo della connessione."""
        last = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        if last:
            return last
        return request.client.host if request.client else "?"

    def check(self, ip: str) -> None:
        now = time.monotonic()
        if now < self.global_locked_until or now < self.locked.get(ip, 0.0):
            raise HTTPException(429, "Troppi tentativi: riprova tra qualche minuto.")

    def _prune(self, now: float) -> None:
        for ip in [i for i, until in self.locked.items() if until <= now]:
            del self.locked[ip]
        for ip in [i for i, f in self.failures.items() if not f or f[-1] < now - LOCK_SECONDS]:
            del self.failures[ip]
        while len(self.failures) >= MAX_TRACKED_IPS:     # tetto: via l'IP con l'errore più vecchio
            del self.failures[min(self.failures, key=lambda i: self.failures[i][-1])]
        while len(self.locked) >= MAX_TRACKED_IPS:
            del self.locked[min(self.locked, key=self.locked.__getitem__)]

    def fail(self, ip: str) -> None:
        now = time.monotonic()
        if len(self.failures) >= MAX_TRACKED_IPS or len(self.locked) >= MAX_TRACKED_IPS:
            self._prune(now)
        recent = self.failures.setdefault(ip, deque())
        recent.append(now)
        while recent and recent[0] < now - LOCK_SECONDS:
            recent.popleft()
        if len(recent) >= MAX_FAILURES:
            self.locked[ip] = now + LOCK_SECONDS
            del self.failures[ip]
        self.global_failures.append(now)
        while self.global_failures and self.global_failures[0] < now - LOCK_SECONDS:
            self.global_failures.popleft()
        if len(self.global_failures) >= MAX_GLOBAL_FAILURES:
            self.global_locked_until = now + LOCK_SECONDS
            self.global_failures.clear()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class LoginBody(BaseModel):
    pin: str = Field(max_length=64)


class TrackBody(BaseModel):
    card_id: str = Field(max_length=64)
    catalog_lang: str = Field(max_length=8)
    variant: str = Field(max_length=16)
    langs: list[str] = Field(default_factory=lambda: ["it"], max_length=9)
    psa: bool = False


def build_api(get_container: Callable[[], Any]) -> APIRouter:
    router = APIRouter(prefix="/api")
    guard = LoginGuard()
    scan_limit = RateLimiter(10, "Troppe scansioni in poco tempo: aspetta un minuto e riprova.")
    search_limit = RateLimiter(60, "Troppe ricerche in poco tempo: aspetta un minuto e riprova.")
    invite_limit = RateLimiter(10, "Troppe richieste: riprova tra qualche minuto.")

    def container() -> Any:
        return get_container()

    def db(c=Depends(container)):
        with c.sessions() as session:
            yield session

    def app_user(session: Session, c) -> User:
        user, _ = get_or_create_user(session, owner_wa_id(c.settings))
        return user

    def start_session(session: Session, user: User, request: Request, response: Response) -> None:
        token = secrets.token_urlsafe(32)
        session.add(AppSession(token_hash=_hash(token), user_id=user.id,
                               user_agent=(request.headers.get("user-agent") or "")[:300]))
        session.commit()
        response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", path="/")

    def current_user(request: Request, session: Session = Depends(db)) -> User:
        token = request.cookies.get(COOKIE)
        row = session.query(AppSession).filter_by(token_hash=_hash(token)).one_or_none() if token else None
        if row is None:
            raise HTTPException(401, "Accesso richiesto")
        if is_expired(row):
            session.delete(row)
            session.commit()
            raise HTTPException(401, "Accesso richiesto")
        if utcnow() - _aware(row.last_seen_at) > timedelta(hours=1):
            row.last_seen_at = utcnow()
            session.commit()
        return session.get(User, row.user_id)

    # --- accesso ---------------------------------------------------------------------------------------

    @router.post("/login")
    def login(body: LoginBody, request: Request, response: Response, session: Session = Depends(db),
              c=Depends(container)) -> dict[str, Any]:
        pin = c.settings.app_pin
        if not pin:
            raise HTTPException(503, "App non configurata: manca APP_PIN.")
        ip = guard.client_ip(request)
        guard.check(ip)
        entered = body.pin.strip()
        if hmac.compare_digest(entered.encode(), pin.encode()):
            user = app_user(session, c)          # proprietario
        else:
            user = user_by_pin(session, entered) if PIN_RE.match(entered) else None  # amico invitato
        if user is None:
            guard.fail(ip)
            raise HTTPException(401, "PIN errato")
        start_session(session, user, request, response)
        return {"ok": True}

    @router.post("/logout")
    def logout(request: Request, response: Response, session: Session = Depends(db)) -> dict[str, Any]:
        token = request.cookies.get(COOKIE)
        if token:
            session.query(AppSession).filter_by(token_hash=_hash(token)).delete()
            session.commit()
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    # --- dispositivi (sessioni) -------------------------------------------------------------------------

    def _current_row(request: Request, session: Session) -> AppSession | None:
        token = request.cookies.get(COOKIE)
        return session.query(AppSession).filter_by(token_hash=_hash(token)).one_or_none() if token else None

    @router.get("/sessions")
    def list_sessions(request: Request, user: User = Depends(current_user),
                      session: Session = Depends(db)) -> dict[str, Any]:
        mine = _current_row(request, session)
        rows = session.query(AppSession).filter_by(user_id=user.id).order_by(AppSession.last_seen_at.desc()).all()
        return {"sessions": [{"id": r.id, "user_agent": r.user_agent, "created_at": r.created_at.isoformat(),
                              "last_seen_at": r.last_seen_at.isoformat(),
                              "current": mine is not None and r.id == mine.id}
                             for r in rows if not is_expired(r)]}

    @router.post("/sessions/logout-all")
    def logout_all(request: Request, keep_current: bool = False, user: User = Depends(current_user),
                   session: Session = Depends(db)) -> dict[str, Any]:
        q = session.query(AppSession).filter_by(user_id=user.id)
        mine = _current_row(request, session)
        if keep_current and mine is not None:
            q = q.filter(AppSession.id != mine.id)
        closed = q.delete(synchronize_session=False)
        session.commit()
        return {"ok": True, "closed": closed}

    @router.delete("/sessions/{session_id}")
    def close_session(session_id: int, user: User = Depends(current_user),
                      session: Session = Depends(db)) -> dict[str, Any]:
        row = session.get(AppSession, session_id)
        if row is None or row.user_id != user.id:
            raise HTTPException(404, "Sessione non trovata")
        session.delete(row)
        session.commit()
        return {"ok": True}

    @router.get("/me")
    def me(user: User = Depends(current_user), c=Depends(container)) -> dict[str, Any]:
        return {"app": "PokeVault", "user_id": user.id, "name": display_name(user, c.settings),
                "owner": is_owner(user, c.settings), "photos": getattr(c.reader, "enabled", False),
                "graded": c.prices.graded_enabled, "langs": [{"code": k, "short": v[0], "flag": v[1]}
                                                              for k, v in LANGS.items()]}

    # --- ricerca e carte ------------------------------------------------------------------------------

    @router.get("/search")
    async def do_search(q: str = "", lang: str = "all", user: User = Depends(current_user),
                        c=Depends(container)) -> dict[str, Any]:
        search_limit.check(user.id)
        cards = await search(c.catalog, c.matcher, q[:100], lang)
        with c.sessions() as session:
            mine = owned_by_card(session, user)
            for card in cards:
                card["owned"] = mine.get((card["catalog_lang"], card["id"]), 0)
            apply_custom(session, user.id, cards, id_key="id")
        return {"cards": cards}

    @router.get("/recent")
    def recent(user: User = Depends(current_user), session: Session = Depends(db)) -> dict[str, Any]:
        rows = (session.query(RecentView).filter_by(user_id=user.id).order_by(RecentView.viewed_at.desc())
                .limit(MAX_RECENT).all())
        cards = [{"id": r.card_id, "catalog_lang": r.catalog_lang, "name": r.name, "image": r.image,
                  "set_name": r.set_name} for r in rows]
        return {"cards": apply_custom(session, user.id, cards, id_key="id")}

    @router.get("/cards/{lang}/{card_id}")
    async def card(lang: str, card_id: str, user: User = Depends(current_user), session: Session = Depends(db),
                   c=Depends(container)) -> dict[str, Any]:
        detail = await card_detail(c.catalog, c.prices, lang, card_id)
        if detail is None:
            raise HTTPException(404, "Carta non trovata")
        _remember(session, user, detail)
        detail["tracking"] = _tracking_for(session, user, card_id, lang)
        detail["owned"] = owned_for(session, user, card_id, lang)
        mine = custom_map(session, user.id, [(detail["catalog_lang"], detail["id"])])
        detail["custom_image"] = mine.get((detail["catalog_lang"], detail["id"]))
        if detail["custom_image"]:  # la tua foto vince su tutte le altre fonti
            detail["image"] = detail["image_small"] = detail["custom_image"]
            detail["image_from_other_lang"] = False
        elif not detail["image"]:  # il catalogo non ha la foto: quella salvata in collezione (es. dal file importato)
            photo = next((o["image"] for o in detail["owned"] if o["image"]), None)
            detail["image_small"] = photo
            detail["image"] = images.sized(photo, "high") if images.is_scrydex(photo) else photo
        return detail

    @router.get("/cards/{lang}/{card_id}/graded")
    async def graded(lang: str, card_id: str, variant: str = "holo", user: User = Depends(current_user),
                     c=Depends(container)) -> dict[str, Any]:
        return await graded_detail(c.prices, c.fx, lang, card_id, variant)

    @router.get("/cardtrader/{id_product}")
    def cardtrader_history(id_product: int, lang: str = "it", variant: str = "holo", condition: str = "NM",
                           zero: bool = True, metric: str = "median", period: str = Query("1M", alias="range"),
                           user: User = Depends(current_user), session: Session = Depends(db)) -> dict[str, Any]:
        """Prezzi CardTrader salvati dal job: lingua di stampa, condizione (scala CardTrader), Zero o altri venditori."""
        return ct_history(session, id_product, lang, condition, variant == "reverse", zero,
                          "low" if metric == "low" else "median", period)

    @router.get("/price-history/{id_product}")
    def price_history(id_product: int, near: float = 0, user: User = Depends(current_user),
                      session: Session = Depends(db)) -> dict[str, Any]:
        """Prezzi giornalieri salvati dal job (carte in collezione e seguite)."""
        return {"points": [{"day": d.isoformat(), "price": v} for d, v in cardmarket_history(session, id_product, near)]}

    # --- scansione ------------------------------------------------------------------------------------

    @router.post("/scan")
    async def scan(request: Request, user: User = Depends(current_user), c=Depends(container)) -> dict[str, Any]:
        scan_limit.check(user.id)
        image = await request.body()
        if not image or len(image) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Foto mancante o troppo grande")
        if not is_owner(user, c.settings):  # amici: un tetto a testa, le letture gratuite sono condivise
            with c.sessions() as s:
                if user_usage(s, user.id) >= c.settings.vision_friend_limit:
                    return {"found": False, "candidates": [], "usage": _usage(c),
                            "message": f"Hai usato le tue {c.settings.vision_friend_limit} letture di foto di questo "
                                       "mese: scrivi codice e numero della carta, oppure riprova il mese prossimo."}
                bump_user(s, user.id)
        try:
            read = await c.reader.read_card(image, request.headers.get("content-type", "image/jpeg"))
        except VisionError as exc:
            return {"found": False, "message": str(exc), "candidates": [], "usage": _usage(c)}
        if not read.is_pokemon_card:
            return {"found": False, "message": "Non vedo una carta Pokémon in questa foto.", "candidates": [],
                    "usage": _usage(c)}
        result = await c.matcher.match(read)
        cards = []
        for cand in result.candidates:
            card = await c.catalog.get_card(cand.catalog_lang, cand.card_id)
            if card:
                cards.append(summary(card, cand.catalog_lang, card.get("set")))
        return {"found": bool(cards), "confident": result.confident, "candidates": cards,
                "read": {"name": read.name, "set_code": read.set_code, "number": read.number,
                         "language": read.language},
                "message": None if cards else "Ho letto la carta ma non la trovo nel catalogo.", "usage": _usage(c)}

    def _usage(c) -> dict[str, int] | None:
        """Letture di foto usate questo mese (solo con Google Vision, che ha il tetto)."""
        used = getattr(c.reader, "used", None)
        return {"used": used(), "limit": c.reader.limit} if used else None

    @router.get("/scan/usage")
    def scan_usage(user: User = Depends(current_user), c=Depends(container)) -> dict[str, Any]:
        return {"usage": _usage(c)}

    # --- carte seguite (avvisi) -----------------------------------------------------------------------

    @router.get("/tracking")
    async def list_tracking(user: User = Depends(current_user), session: Session = Depends(db),
                            c=Depends(container)) -> dict[str, Any]:
        rows = session.query(Tracking).filter_by(user_id=user.id, active=True).order_by(Tracking.id).all()
        out = []
        for t in rows:
            card = await c.catalog.get_card(t.catalog_lang, t.card_id)  # in cache: serve solo la miniatura
            image = await card_image(c.catalog, t.catalog_lang, card) if card else None
            out.append({**_tracking_json(t), "image": image_url(image)})
        return {"trackings": out}

    @router.put("/tracking")
    async def put_tracking(body: TrackBody, user: User = Depends(current_user), session: Session = Depends(db),
                           c=Depends(container)) -> dict[str, Any]:
        langs = [x for x in body.langs if x in LANGS] or ["it"]
        if body.psa and not is_owner(user, c.settings):  # i crediti PSA 10 sono condivisi: avvisi solo al proprietario
            body.psa = False
        quotes = await c.prices.quotes(body.card_id, body.catalog_lang, body.variant, langs, with_graded=body.psa)
        card = await c.catalog.get_card(body.catalog_lang, body.card_id)
        if card is None:
            raise HTTPException(404, "Carta non trovata")
        specs = target_specs(quotes) + (graded_specs(quotes) if body.psa else [])
        if not specs:
            raise HTTPException(422, "Per queste lingue non ci sono prezzi da seguire.")
        result = upsert_tracking(session, user, card_id=body.card_id, catalog_lang=body.catalog_lang,
                                 variant=body.variant, label=card_label(card), langs=langs, specs=specs,
                                 manage=frozenset({CARDMARKET, PSA10}))
        session.commit()
        return {"tracking": _tracking_json(result.tracking)}

    @router.delete("/tracking/{tracking_id}")
    def delete_tracking(tracking_id: int, user: User = Depends(current_user),
                        session: Session = Depends(db)) -> dict[str, Any]:
        t = session.get(Tracking, tracking_id)
        if t is None or t.user_id != user.id:
            raise HTTPException(404, "Non trovato")
        t.active = False
        session.commit()
        return {"ok": True}

    add_collection_routes(router, current_user, db, container)
    add_custom_image_routes(router, current_user, db, container)

    @router.get("/ct-images/{blueprint_id}/{size}")
    def ct_image(blueprint_id: int, size: str, user: User = Depends(current_user),
                 session: Session = Depends(db)) -> Response:
        """Foto CardTrader salvata da noi: "small" per le miniature, "large" per la pagina carta."""
        if size not in ("small", "large"):
            raise HTTPException(404, "Formato non disponibile")
        row = session.get(CtImage, blueprint_id)
        data = (row.small if size == "small" else row.large) if row and row.status == "ok" else None
        if not data:
            raise HTTPException(404, "Foto non trovata")
        return Response(data, media_type=row.content_type or "image/jpeg",
                        headers={"Cache-Control": "private, max-age=2592000", "X-Content-Type-Options": "nosniff"})
    add_browse_routes(router, current_user, db, container)
    add_push_routes(router, current_user, db, container)
    add_news_routes(router, current_user, db)
    add_friend_routes(router, current_user, db, container, start_session, guard, invite_limit)
    return router


def _aware(dt):
    from datetime import UTC
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _remember(session: Session, user: User, detail: dict[str, Any]) -> None:
    row = (session.query(RecentView)
           .filter_by(user_id=user.id, catalog_lang=detail["catalog_lang"], card_id=detail["id"]).one_or_none())
    if row is None:
        row = RecentView(user_id=user.id, catalog_lang=detail["catalog_lang"], card_id=detail["id"],
                         name=detail["name"])
        session.add(row)
    row.image, row.set_name, row.viewed_at = detail["image_small"], detail["set"]["name"], utcnow()
    session.flush()
    old = (session.query(RecentView).filter_by(user_id=user.id).order_by(RecentView.viewed_at.desc())
           .offset(MAX_RECENT).all())
    for r in old:
        session.delete(r)
    session.commit()


def _tracking_json(t: Tracking) -> dict[str, Any]:
    targets = [x for x in t.targets if x.active]
    return {
        "id": t.id, "card_id": t.card_id, "catalog_lang": t.catalog_lang, "variant": t.variant, "label": t.label,
        "langs": t.langs.split(","), "psa": any(x.source == PSA10 for x in targets),
        "targets": [{"source": x.source, "langs": x.langs.split(","), "baseline": x.baseline,
                     "currency": x.currency} for x in targets],
    }


def _tracking_for(session: Session, user: User, card_id: str, lang: str) -> list[dict[str, Any]]:
    rows = session.query(Tracking).filter_by(user_id=user.id, card_id=card_id, catalog_lang=lang, active=True).all()
    return [_tracking_json(t) for t in rows]

