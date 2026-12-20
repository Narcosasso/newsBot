"""Rapporto sulle carte senza foto nel catalogo (solo lettura)."""

from __future__ import annotations

from dataclasses import dataclass, field

from cardbot.catalog.base import Catalog


@dataclass
class SetRow:
    lang: str
    set_id: str
    name: str
    missing: int
    total: int


@dataclass
class LangReport:
    lang: str
    rows: list[SetRow] = field(default_factory=list)
    missing: int = 0
    total: int = 0


async def image_report(catalog: Catalog, langs: list[str]) -> list[LangReport]:
    reports: list[LangReport] = []
    for lang in langs:
        rep = LangReport(lang)
        for s in await catalog.list_sets(lang):
            sid = s.get("id")
            if not sid:
                continue
            full = await catalog.get_set(lang, sid)
            if not full:
                continue
            cards = full.get("cards") or []
            missing = sum(1 for c in cards if not c.get("image"))
            rep.missing += missing
            rep.total += len(cards)
            if missing:
                rep.rows.append(SetRow(lang, sid, full.get("name") or s.get("name") or sid, missing, len(cards)))
        rep.rows.sort(key=lambda r: (-r.missing, r.set_id))
        reports.append(rep)
    return reports


def format_report(reports: list[LangReport]) -> str:
    lines: list[str] = []
    for rep in reports:
        for r in rep.rows:
            lines.append(f"{r.lang}  {r.set_id}  {r.name}  {r.missing}/{r.total}")
        lines.append(f"TOTALE {rep.lang}: {rep.missing}/{rep.total} carte senza foto")
    return "\n".join(lines)
