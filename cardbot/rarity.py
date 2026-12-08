"""Rarità in italiano (TCGdex le dà in inglese). Stessa tabella dell'app (web/src/format.ts): un test le confronta."""

from __future__ import annotations

RARITY_IT: dict[str, str] = {
    "common": "Comune", "uncommon": "Non comune", "rare": "Rara", "rare holo": "Rara holo",
    "holo rare": "Rara holo", "double rare": "Doppia rara", "ultra rare": "Ultra rara",
    "illustration rare": "Rara illustrazione", "special illustration rare": "Rara illustrazione speciale",
    "hyper rare": "Iper rara", "mega hyper rare": "Mega iper rara", "secret rare": "Rara segreta",
    "shiny rare": "Rara cromatica", "shiny ultra rare": "Ultra rara cromatica", "ace spec rare": "Rara ASSO TATTICO",
    "radiant rare": "Rara lucente", "rare holo v": "Rara holo V", "holo rare v": "Rara holo V",
    "rare holo vmax": "Rara holo VMAX", "holo rare vmax": "Rara holo VMAX", "rare holo vstar": "Rara holo V ASTRO",
    "holo rare vstar": "Rara holo V ASTRO", "full art trainer": "Allenatore full art", "promo": "Promo",
    "rare prime": "Rara PRIME", "legend": "LEGGENDA", "none": "",
}


def rarity_it(value: str | None) -> str:
    """Nome italiano della rarità; quelle che non conosciamo restano in inglese con l'iniziale maiuscola."""
    if not value:
        return ""
    return RARITY_IT.get(value.strip().lower(), value[:1].upper() + value[1:])
