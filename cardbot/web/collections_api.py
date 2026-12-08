"""API delle collezioni: elenco, dettaglio con valore e storico, import da file, aggiunta dalla scheda carta."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import date
from typing import Any, Callable

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from cardbot import images
from cardbot.collections.checklist import ChecklistError, ChecklistImporter, ChecklistPlan, parse_checklist
from cardbot.collections.importer import CollectionImporter, ImportFormatError, parse_export
from cardbot.collections.service import (
    apply_checklist, apply_plan, collection_totals, find_copy, get_or_create_collection, owned_card_ids,
    purchase_totals,
    record_value, refresh_items, today, upsert_item, value_history,
)
from cardbot.accounts import wishlist_of
from cardbot.db import Collection, CollectionItem, CollectionValue, User
from cardbot.langs import LANGS, NAMES_IT
from cardbot.rarity import rarity_it
from cardbot.web.custom_images import apply_custom

MAX_IMPORT_BYTES = 5 * 1024 * 1024
VARIANTS = ("normal", "holo", "reverse")


class CollectionBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ItemBody(BaseModel):
    collection_id: int | None = None
    card_id: str = Field(max_length=64)
    catalog_lang: str = Field(max_length=8)
    variant: str = Field(max_length=16)
    lang: str = Field(max_length=8)
    quantity: int = Field(ge=0, le=999)
    wishlist: bool = False   # True: nella lista desideri (lang "any" = qualsiasi lingua)
    # Quale copia (righe diverse per condizione e gradazione); se mancano: NM non gradata.
    condition: str = "NM"
    grading_company: str | None = None
    grade: str | None = None


class ChecklistBody(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    wish: bool = True            # carte che mancano -> lista desideri
    own: bool = True             # carte che hai -> collezione
    lang: str = Field(default="it", max_length=8)
    collection_id: int | None = None


CONDITIONS = ("MT", "NM", "EX", "GD", "LP", "PL", "PO")   # scala di Cardmarket
CONDITION_IT = {"MT": "Mint", "NM": "Near Mint", "EX": "Excellent", "GD": "Good", "LP": "Light Played",
                "PL": "Played", "PO": "Poor"}
GRADERS = ("PSA", "BGS", "CGC", "SGC", "ACE", "TAG", "PCA")
GRADE_RE = re.compile(r"^(10|[1-9](\.5)?)$")


class DetailsBody(BaseModel):
    """Dettagli della copia posseduta. Si mandano tutti insieme: un campo vuoto toglie il dato."""
    condition: str = "NM"
    grading_company: str | None = None
    grade: str | None = None
    purchase_price: float | None = Field(default=None, ge=0, le=1_000_000)
    purchase_date: date | None = None
    # Solo alcune copie della riga (es. ne hai 3 e ne fai gradare 1): passano in una riga a parte.
    copies: int | None = Field(default=None, ge=1, le=999)


class TargetBody(BaseModel):
    target_price: float | None = Field(default=None, ge=0, le=100000)


def item_json(i: CollectionItem) -> dict[str, Any]:
    return {
        "id": i.id, "collection_id": i.collection_id, "card_id": i.card_id, "catalog_lang": i.catalog_lang,
        "name": i.name, "set_id": i.set_id, "set_name": i.set_name, "number_label": i.number_label,
        "image": images.sized(i.image, "low") if images.is_scrydex(i.image) else i.image, "rarity": i.rarity, "variant": i.variant, "variant_label": i.variant_label,
        "lang": i.lang, "quantity": i.quantity, "unit_price": i.unit_price,
        "total": round(i.unit_price * i.quantity, 2) if i.unit_price is not None else None,
        "needs_review": i.needs_review, "added_at": i.added_at.isoformat() if i.added_at else None,
        "dex_ids": [int(n) for n in (i.dex_ids or "").split(",") if n], "target_price": i.target_price,
        "condition": i.condition or "NM", "grading_company": i.grading_company or None, "grade": i.grade or None,
        "purchase_price": i.purchase_price,
        "purchase_date": i.purchase_date.isoformat() if i.purchase_date else None,
    }


VARIANT_IT = {"normal": "Normale", "holo": "Holo", "reverse": "Reverse holo"}
EXPORT_COLUMNS = ("Nome", "Espansione", "Codice set", "Numero", "Totale set", "Lingua", "Variante", "Condizione",
                  "Gradazione", "Quantità", "Prezzo unitario (€)", "Valore (€)", "Prezzo d'acquisto (€)",
                  "Acquistata il", "Rarità", "Da verificare", "Aggiunta il", "ID carta")


def _it_number(x: float | None) -> str:
    return "" if x is None else f"{x:.2f}".replace(".", ",")


def export_csv(col: Collection) -> str:
    """CSV per Excel in italiano: separatore ";", decimali con la virgola, UTF-8 con BOM. Numero e totale del set
    stanno in due colonne: "5/15" in una cella Excel lo trasformerebbe in una data."""
    out = io.StringIO()
    out.write("\ufeff")
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(EXPORT_COLUMNS)
    for i in sorted(col.items, key=lambda i: ((i.set_name or "").lower(), i.number_label or "", i.name.lower())):
        number, _, total = (i.number_label or "").partition("/")
        w.writerow([
            i.name, i.set_name or "", i.set_id or "", number, total,
            NAMES_IT.get(i.lang, "Qualsiasi" if i.lang == "any" else i.lang), i.variant_label or VARIANT_IT.get(i.variant, i.variant),
            CONDITION_IT.get(i.condition or "NM", i.condition),
            f"{i.grading_company} {i.grade}" if i.grading_company else "",
            i.quantity, _it_number(i.unit_price),
            _it_number(i.unit_price * i.quantity if i.unit_price is not None else None),
            _it_number(i.purchase_price), i.purchase_date.isoformat() if i.purchase_date else "",
            rarity_it(i.rarity), "sì" if i.needs_review else "", i.added_at.date().isoformat() if i.added_at else "",
            i.card_id,
        ])
    return out.getvalue()


def copy_identity(condition: str, grading_company: str | None, grade: str | None) -> tuple[str, str, str]:
    """Condizione, casa e voto validati e normalizzati ("" = non gradata). HTTPException 422 se non validi."""
    company = (grading_company or "").strip().upper()
    grade_ = (grade or "").strip().replace(",", ".")
    if condition not in CONDITIONS:
        raise HTTPException(422, "Condizione non valida")
    if company and company not in GRADERS:
        raise HTTPException(422, "Casa di gradazione non valida")
    if bool(company) != bool(grade_):
        raise HTTPException(422, "Per una carta gradata servono sia la casa sia il voto")
    if grade_ and not GRADE_RE.match(grade_):
        raise HTTPException(422, "Voto non valido: da 1 a 10, anche con il mezzo punto")
    return condition, company, grade_


def add_collection_routes(router: APIRouter, current_user: Callable, db: Callable, container: Callable) -> None:

    def owned(session: Session, user: User, collection_id: int) -> Collection:
        col = session.get(Collection, collection_id)
        if col is None or col.user_id != user.id:
            raise HTTPException(404, "Collezione non trovata")
        return col

    def default_collection(session: Session, user: User) -> Collection:
        first = (session.query(Collection).filter_by(user_id=user.id, kind="collection")
                 .order_by(Collection.id).first())
        return first or get_or_create_collection(session, user, "La mia collezione")

    @router.get("/collections")
    def list_collections(user: User = Depends(current_user), session: Session = Depends(db)) -> dict[str, Any]:
        out = []
        for col in session.query(Collection).filter_by(user_id=user.id).order_by(Collection.id).all():
            out.append({"id": col.id, "name": col.name, "kind": col.kind, "visibility": col.visibility,
                        "show_values": col.show_values, **collection_totals(col.items)})
        return {"collections": out}

    @router.post("/collections")
    def create_collection(body: CollectionBody, user: User = Depends(current_user),
                          session: Session = Depends(db)) -> dict[str, Any]:
        col = get_or_create_collection(session, user, body.name.strip())
        session.commit()
        return {"id": col.id, "name": col.name}

    @router.patch("/collections/{collection_id}")
    def rename_collection(collection_id: int, body: CollectionBody, user: User = Depends(current_user),
                          session: Session = Depends(db)) -> dict[str, Any]:
        col = owned(session, user, collection_id)
        col.name = body.name.strip()
        session.commit()
        return {"id": col.id, "name": col.name}

    @router.delete("/collections/{collection_id}")
    def delete_collection(collection_id: int, user: User = Depends(current_user),
                          session: Session = Depends(db)) -> dict[str, Any]:
        col = owned(session, user, collection_id)
        session.query(CollectionValue).filter_by(collection_id=col.id).delete()
        session.delete(col)
        session.commit()
        return {"ok": True}

    @router.get("/collections/{collection_id}")
    def get_collection(collection_id: int, user: User = Depends(current_user),
                       session: Session = Depends(db)) -> dict[str, Any]:
        col = owned(session, user, collection_id)
        history = value_history(session, col.items)
        items = sorted(col.items, key=lambda i: -(i.unit_price or 0) * i.quantity)
        return {"id": col.id, "name": col.name, "kind": col.kind, "visibility": col.visibility,
                "show_values": col.show_values, **collection_totals(col.items),
                "history": history["points"], "history_estimated": history["estimated_cards"],
                "history_estimated_until": history["estimated_until"],
                "purchase": purchase_totals(col.items),
                "items": apply_custom(session, user.id, with_symbols(session, [item_json(i) for i in items])),
                "pending_prices": sum(1 for i in col.items if i.price_updated_at is None)}

    @router.get("/collections/{collection_id}/export.csv")
    def export_collection(collection_id: int, user: User = Depends(current_user),
                          session: Session = Depends(db)) -> Response:
        col = owned(session, user, collection_id)
        name = re.sub(r"[^A-Za-z0-9\- ]+", "", col.name).strip().replace(" ", "-") or "collezione"
        return Response(export_csv(col), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="pokevault-{name}.csv"'})

    @router.post("/collections/{collection_id}/refresh")
    def refresh_collection(collection_id: int, tasks: BackgroundTasks, user: User = Depends(current_user),
                           session: Session = Depends(db), c=Depends(container)) -> dict[str, Any]:
        col = owned(session, user, collection_id)
        ids = [i.id for i in col.items]
        tasks.add_task(refresh_items, c.sessions, c.catalog, ids)
        return {"ok": True, "items": len(ids)}

    @router.post("/collections/import")
    async def import_collection(request: Request, tasks: BackgroundTasks, name: str | None = None,
                                user: User = Depends(current_user), session: Session = Depends(db),
                                c=Depends(container)) -> dict[str, Any]:
        raw = await request.body()
        if not raw or len(raw) > MAX_IMPORT_BYTES:
            raise HTTPException(413, "File mancante o troppo grande (massimo 5 MB).")
        try:
            data = json.loads(raw)
            collection_name, rows = parse_export(data)
        except (ValueError, ImportFormatError) as exc:
            msg = str(exc) if isinstance(exc, ImportFormatError) else "Il file non è un JSON valido."
            raise HTTPException(422, msg) from exc
        plan = await CollectionImporter(c.catalog).plan(collection_name, rows)
        report = apply_plan(session, user, plan, (name or "").strip() or None)
        # Immagini e prezzi si completano dopo la risposta: una richiesta al catalogo per carta.
        tasks.add_task(refresh_items, c.sessions, c.catalog, report.item_ids)
        return {"collection_id": report.collection_id, "collection_name": report.collection_name,
                "imported": report.imported, "cards": report.cards, "review": report.review,
                "unmatched": report.unmatched}

    async def checklist_plan(text: str, c: Any) -> ChecklistPlan:
        try:
            return await ChecklistImporter(c.catalog).plan(parse_checklist(text))
        except ChecklistError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/collections/checklist/preview")
    async def checklist_preview(body: ChecklistBody, user: User = Depends(current_user),
                                session: Session = Depends(db), c=Depends(container)) -> dict[str, Any]:
        """Cosa farebbe l'import della lista, senza salvare nulla."""
        plan = await checklist_plan(body.text, c)
        have = owned_card_ids(session, user)
        listed = [m.card["id"] for m in plan.matched]
        rest = [card["id"] for card, _ in plan.rest]
        langs = [i.lang for col in session.query(Collection).filter_by(user_id=user.id, kind="collection")
                 for i in col.items]
        return {
            "kind": plan.checklist.kind, "set_name": plan.sets[0].get("name"),
            "sets": [{"id": s["id"], "name": s.get("name")} for s in plan.sets],
            "listed": len(listed), "listed_have": sum(1 for i in listed if i in have),
            "rest": len(rest), "rest_have": sum(1 for i in rest if i in have),
            "review": [{"line": m.row.line, "card_id": m.card["id"], "name": m.card.get("name"),
                        "set_name": m.set_name} for m in plan.matched if m.by_name],
            "unmatched": [{"line": r.line, "reason": why} for r, why in plan.unmatched],
            "lang": max(set(langs), key=langs.count) if langs else "it",
        }

    @router.post("/collections/checklist")
    async def checklist_import(body: ChecklistBody, tasks: BackgroundTasks, user: User = Depends(current_user),
                               session: Session = Depends(db), c=Depends(container)) -> dict[str, Any]:
        if body.lang not in LANGS:
            raise HTTPException(422, "Lingua non valida")
        plan = await checklist_plan(body.text, c)
        col = owned(session, user, body.collection_id) if body.collection_id else default_collection(session, user)
        if col.kind == "wishlist":
            raise HTTPException(422, "Scegli una collezione, non la lista desideri")
        report = apply_checklist(session, user, plan, col, wish=body.wish, own=body.own, lang=body.lang)
        tasks.add_task(refresh_items, c.sessions, c.catalog, report.item_ids)
        return {"collection_id": report.collection_id, "collection_name": report.collection_name,
                "wished": report.wished, "owned": report.owned, "skipped": report.skipped}

    @router.put("/collection-items")
    async def put_item(body: ItemBody, user: User = Depends(current_user), session: Session = Depends(db),
                       c=Depends(container)) -> dict[str, Any]:
        if body.variant not in VARIANTS or not (body.lang in LANGS or (body.wishlist and body.lang == "any")):
            raise HTTPException(422, "Variante o lingua non valida")
        if body.wishlist:
            col = wishlist_of(session, user)
        else:
            col = owned(session, user, body.collection_id) if body.collection_id else default_collection(session, user)
        card = await c.catalog.get_card(body.catalog_lang, body.card_id)
        if card is None:
            raise HTTPException(404, "Carta non trovata")
        condition, company, grade = copy_identity(body.condition, body.grading_company, body.grade)
        existing = find_copy(session, col.id, card_id=body.card_id, catalog_lang=body.catalog_lang,
                             variant=body.variant, lang=body.lang, condition=condition, grading_company=company,
                             grade=grade)
        if body.quantity == 0:
            if existing is not None:
                session.delete(existing)
                session.flush()
                record_value(session, col.id)
                session.commit()
            return {"item": None, "owned": owned_for(session, user, body.card_id, body.catalog_lang)}
        item = upsert_item(session, col, card_id=body.card_id, catalog_lang=body.catalog_lang,
                           variant=body.variant, lang=body.lang, quantity=body.quantity,
                           name=card.get("name", ""), source="app", condition=condition,
                           grading_company=company, grade=grade)
        item.needs_review = False
        session.commit()
        item_id = item.id
        await refresh_items(c.sessions, c.catalog, [item_id])  # una sola carta: prezzo subito
        session.expire_all()
        return {"item": item_json(session.get(CollectionItem, item_id)),
                "owned": owned_for(session, user, body.card_id, body.catalog_lang)}

    @router.patch("/collection-items/{item_id}/target")
    def set_target(item_id: int, body: TargetBody, user: User = Depends(current_user),
                   session: Session = Depends(db)) -> dict[str, Any]:
        """Lista desideri: avvisami quando il prezzo scende sotto questa cifra (None = niente avviso)."""
        item = session.get(CollectionItem, item_id)
        if item is None or item.collection.user_id != user.id:
            raise HTTPException(404, "Non trovato")
        item.target_price, item.target_notified_at = body.target_price, None
        session.commit()
        return {"item": item_json(item)}

    @router.patch("/collection-items/{item_id}/details")
    def set_details(item_id: int, body: DetailsBody, user: User = Depends(current_user),
                    session: Session = Depends(db)) -> dict[str, Any]:
        """Condizione, gradazione (casa e voto) e acquisto (prezzo per copia e data) della carta posseduta."""
        item = session.get(CollectionItem, item_id)
        if item is None or item.collection.user_id != user.id:
            raise HTTPException(404, "Non trovato")
        condition, company, grade = copy_identity(body.condition, body.grading_company, body.grade)
        if body.purchase_date is not None and not date(1996, 1, 1) <= body.purchase_date <= today():
            raise HTTPException(422, "Data d'acquisto non valida")
        if body.copies is not None and body.copies > item.quantity:
            raise HTTPException(422, f"Ne hai solo {item.quantity}")
        same = (condition, company, grade) == (item.condition, item.grading_company or "", item.grade or "")
        other = None if same else find_copy(
            session, item.collection_id, card_id=item.card_id, catalog_lang=item.catalog_lang, variant=item.variant,
            lang=item.lang, condition=condition, grading_company=company, grade=grade)
        if other is not None:
            raise HTTPException(409, "Hai già una riga per questa copia (stessa condizione e gradazione): "
                                     "cambia la quantità di quella")
        target = item
        if body.copies is not None and body.copies < item.quantity:
            if same:
                raise HTTPException(422, "Per separare alcune copie cambia la condizione o la gradazione")
            # Solo alcune copie: passano in una riga nuova con gli stessi dati della carta.
            item.quantity -= body.copies
            target = CollectionItem(**{c.key: getattr(item, c.key) for c in CollectionItem.__table__.columns
                                       if c.key not in ("id", "quantity", "added_at")}, quantity=body.copies)
            session.add(target)
        target.condition, target.grading_company, target.grade = condition, company, grade
        target.purchase_price = round(body.purchase_price, 2) if body.purchase_price is not None else None
        target.purchase_date = body.purchase_date
        session.commit()
        return {"item": item_json(target), "owned": owned_for(session, user, item.card_id, item.catalog_lang)}

    @router.post("/collection-items/{item_id}/confirm")
    def confirm_item(item_id: int, user: User = Depends(current_user),
                     session: Session = Depends(db)) -> dict[str, Any]:
        item = session.get(CollectionItem, item_id)
        if item is None or item.collection.user_id != user.id:
            raise HTTPException(404, "Non trovato")
        item.needs_review = False
        session.commit()
        return {"ok": True}

    @router.delete("/collection-items/{item_id}")
    def delete_item(item_id: int, user: User = Depends(current_user),
                    session: Session = Depends(db)) -> dict[str, Any]:
        item = session.get(CollectionItem, item_id)
        if item is None or item.collection.user_id != user.id:
            raise HTTPException(404, "Non trovato")
        cid = item.collection_id
        session.delete(item)
        session.flush()
        record_value(session, cid)
        session.commit()
        return {"ok": True}


def with_symbols(session: Session, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from cardbot.web.browse import set_symbols   # qui: browse importa già dalle collezioni
    symbols = set_symbols(session, {r["catalog_lang"] for r in rows})
    for r in rows:
        r["set_symbol"] = symbols.get((r["catalog_lang"], r["set_id"]))
    return rows


def owned_for(session: Session, user: User, card_id: str, catalog_lang: str) -> list[dict[str, Any]]:
    """Copie della carta che possiedi, in tutte le collezioni."""
    rows = (session.query(CollectionItem).join(Collection)
            .filter(Collection.user_id == user.id, CollectionItem.card_id == card_id,
                    CollectionItem.catalog_lang == catalog_lang).all())
    return apply_custom(session, user.id, [{**item_json(i), "collection_name": i.collection.name,
                                            "kind": i.collection.kind} for i in rows])
