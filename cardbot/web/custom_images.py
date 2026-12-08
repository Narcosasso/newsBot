"""Foto personali delle carte: caricate dall'app o da un URL incollato, con la precedenza su tutte le altre fonti.

Una foto per utente e carta (stessa carta in qualsiasi variante o lingua di stampa). Le foto caricate stanno nel
database (Cloud Run non ha un disco che resta): l'app le riduce prima dell'invio, il server accetta al massimo
MAX_BYTES e solo JPEG, PNG o WebP veri (controlla i primi byte, non solo l'intestazione).
"""

from __future__ import annotations

import json
import secrets
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from cardbot.db import CustomImage, User, utcnow

MAX_BYTES = 1_500_000
MAX_URL = 500
PATH = "/api/custom-images/file/"


def sniff(data: bytes) -> str | None:
    """Tipo dell'immagine dai primi byte (None se non è JPEG, PNG o WebP)."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def valid_url(url: str) -> bool:
    p = urlparse(url)
    return p.scheme == "https" and bool(p.hostname) and len(url) <= MAX_URL and not any(c.isspace() for c in url)


def image_url(row: CustomImage) -> str:
    """URL esterno, oppure quello della foto caricata (con la versione: cambia se la sostituisci)."""
    return row.url or f"{PATH}{row.token}?v={int(row.updated_at.timestamp())}"


def custom_map(session: Session, user_id: int, keys: Iterable[tuple[str, str]] | None = None) -> dict[tuple[str, str], str]:
    """(catalog_lang, card_id) -> URL della foto personale dell'utente. keys limita la ricerca a quelle carte."""
    q = session.query(CustomImage.catalog_lang, CustomImage.card_id, CustomImage.url, CustomImage.token,
                      CustomImage.updated_at).filter(CustomImage.user_id == user_id)
    wanted = set(keys) if keys is not None else None
    if wanted is not None:
        if not wanted:
            return {}
        q = q.filter(CustomImage.card_id.in_({cid for _, cid in wanted}))
    out = {}
    for lang, cid, url, token, updated in q.all():
        if wanted is None or (lang, cid) in wanted:
            out[(lang, cid)] = url or f"{PATH}{token}?v={int(updated.timestamp())}"
    return out


def apply_custom(session: Session, user_id: int, rows: list[dict[str, Any]], id_key: str = "card_id") -> list[dict[str, Any]]:
    """Mette la foto personale al posto di "image" nelle righe (carte o carte possedute) che ne hanno una."""
    found = custom_map(session, user_id, [(r["catalog_lang"], r[id_key]) for r in rows])
    for r in rows:
        url = found.get((r["catalog_lang"], r[id_key]))
        if url:
            r["image"], r["custom_image"] = url, True
    return rows


def add_custom_image_routes(router: APIRouter, current_user: Callable, db: Callable, container: Callable) -> None:

    def row_for(session: Session, user: User, lang: str, card_id: str) -> CustomImage | None:
        return session.query(CustomImage).filter_by(user_id=user.id, catalog_lang=lang, card_id=card_id).one_or_none()

    @router.put("/custom-images/{lang}/{card_id}")
    async def put_custom_image(lang: str, card_id: str, request: Request, user: User = Depends(current_user),
                               session: Session = Depends(db), c=Depends(container)) -> dict[str, Any]:
        """Corpo: la foto (image/jpeg, image/png, image/webp) oppure JSON {"url": "https://..."}."""
        kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
        body = await request.body()
        if len(body) > MAX_BYTES:
            raise HTTPException(413, "Foto troppo grande (massimo 1,5 MB)")
        url = data = media = None
        if kind == "application/json":
            try:
                url = str(json.loads(body or b"{}").get("url", "")).strip()
            except (ValueError, AttributeError):
                raise HTTPException(422, "Richiesta non valida") from None
            if not valid_url(url):
                raise HTTPException(422, "Serve un indirizzo https:// valido")
        else:
            media = sniff(body)
            if media is None:
                raise HTTPException(415, "Formato non supportato: usa una foto JPEG, PNG o WebP")
            data = body
        if await c.catalog.get_card(lang, card_id) is None:
            raise HTTPException(404, "Carta non trovata")
        row = row_for(session, user, lang, card_id)
        if row is None:
            row = CustomImage(user_id=user.id, catalog_lang=lang, card_id=card_id, token=secrets.token_hex(16))
            session.add(row)
        row.url, row.data, row.content_type, row.updated_at = url, data, media, utcnow()
        if data is not None:
            row.token = secrets.token_hex(16)  # indirizzo nuovo: nessuna copia vecchia nella cache del telefono
        session.commit()
        return {"image": image_url(row)}

    @router.delete("/custom-images/{lang}/{card_id}")
    def delete_custom_image(lang: str, card_id: str, user: User = Depends(current_user),
                            session: Session = Depends(db)) -> dict[str, Any]:
        row = row_for(session, user, lang, card_id)
        if row is not None:
            session.delete(row)
            session.commit()
        return {"ok": True}

    @router.get("/custom-images/file/{token}")
    def get_custom_image(token: str, user: User = Depends(current_user), session: Session = Depends(db)) -> Response:
        """Serve la foto caricata a chi ha fatto l'accesso (anche agli amici che guardano la collezione)."""
        row = session.query(CustomImage).filter_by(token=token).one_or_none()
        if row is None or row.data is None:
            raise HTTPException(404, "Foto non trovata")
        return Response(row.data, media_type=row.content_type or "image/jpeg",
                        headers={"Cache-Control": "private, max-age=31536000, immutable",
                                 "X-Content-Type-Options": "nosniff"})
