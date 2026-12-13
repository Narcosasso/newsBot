"""Regole fisse dell'ufficio automatico e riepilogo di Operazioni (nessuna rete: dati finti)."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


uff = _load("ufficio", ROOT / ".github" / "ufficio" / "ufficio.py")
ops = _load("deploy_operazioni", ROOT / "deploy" / "operazioni.py")

OWNER = "proprietario"


# --- orario: doppio cron UTC, parte solo quello giusto per l'ora italiana ----------------------------------------

def test_orario_estate_e_inverno():
    estate = datetime(2026, 7, 1, 5, 31, tzinfo=timezone.utc)
    inverno = datetime(2026, 12, 1, 6, 40, tzinfo=timezone.utc)   # anche con il run in ritardo
    assert uff.orario_ok("30 5 * * *", "07:30", estate)
    assert not uff.orario_ok("30 6 * * *", "07:30", estate)
    assert uff.orario_ok("30 6 * * *", "07:30", inverno)
    assert not uff.orario_ok("30 5 * * *", "07:30", inverno)
    assert uff.orario_ok("0 7 * * *", "08:00", inverno)
    assert not uff.orario_ok("*/5 * * * *", "08:00", inverno)


# --- fonti fidate ed etichetta «pronto» ----------------------------------------------------------------------------

def test_fidato():
    assert uff.fidato(OWNER, OWNER)
    assert uff.fidato("claude[bot]", OWNER)
    # github-actions[bot] scrive anche le issue di Operazioni (testo dai log): non è un autore fidato
    assert not uff.fidato("github-actions[bot]", OWNER)
    assert not uff.fidato("qualcuno", OWNER) and not uff.fidato(None, OWNER)


def _lab(actor, name="pronto", when="2026-12-01T08:00:00Z"):
    return {"event": "labeled", "label": {"name": name}, "actor": {"login": actor}, "created_at": when}


def test_pronto_valido_conta_solo_l_ultima_e_solo_responsabile_o_proprietario():
    assert uff.pronto_valido([_lab("claude[bot]")], OWNER) == (True, "2026-12-01T08:00:00Z")
    assert uff.pronto_valido([_lab(OWNER)], OWNER)[0]
    assert not uff.pronto_valido([_lab("github-actions[bot]")], OWNER)[0]
    assert not uff.pronto_valido([_lab("estraneo")], OWNER)[0]
    assert not uff.pronto_valido([_lab(OWNER), _lab("estraneo", when="2026-12-02T00:00:00Z")], OWNER)[0]
    assert not uff.pronto_valido([_lab(OWNER, name="in-corso")], OWNER)[0]


def _rev(state, when, user="github-actions[bot]", sha="abc"):
    return {"user": {"login": user}, "state": state, "submitted_at": when, "commit_id": sha}


def test_giri_contano_le_richieste_del_revisore_dopo_l_ultima_pronto():
    reviews = [_rev("CHANGES_REQUESTED", "2026-12-01T09:00:00Z"),
               _rev("CHANGES_REQUESTED", "2026-12-02T09:00:00Z"),
               _rev("CHANGES_REQUESTED", "2026-12-02T10:00:00Z", user=OWNER),
               _rev("APPROVED", "2026-12-02T11:00:00Z")]
    assert uff.giri(reviews, "2026-12-01T08:00:00Z") == 2
    assert uff.giri(reviews, "2026-12-01T12:00:00Z") == 1


def test_issue_da_branch():
    assert uff.issue_da_branch("ufficio/issue-42") == 42
    assert uff.issue_da_branch("ufficio/issue-42-x") is None
    assert uff.issue_da_branch("claude/frecce") is None


# --- filtro prima di pubblicare ------------------------------------------------------------------------------------

def test_filtro_blocca_credenziali_e_dati_personali():
    assert uff.testo_sospetto("Errore 500 su /api/cards/:x, 12 volte") == []
    assert uff.testo_sospetto("token sk-ant-oat01-xxxx")
    assert uff.testo_sospetto("scrivere a mario.rossi@example.com")
    assert uff.testo_sospetto("utente +39 333 123 4567")
    assert uff.testo_sospetto("postgresql://u:p@host/db")


def test_filtro_lascia_passare_url_del_run_date_e_orari():
    testo = ("Il job è fallito il 2026-12-01 alle 03:00 e il 2026-12-02T03:00:12Z (3 volte, 04:15:00).\n"
             "Controllo del https://github.com/o/r/actions/runs/49130205496\n")
    assert uff.testo_sospetto(testo) == []
    assert uff.testo_sospetto(testo + "utente 3331234567")


# --- merge automatico ----------------------------------------------------------------------------------------------

def _pr(**kw):
    pr = {"state": "open", "draft": False, "auto_merge": None, "user": {"login": OWNER},
          "head": {"sha": "abc", "repo": {"full_name": "o/r"}}, "base": {"ref": "main", "repo": {"full_name": "o/r"}}}
    pr.update(kw)
    return pr


def test_da_unire_solo_se_il_revisore_ha_approvato_l_ultimo_commit():
    ok = [_rev("CHANGES_REQUESTED", "1"), _rev("APPROVED", "2")]
    assert uff.da_unire(_pr(), ok, OWNER) == ""
    assert uff.da_unire(_pr(user={"login": "claude[bot]"}), ok, OWNER) == ""
    assert uff.da_unire(_pr(), [_rev("APPROVED", "1"), _rev("CHANGES_REQUESTED", "2")], OWNER)
    assert uff.da_unire(_pr(), [_rev("APPROVED", "1", sha="vecchio")], OWNER)
    assert uff.da_unire(_pr(), [_rev("APPROVED", "1", user=OWNER)], OWNER)
    assert uff.da_unire(_pr(draft=True), ok, OWNER)
    assert uff.da_unire(_pr(user={"login": "estraneo"}), ok, OWNER)
    assert uff.da_unire(_pr(head={"sha": "abc", "repo": {"full_name": "fork/r"}}), ok, OWNER)
    assert uff.da_unire(_pr(auto_merge={"merge_method": "squash"}), ok, OWNER)
    assert uff.da_unire(_pr(base={"ref": "altro", "repo": {"full_name": "o/r"}}), ok, OWNER)


# --- Operazioni: riepilogo senza segreti né dati degli utenti ------------------------------------------------------

def test_redact_toglie_dati_personali_e_credenziali():
    raw = ("invio a +393331234567 fallito per mario@example.com da 10.1.2.3 "
           "https://graph.facebook.com/v21.0/123456/messages?access_token=abc token=xyz "
           "sessione 9f8e7d6c5b4a39281706")
    out = ops.redact(raw)
    for leak in ("3331234567", "mario@", "10.1.2.3", "access_token", "xyz", "9f8e7d6c5b4a"):
        assert leak not in out
    assert "<url graph.facebook.com>" in out and "<numero>" in out and "<email>" in out


def test_redact_toglie_il_testo_tra_virgolette():
    out = ops.redact("messaggio da Mario: 'ciao, ho trovato un Charizard' e \"Giulia Bianchi\" e «testo»")
    assert "ciao" not in out and "Giulia" not in out and "testo»" not in out
    assert out.count("<testo>") == 3


def test_path_template():
    assert ops.path_template("https://h/api/cards/en/sv1-25?x=1") == "/api/cards/en/:x"
    assert ops.path_template("/api/friends/invites/AbCdEfGhIjKlMnOpQrStUvWx") == "/api/friends/invites/:x"
    assert ops.path_template("/") == "/"


def test_riepilogo_non_include_la_configurazione_del_servizio(tmp_path):
    (tmp_path / "service.json").write_text(json.dumps({
        "spec": {"template": {"spec": {"containers": [{"env": [{"name": "DATABASE_URL",
                                                                 "value": "postgresql://u:segreto@db/x"}]}]}}},
        "status": {"latestReadyRevisionName": "cardbot-00031-tim", "latestCreatedRevisionName": "cardbot-00031-tim",
                   "traffic": [{"revisionName": "cardbot-00031-tim", "percent": 100}],
                   "conditions": [{"type": "Ready", "status": "True"}]}}))
    (tmp_path / "executions.json").write_text(json.dumps([
        {"metadata": {"name": "cardbot-poll-abc", "creationTimestamp": "2026-12-01T03:00:00Z"},
         "status": {"failedCount": 1, "conditions": [{"type": "Completed", "status": "False",
                                                       "reason": "Failed", "message": "Task failed for a@b.it"}]}}]))
    (tmp_path / "logs.json").write_text(json.dumps([
        {"severity": "ERROR", "timestamp": "2026-12-01T03:01:00Z", "resource": {"type": "cloud_run_job",
         "labels": {"job_name": "cardbot-poll"}}, "textPayload": "Traceback: invio a +393331234567 fallito"},
        {"severity": "ERROR", "timestamp": "2026-12-01T03:02:00Z", "resource": {"type": "cloud_run_job",
         "labels": {"job_name": "cardbot-poll"}}, "textPayload": "Traceback: invio a +393339999999 fallito"},
        {"severity": "WARNING", "timestamp": "2026-12-01T04:00:00Z", "resource": {"type": "cloud_run_revision",
         "labels": {"service_name": "cardbot"}},
         "httpRequest": {"status": 500, "requestMethod": "GET", "requestUrl": "https://x.run.app/api/cards/en/a1?q=z"}},
    ]))
    (tmp_path / "errori.txt").write_text("")
    text = ops.build(tmp_path)
    assert "segreto" not in text and "DATABASE_URL" not in text
    assert "3331234567" not in text and "3339999999" not in text and "a@b.it" not in text
    assert "2× [job cardbot-poll]" in text        # i due errori diversi solo nel numero diventano un gruppo
    assert "FALLITA" in text and "1× 500 GET /api/cards/en/:x" in text
    assert "100% → cardbot-00031-tim" in text
    assert uff.testo_sospetto(text) == []


def test_riepilogo_segnala_la_raccolta_incompleta(tmp_path):
    (tmp_path / "errori.txt").write_text("gcloud logging read\n")
    text = ops.build(tmp_path)
    assert "Raccolta incompleta" in text and "gcloud logging read" in text
