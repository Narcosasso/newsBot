"""Strumenti del deploy: backup Neon, riepilogo da approvare, notifica push al proprietario (nessuna rete)."""

from __future__ import annotations

import asyncio
import importlib.util
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from cardbot.db import User, make_engine, make_session_factory
from cardbot.jobs import notify

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"deploy_{name}", ROOT / "deploy" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"deploy_{name}"] = mod   # le dataclass cercano il loro modulo in sys.modules
    spec.loader.exec_module(mod)
    return mod


neon = _load("neon_backup")
riepilogo = _load("riepilogo")


# --- backup Neon ---------------------------------------------------------------------------------------------------

class FakeNeon:
    def __init__(self, branches, op_status=("running", "finished")):
        self.branches = list(branches)
        self.calls: list[tuple[str, str]] = []
        self.op_status = list(op_status)

    def __call__(self, method, path, body):
        self.calls.append((method, path))
        if method == "GET" and path.endswith("/branches"):
            return {"branches": self.branches}
        if method == "POST":
            b = {"id": "br-new", "name": body["branch"]["name"], "created_at": "2026-12-09T18:30:00Z",
                 "parent_id": body["branch"]["parent_id"]}
            self.branches.append(b)
            return {"branch": b, "operations": [{"id": "op-1"}]}
        if method == "GET" and "/operations/" in path:
            return {"operation": {"status": self.op_status.pop(0) if self.op_status else "finished"}}
        if method == "DELETE":
            bid = path.rsplit("/", 1)[1]
            self.branches = [b for b in self.branches if b["id"] != bid]
            return {}
        raise AssertionError(path)


def _backup(i: int) -> dict:
    return {"id": f"br-{i}", "name": f"backup-2026-11-{i:02d}-1000-abcdef{i}", "created_at": f"2026-11-{i:02d}T10:00:00Z"}


def test_backup_creates_branch_from_main_and_keeps_last_five():
    api = FakeNeon([{"id": "br-main", "name": "main", "default": True, "created_at": "2026-01-01T00:00:00Z"},
                    {"id": "br-dev", "name": "dev", "created_at": "2026-02-01T00:00:00Z"},
                    {"id": "br-p", "name": "backup-protetto", "protected": True, "created_at": "2026-01-02T00:00:00Z"},
                    # creati a mano con lo stesso prefisso: non sono dello script, non si toccano
                    {"id": "br-m", "name": "backup-prima-del-trasloco", "created_at": "2025-01-01T00:00:00Z"},
                    {"id": "br-x", "name": "backup-2025-01-01-1000-ABCDEFG", "created_at": "2025-01-01T00:00:00Z"},
                    *[_backup(i) for i in range(1, 7)]])
    name, deleted = neon.run(api, "prj-1", "0123456789abcdef", now=datetime(2026, 12, 9, 18, 30, tzinfo=timezone.utc),
                             sleep=lambda s: None)
    assert name == "backup-2026-12-09-1830-0123456"
    assert ("POST", "/projects/prj-1/branches") in api.calls
    # 6 vecchi + 1 nuovo = 7 backup: restano i 5 più recenti, mai main, dev o quelli protetti
    assert deleted == ["backup-2026-11-02-1000-abcdef2", "backup-2026-11-01-1000-abcdef1"]
    names = {b["name"] for b in api.branches}
    assert {"main", "dev", "backup-protetto", "backup-prima-del-trasloco", "backup-2025-01-01-1000-ABCDEFG", name} <= names
    assert len([n for n in names if n.startswith("backup-2026")]) == 5


def test_backup_failure_stops_the_deploy():
    api = FakeNeon([{"id": "br-main", "name": "main", "default": True}], op_status=["failed"])
    with pytest.raises(neon.BackupError):
        neon.run(api, "prj-1", "abc1234", sleep=lambda s: None)
    with pytest.raises(neon.BackupError):
        neon.run(FakeNeon([{"id": "x", "name": "altro"}]), "prj-1", "abc1234", sleep=lambda s: None)


def test_backup_without_configuration_exits_with_error(monkeypatch, capsys):
    monkeypatch.delenv("NEON_API_KEY", raising=False)
    monkeypatch.setenv("NEON_PROJECT_ID", "prj-1")
    assert neon.main(["abc1234"]) == 2
    assert "NEON_API_KEY" in capsys.readouterr().err


def test_backup_error_messages_never_contain_the_key(monkeypatch):
    import urllib.error
    import urllib.request

    def boom(req, timeout):
        assert req.get_header("Authorization") == "Bearer chiave-segreta"
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(neon.BackupError) as exc:
        neon.http_call("chiave-segreta")("GET", "/projects/p/branches", None)
    assert "chiave-segreta" not in str(exc.value) and "401" in str(exc.value)


# --- riepilogo del deploy ------------------------------------------------------------------------------------------

def _repo(tmp_path: Path) -> tuple[Path, list[str]]:
    def git(*a):
        return subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    shas = []
    for msg, path in [("Primo (#1)", "a.txt"), ("Foto (#9)", "migrations/versions/0012_ct_images.py"),
                      ("Icone (#10)", "web/x.ts")]:
        f = tmp_path / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(msg)
        git("add", ".")
        git("commit", "-q", "-m", msg)
        shas.append(git("rev-parse", "HEAD"))
    return tmp_path, shas


def test_summary_lists_prs_migrations_and_reviewer_risks(tmp_path, monkeypatch):
    repo, shas = _repo(tmp_path)
    monkeypatch.chdir(repo)
    s = riepilogo.collect(shas[0], shas[2])
    assert s.commits == ["Foto (#9)", "Icone (#10)"] and s.prs == [9, 10]
    assert s.migrations == ["migrations/versions/0012_ct_images.py"]

    reviews = {9: [{"user": {"login": "github-actions[bot]"}, "body": "## Revisione\n<!-- rischi-deploy -->\n"
                    "- migrazione nuova su ct_images\n- job più lento\n<!-- /rischi-deploy -->"}],
               10: [{"user": {"login": "qualcuno"}, "body": "ok"}]}
    monkeypatch.setattr(riepilogo, "fetch_reviews", lambda repo, pr, token: reviews[pr])
    riepilogo.add_risks(s, "o/r", "token")
    assert s.risks == {9: ["migrazione nuova su ct_images", "job più lento"]} and s.unreviewed == [10]

    md = riepilogo.markdown(s, "o/r")
    assert "- Foto (#9)" in md and "`0012_ct_images.py`" in md and "Backup Neon" in md
    assert "#9: migrazione nuova su ct_images" in md and "#10: **nessuna review" in md
    title, body = riepilogo.short(s)
    assert title == "Deploy da approvare: #9, #10"
    assert "Migrazioni: sì" in body and "Rischi segnalati: 3" in body


def test_summary_when_production_commit_is_unknown(tmp_path, monkeypatch):
    repo, shas = _repo(tmp_path)
    monkeypatch.chdir(repo)
    s = riepilogo.collect("", shas[2])
    assert s.prev == "" and s.commits == ["Icone (#10)"] and s.migrations == []
    assert "non noto" in riepilogo.markdown(s, "o/r")
    assert riepilogo.extract_risks("<!-- rischi-deploy -->\nnessuno\n<!-- /rischi-deploy -->") == []


def test_summary_message_is_readable_by_the_notify_job(tmp_path, monkeypatch):
    msg = riepilogo.encode("Deploy da approvare: #9", "Migrazioni: no, nessun rischio", "https://github.com/o/r/run/1")
    assert "," not in msg   # va dentro --args di gcloud, separato da virgole
    assert notify.decode(msg) == {"title": "Deploy da approvare: #9", "body": "Migrazioni: no, nessun rischio",
                                  "url": "https://github.com/o/r/run/1"}


@pytest.fixture
def sessions():
    return make_session_factory(make_engine("sqlite://"))


# --- notifica al proprietario --------------------------------------------------------------------------------------

def test_notify_reaches_only_the_owner(sessions):
    with sessions() as s:
        owner = User(wa_id="393331112222")
        s.add(owner)
        s.flush()
        s.add(User(wa_id="app:amico", display_name="Marco", invited_by=owner.id))
        s.commit()
        owner_id = owner.id

    sent = []

    class FakePush:
        async def send_to_user(self, uid, title, body, url, tag):
            sent.append((uid, title, url, tag))
            return 1

    assert asyncio.run(notify.notify(sessions, FakePush(), notify.decode(notify.encode("T", "B", "/x")))) == 1
    assert sent == [(owner_id, "T", "/x", "deploy")]


@pytest.mark.parametrize("bad", ["", "%%%", notify.encode("", "x"), notify.encode("t", "b", "javascript:alert(1)")])
def test_notify_rejects_bad_messages(bad):
    with pytest.raises(ValueError):
        notify.decode(bad)
