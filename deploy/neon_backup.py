#!/usr/bin/env python3
"""Backup del database prima delle migrazioni: un branch Neon dal branch principale, con data e commit nel nome.

    NEON_API_KEY=… NEON_PROJECT_ID=… python3 deploy/neon_backup.py <commit>

- crea "backup-AAAA-MM-GG-HHMM-<commit7>" (copia istantanea, senza compute: non consuma ore di calcolo);
- aspetta che Neon finisca l'operazione; se qualcosa va storto esce con errore e il deploy si ferma;
- tiene gli ultimi KEEP branch "backup-…" e cancella i più vecchi (mai il principale né quelli protetti).

Solo libreria standard: gira sul runner di GitHub senza installare nulla. La chiave non viene mai stampata.
Ripristino: README, «Backup, ripristino e tornare indietro».
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

API = "https://console.neon.tech/api/v2"
PREFIX = "backup-"
# Solo i branch creati da questo script (backup-AAAA-MM-GG-HHMM-sha7) vengono mai cancellati.
NAME_RE = re.compile(r"^backup-\d{4}-\d{2}-\d{2}-\d{4}-[0-9a-f]{7}$")
KEEP = 5
WAIT_SECONDS = 180

Call = Callable[[str, str, dict[str, Any] | None], dict[str, Any]]


class BackupError(RuntimeError):
    pass


def http_call(api_key: str) -> Call:
    def call(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{API}{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json",
                     "Content-Type": "application/json", "User-Agent": "cardbot-deploy"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:   # messaggio di Neon (senza la chiave, che sta solo nell'intestazione)
            detail = exc.read()[:300].decode("utf-8", "replace")
            raise BackupError(f"Neon {method} {path}: HTTP {exc.code} {detail}") from None
        except urllib.error.URLError as exc:
            raise BackupError(f"Neon {method} {path}: {exc.reason}") from None
        return json.loads(raw) if raw else {}
    return call


def backup_name(commit: str, now: datetime) -> str:
    return f"{PREFIX}{now.astimezone(timezone.utc):%Y-%m-%d-%H%M}-{commit[:7]}"


def to_delete(branches: list[dict[str, Any]], keep: int = KEEP) -> list[dict[str, Any]]:
    """Branch di backup oltre gli ultimi `keep` (per data di creazione); mai il principale né quelli protetti."""
    backups = [b for b in branches if NAME_RE.fullmatch(str(b.get("name", "")))
               and not b.get("default") and not b.get("primary") and not b.get("protected")]
    backups.sort(key=lambda b: str(b.get("created_at", "")), reverse=True)
    return backups[keep:]


def _wait(call: Call, project: str, operations: list[dict[str, Any]], sleep: Callable[[float], None]) -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    pending = [op["id"] for op in operations if op.get("id")]
    while pending:
        if time.monotonic() > deadline:
            raise BackupError("Neon non ha finito di creare il backup in tempo")
        still = []
        for op_id in pending:
            status = call("GET", f"/projects/{project}/operations/{op_id}", None).get("operation", {}).get("status")
            if status in ("failed", "error", "cancelled"):
                raise BackupError(f"operazione Neon {op_id}: {status}")
            if status != "finished":
                still.append(op_id)
        pending = still
        if pending:
            sleep(3)


def run(call: Call, project: str, commit: str, now: datetime | None = None,
        sleep: Callable[[float], None] = time.sleep) -> tuple[str, list[str]]:
    """Crea il backup e pulisce i vecchi. Restituisce (nome del backup, nomi cancellati)."""
    branches = call("GET", f"/projects/{project}/branches", None).get("branches", [])
    main = next((b for b in branches if b.get("default") or b.get("primary")), None)
    if main is None:
        raise BackupError("nessun branch principale nel progetto Neon")
    name = backup_name(commit, now or datetime.now(timezone.utc))
    created = call("POST", f"/projects/{project}/branches", {"branch": {"name": name, "parent_id": main["id"]}})
    if not created.get("branch", {}).get("id"):
        raise BackupError("Neon non ha restituito il branch creato")
    _wait(call, project, created.get("operations", []), sleep)

    deleted = []
    branches = call("GET", f"/projects/{project}/branches", None).get("branches", [])
    for old in to_delete(branches):
        try:
            call("DELETE", f"/projects/{project}/branches/{old['id']}", None)
            deleted.append(old["name"])
        except BackupError as exc:   # la pulizia non blocca il deploy: il backup nuovo c'è
            print(f"Backup vecchio {old['name']} non cancellato: {exc}", file=sys.stderr)
    return name, deleted


def main(argv: list[str]) -> int:
    key, project = os.environ.get("NEON_API_KEY", ""), os.environ.get("NEON_PROJECT_ID", "")
    if not key or not project or len(argv) != 1:
        print("Servono NEON_API_KEY e NEON_PROJECT_ID (ambiente production su GitHub) e il commit come argomento.",
              file=sys.stderr)
        return 2
    try:
        name, deleted = run(http_call(key), project, argv[0])
    except BackupError as exc:
        print(f"Backup non riuscito, deploy fermato: {exc}", file=sys.stderr)
        return 1
    print(f"Backup creato: {name}")
    for d in deleted:
        print(f"Backup vecchio cancellato: {d}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"branch={name}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
