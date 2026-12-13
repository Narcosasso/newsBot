#!/usr/bin/env python3
"""Riepilogo delle ultime 24 ore di produzione per il ruolo Operazioni, senza segreti né dati degli utenti.

Uso (nel workflow operazioni.yml, dopo i comandi gcloud dell'account in sola lettura):

    python3 deploy/operazioni.py <cartella-con-i-json> <riepilogo.md>

Legge logs.json (gcloud logging read), service.json (gcloud run services describe) e executions.json
(gcloud run jobs executions list). Il modello vede SOLO il riepilogo scritto qui:
- dal servizio prende revisioni, traffico e condizioni, mai la configurazione (variabili d'ambiente comprese);
- i messaggi dei log sono raggruppati e ripuliti (testo tra virgolette, email, numeri, token, URL, IP, ID lunghi
  diventano segnaposto). I nomi scritti fuori dalle virgolette non si riconoscono: il modello ha l'istruzione di non
  copiare mai righe di log, e prima di pubblicare c'è il filtro di ufficio.py;
- le richieste HTTP diventano conteggi per stato, metodo e percorso generalizzato, senza query né parametri.
Solo libreria standard.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

MAX_MSG = 300           # caratteri per messaggio raggruppato
MAX_GROUPS = 25         # gruppi di messaggi per livello
MAX_CHARS = 30_000      # tetto del riepilogo

_REDACTIONS = [
    # Testo libero tra virgolette (messaggi degli utenti, nomi di carte e persone nei log): via per intero.
    (re.compile(r"'[^'\n]{1,500}'|\"[^\"\n]{1,500}\"|«[^»\n]{1,500}»"), "<testo>"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
    (re.compile(r"\b[a-z][a-z0-9+.-]*://([^/\s?#:@]+@)?([^/\s?#:]+)[^\s\"'<>]*", re.I), r"<url \2>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<ip>"),
    (re.compile(r"(?i)\b(bearer|token|key|secret|password|pin|authorization|cookie|session)\b([\"']?\s*[:=]\s*)\S+"),
     r"\1\2<rimosso>"),
    (re.compile(r"\+?\d[\d \-]{6,}\d"), "<numero>"),
    (re.compile(r"\b[A-Za-z0-9_\-]{24,}\b"), "<token>"),
    (re.compile(r"\b[0-9a-f]{12,}\b", re.I), "<id>"),
]


def redact(text: str) -> str:
    """Toglie dal testo tutto ciò che potrebbe identificare un utente o valere come credenziale."""
    text = " ".join(str(text).split())
    for rx, repl in _REDACTIONS:
        text = rx.sub(repl, text)
    return text[:MAX_MSG] + (" […]" if len(text) > MAX_MSG else "")


def path_template(url: str) -> str:
    """/api/cards/en/sv1-25?x=1 → /api/cards/en/:x  (segmenti con cifre o lunghi diventano :x)."""
    path = re.sub(r"^[a-z]+://[^/]+", "", url or "", flags=re.I).split("?")[0].split("#")[0] or "/"
    segs = []
    for seg in path.split("/")[1:6]:
        segs.append(":x" if (re.search(r"\d", seg) or len(seg) > 20 or "@" in seg or "%" in seg) else seg)
    return "/" + "/".join(segs) + ("/…" if path.count("/") > 5 else "")


def _message(entry: dict) -> str:
    if entry.get("textPayload"):
        return entry["textPayload"]
    payload = entry.get("jsonPayload") or {}
    for key in ("message", "msg", "error", "event"):
        if payload.get(key):
            return str(payload[key])
    proto = entry.get("protoPayload") or {}
    return str(proto.get("status", {}).get("message") or proto.get("methodName") or "")


def _where(entry: dict) -> str:
    res = entry.get("resource") or {}
    labels = res.get("labels") or {}
    if res.get("type") == "cloud_run_job":
        return f"job {labels.get('job_name', '?')}"
    return f"servizio {labels.get('service_name', '?')}"


def summarize_logs(entries: list[dict]) -> list[str]:
    groups: dict[tuple[str, str, str], list[str]] = {}
    http: Counter = Counter()
    for e in entries:
        req = e.get("httpRequest")
        if req and req.get("status"):
            http[(int(req["status"]), req.get("requestMethod", "?"), path_template(req.get("requestUrl", "")))] += 1
            continue
        msg = redact(_message(e))
        if not msg:
            continue
        key = (e.get("severity", "DEFAULT"), _where(e), msg)
        groups.setdefault(key, []).append(e.get("timestamp", ""))

    out = ["## Log (WARNING e oltre, richieste con errore)", ""]
    for livello in ("EMERGENCY", "ALERT", "CRITICAL", "ERROR", "WARNING"):
        sel = sorted(((k, v) for k, v in groups.items() if k[0] == livello), key=lambda kv: -len(kv[1]))
        if not sel:
            continue
        out.append(f"### {livello} ({sum(len(v) for _, v in sel)} righe, {len(sel)} messaggi diversi)")
        for (_, where, msg), times in sel[:MAX_GROUPS]:
            times = sorted(t for t in times if t)
            quando = f"{times[0][:16]} → {times[-1][:16]}" if times else "?"
            out.append(f"- {len(times) or 1}× [{where}] {quando} UTC: {msg}")
        if len(sel) > MAX_GROUPS:
            out.append(f"- … altri {len(sel) - MAX_GROUPS} messaggi diversi")
        out.append("")
    if http:
        out.append("### Richieste HTTP con errore (stato, metodo, percorso generalizzato)")
        out += [f"- {n}× {s} {m} {p}" for (s, m, p), n in http.most_common(30)]
        out.append("")
    if len(out) == 2:
        out.append("Nessuna riga di livello WARNING o superiore.")
    return out


def summarize_service(svc: dict) -> list[str]:
    st = svc.get("status") or {}
    out = ["## Servizio", "",
           f"- Ultima revisione creata: {st.get('latestCreatedRevisionName', '?')}",
           f"- Ultima revisione pronta: {st.get('latestReadyRevisionName', '?')}"]
    for t in st.get("traffic") or []:
        out.append(f"- Traffico: {t.get('percent', 0)}% → {t.get('revisionName', '?')}"
                   + (f" (tag {t['tag']})" if t.get("tag") else ""))
    for c in st.get("conditions") or []:
        riga = f"- Condizione {c.get('type')}: {c.get('status')}"
        if c.get("status") != "True":
            riga += f" ({c.get('reason', '')}: {redact(c.get('message', ''))})"
        out.append(riga)
    return out + [""]


def summarize_executions(execs: list[dict]) -> list[str]:
    out = ["## Esecuzioni del job (ultime)", ""]
    if not execs:
        return out + ["- nessuna esecuzione nelle ultime 24 ore", ""]
    for ex in execs:
        meta, st = ex.get("metadata") or {}, ex.get("status") or {}
        done = next((c for c in st.get("conditions") or [] if c.get("type") == "Completed"), {})
        esito = {"True": "riuscita", "False": "FALLITA"}.get(done.get("status"), "in corso o sconosciuta")
        riga = (f"- {meta.get('name', '?')}: {esito}, avviata {str(meta.get('creationTimestamp', '?'))[:16]}, "
                f"finita {str(st.get('completionTime', '-'))[:16]}, task riusciti {st.get('succeededCount', 0)}, "
                f"falliti {st.get('failedCount', 0)}")
        if done.get("status") == "False":
            riga += f" ({done.get('reason', '')}: {redact(done.get('message', ''))})"
        out.append(riga)
    return out + [""]


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8") or "null") or default
    except (OSError, ValueError):
        return None


def build(folder: Path) -> str:
    out = ["# Produzione, ultime 24 ore", ""]
    errori = (folder / "errori.txt").read_text(encoding="utf-8").split("\n") if (folder / "errori.txt").exists() else []
    errori = [e for e in errori if e.strip()]
    if errori:
        out += ["## Raccolta incompleta", ""] + [f"- non riuscito: {redact(e)}" for e in errori] + [""]
    svc = _load(folder / "service.json", {})
    out += summarize_service(svc) if svc is not None else ["## Servizio", "", "- dati non leggibili", ""]
    execs = _load(folder / "executions.json", [])
    out += summarize_executions(execs) if execs is not None else ["## Job", "", "- dati non leggibili", ""]
    logs = _load(folder / "logs.json", [])
    out += summarize_logs(logs) if logs is not None else ["## Log", "", "- dati non leggibili"]
    text = "\n".join(out) + "\n"
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "\n[… riepilogo tagliato]\n"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    Path(argv[1]).write_text(build(Path(argv[0])), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
