"""Carte in collezione senza foto: elenco e, con --repair, nuova ricerca (catalogo, altra lingua, Scrydex).

    python -m cardbot.jobs.images            # solo elenco
    python -m cardbot.jobs.images --repair   # cerca di nuovo le foto mancanti, poi l'elenco di quelle rimaste

Su Cloud Run si lancia con il job, senza aspettare la notte:
    gcloud run jobs execute cardbot-poll --region europe-west1 --wait \
      --args=python,-m,cardbot.jobs.images,--repair
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from collections import Counter

from sqlalchemy.orm import Session, sessionmaker

from cardbot.collections.service import repair_missing_images
from cardbot.db import CollectionItem


def missing(sessions: sessionmaker[Session]) -> list[CollectionItem]:
    with sessions() as session:
        rows = (session.query(CollectionItem).filter(CollectionItem.image.is_(None))
                .order_by(CollectionItem.set_name, CollectionItem.card_id).all())
        session.expunge_all()
        return rows


def report(rows: list[CollectionItem]) -> str:
    """Una riga per carta (le stesse carte in più collezioni contano una volta) e il totale per set."""
    unique = {(i.catalog_lang, i.card_id): i for i in rows}
    lines = [f"Carte senza foto: {len(unique)} ({len(rows)} righe di collezione)"]
    for (lang, card_id), i in sorted(unique.items(), key=lambda x: ((x[1].set_name or ""), x[0][1])):
        lines.append(f"  {card_id:<16} {lang:<6} {i.name} · {i.set_name or '?'} {i.number_label or ''}".rstrip())
    by_set = Counter((i.set_name or "?") for i in unique.values())
    if by_set:
        lines.append("Per espansione: " + ", ".join(f"{name} {n}" for name, n in by_set.most_common()))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    from cardbot.catalog.tcgdex import TCGdexCatalog
    from cardbot.config import get_settings
    from cardbot.db import make_engine, make_session_factory

    parser = argparse.ArgumentParser(prog="cardbot.jobs.images")
    parser.add_argument("--repair", action="store_true", help="cerca di nuovo le foto mancanti")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    s = get_settings()
    sessions = make_session_factory(make_engine(s.database_url))
    before = missing(sessions)
    if args.repair:
        print(f"Prima: {len({(i.catalog_lang, i.card_id) for i in before})} carte senza foto "
              f"({len(before)} righe di collezione)")
        found = asyncio.run(repair_missing_images(sessions, TCGdexCatalog(s.tcgdex_base_url, s.tcgdex_max_rps),
                                                  limit=5000))
        print(f"Foto ritrovate: {found} righe")
    print(report(missing(sessions)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
