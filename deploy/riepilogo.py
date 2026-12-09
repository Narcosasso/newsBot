#!/usr/bin/env python3
"""Riepilogo del deploy da approvare (deploy.yml, job «riepilogo», prima dell'approvazione dell'ambiente production).

    python3 deploy/riepilogo.py <commit in produzione | ""> <commit nuovo>

Scrive nel riepilogo del run (GITHUB_STEP_SUMMARY) cosa si sta approvando: PR incluse, migrazioni, rischi
segnalati dal revisore nelle review delle PR, controlli dopo il deploy.

La pagina del run è pubblica: qui finiscono solo titoli delle PR, nomi dei file di migrazione e testo delle
review (già pubbliche), mai dati del database o segreti. Solo libreria standard.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request
from dataclasses import dataclass, field

REVIEWER = "github-actions[bot]"
RISKS_START, RISKS_END = "<!-- rischi-deploy -->", "<!-- /rischi-deploy -->"
PR_RE = re.compile(r"\(#(\d+)\)\s*$")


@dataclass
class Summary:
    prev: str
    new: str
    commits: list[str] = field(default_factory=list)          # titoli, dal più vecchio
    prs: list[int] = field(default_factory=list)
    migrations: list[str] = field(default_factory=list)
    risks: dict[int, list[str]] = field(default_factory=dict)  # PR -> rischi segnalati dal revisore
    unreviewed: list[int] = field(default_factory=list)       # PR senza review del revisore


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def collect(prev: str, new: str) -> Summary:
    s = Summary(prev=prev, new=new)
    known = bool(prev) and subprocess.run(["git", "cat-file", "-e", f"{prev}^{{commit}}"],
                                          capture_output=True).returncode == 0
    span = f"{prev}..{new}" if known else f"{new}~1..{new}"
    s.commits = [line for line in git("log", "--reverse", "--format=%s", span).splitlines() if line.strip()]
    s.prs = [int(m.group(1)) for c in s.commits if (m := PR_RE.search(c))]
    base = prev if known else f"{new}~1"
    s.migrations = [p for p in git("diff", "--name-only", base, new, "--", "migrations/versions").splitlines()
                    if p.endswith(".py")]
    if not known:
        s.prev = ""
    return s


def extract_risks(body: str) -> list[str]:
    """Righe "- …" fra i segnaposto dei rischi nella review del revisore."""
    if RISKS_START not in body:
        return []
    part = body.split(RISKS_START, 1)[1].split(RISKS_END, 1)[0]
    return [line.strip()[2:].strip() for line in part.splitlines() if line.strip().startswith("- ")]


def fetch_reviews(repo: str, pr: int, token: str) -> list[dict]:
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/pulls/{pr}/reviews?per_page=100",
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "User-Agent": "cardbot-deploy"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())


def add_risks(s: Summary, repo: str, token: str) -> None:
    for pr in s.prs:
        try:
            reviews = [r for r in fetch_reviews(repo, pr, token) if (r.get("user") or {}).get("login") == REVIEWER]
        except Exception:   # rete, timeout, risposta strana: il riepilogo non deve mai fermare il deploy
            reviews = []
        if not reviews:
            s.unreviewed.append(pr)
            continue
        s.risks[pr] = extract_risks(reviews[-1].get("body") or "")


def after_checks(s: Summary) -> list[str]:
    checks = ["Automatico: /health, pagina dell'app, manifest, service worker e API privata (401) sull'URL vero; "
              "se qualcosa fallisce il traffico torna alla revisione precedente e ti arriva una notifica.",
              "Claude, con l'account in sola lettura: errori nei log del servizio nei 30 minuti dopo il deploy "
              "e il prossimo giro del job cardbot-poll."]
    if s.migrations:
        checks.append("Migrazioni: backup Neon creato prima; dopo, /health conferma lo schema alla versione nuova.")
    return checks


def markdown(s: Summary, repo: str) -> str:
    out = ["## Cosa stai approvando", ""]
    span = f"`{s.prev[:7]}` → `{s.new[:7]}`" if s.prev else f"`{s.new[:7]}` (commit in produzione non noto)"
    out.append(f"Produzione: {span}")
    out += ["", "### PR incluse"]
    out += [f"- {c}" for c in s.commits] or ["- (nessun commit nuovo)"]
    out += ["", "### Migrazioni del database"]
    out += ([f"- Sì: `{m.rsplit('/', 1)[-1]}`" for m in s.migrations] + ["- Backup Neon automatico prima di applicarle"]
            if s.migrations else ["- No"])
    out += ["", "### Rischi segnalati dal revisore"]
    any_risk = False
    for pr in s.prs:
        for r in s.risks.get(pr, []):
            out.append(f"- #{pr}: {r}")
            any_risk = True
    for pr in s.unreviewed:
        out.append(f"- #{pr}: **nessuna review del revisore automatico**")
        any_risk = True
    if not any_risk:
        out.append("- Nessuno")
    out += ["", "### Controlli dopo il deploy"] + [f"- {c}" for c in after_checks(s)]
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("uso: riepilogo.py <commit in produzione> <commit nuovo>", file=sys.stderr)
        return 2
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    s = collect(argv[0], argv[1])
    token = os.environ.get("GH_TOKEN", "")
    if token and repo:
        add_risks(s, repo, token)
    text = markdown(s, repo)
    print(text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
