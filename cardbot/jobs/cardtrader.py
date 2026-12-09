"""CardTrader: mappa carta -> blueprint (e, dal job dei prezzi, letture del marketplace).

  python -m cardbot.jobs.cardtrader            # aggiorna la mappa (a blocchi) e mostra le carte senza corrispondenza
  python -m cardbot.jobs.cardtrader --report   # solo l'elenco delle carte senza corrispondenza, nessuna richiesta

Solo chiamate GET: il token dà accesso completo all'account.
"""

from __future__ import annotations

import argparse
import asyncio
import logging

from sqlalchemy.orm import Session, sessionmaker

from cardbot.db import CtExpansion
from cardbot.prices.cardtrader import CardTraderClient
from cardbot.prices.ct_catalog import CatalogReport, sync_catalog, unmatched_cards

log = logging.getLogger("cardbot.cardtrader")


def unmatched_report(sessions: sessionmaker[Session]) -> str:
    with sessions() as session:
        total = session.query(CtExpansion).count()
        pending = session.query(CtExpansion).filter(CtExpansion.synced_at.is_(None)).count()
        missing = unmatched_cards(session)
    lines = []
    if total == 0:
        lines.append("Mappa CardTrader non ancora creata: l'elenco qui sotto non è significativo.")
    elif pending:
        lines.append(f"Mappa CardTrader in costruzione: {total - pending}/{total} espansioni lette. "
                     "Alcune carte potrebbero trovare corrispondenza ai prossimi giri.")
    if not missing:
        lines.append("Tutte le carte hanno un blueprint CardTrader.")
        return "\n".join(lines)
    lines.append(f"Carte senza corrispondenza su CardTrader: {len(missing)}")
    for u in missing:
        pid = f"Cardmarket {u.id_product}" if u.id_product else "senza prodotto Cardmarket"
        lines.append(f"  • [{u.where}] {u.name} ({u.catalog_lang}/{u.card_id}, {pid}): {u.reason}")
    return "\n".join(lines)


def catalog_summary(r: CatalogReport) -> str:
    text = (f"CardTrader: {len(r.synced)} espansioni lette ({r.blueprints} carte collegate a Cardmarket), "
            f"{r.pending} ancora da leggere su {r.expansions}")
    return text + (f", errori: {'; '.join(r.errors)}" if r.errors else "")


async def run_catalog(sessions: sessionmaker[Session], client: CardTraderClient) -> CatalogReport:
    with sessions() as session:
        return await sync_catalog(session, client)


def main(argv: list[str] | None = None) -> int:
    from cardbot.config import get_settings
    from cardbot.db import make_engine, make_session_factory

    parser = argparse.ArgumentParser(prog="cardbot.jobs.cardtrader")
    parser.add_argument("--report", action="store_true", help="solo l'elenco delle carte senza corrispondenza")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    s = get_settings()
    sessions = make_session_factory(make_engine(s.database_url))
    if not args.report:
        if not s.cardtrader_token:
            print("CARDTRADER_TOKEN mancante: niente da fare.")
            return 1
        print(catalog_summary(asyncio.run(run_catalog(sessions, CardTraderClient(s.cardtrader_token)))))
    print(unmatched_report(sessions))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
