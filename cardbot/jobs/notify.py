"""Notifica push al proprietario dell'app, lanciata dal workflow di deploy (nessun segreto nuovo):

    gcloud run jobs execute cardbot-poll --args=python,-m,cardbot.jobs.notify,<messaggio>

<messaggio> è un JSON {"title", "body", "url"} in base64 url-safe: così virgole e spazi del testo non si
mescolano con il separatore di --args. Il proprietario è il primo utente non invitato da un altro (quello
dell'installazione); gli amici non ricevono le notifiche del deploy.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import json
import logging
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from cardbot.db import User

log = logging.getLogger(__name__)
TAG = "deploy"
MAX_BODY = 600


def decode(message: str) -> dict[str, str]:
    """Messaggio del workflow -> {"title", "body", "url"}; ValueError se non è leggibile."""
    try:
        raw = base64.urlsafe_b64decode(message + "=" * (-len(message) % 4))
        data: Any = json.loads(raw.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"messaggio non leggibile: {exc}") from exc
    if not isinstance(data, dict) or not str(data.get("title") or "").strip():
        raise ValueError("messaggio senza titolo")
    url = str(data.get("url") or "")
    if url and not url.startswith(("https://", "/")):
        raise ValueError("link non valido")
    return {"title": str(data["title"])[:120], "body": str(data.get("body") or "")[:MAX_BODY], "url": url or "/"}


def encode(title: str, body: str, url: str = "") -> str:
    """Inverso di decode (usato dai test e utile a mano)."""
    raw = json.dumps({"title": title, "body": body, "url": url}, ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def owner_id(sessions: sessionmaker[Session]) -> int | None:
    with sessions() as session:
        user = session.query(User).filter(User.invited_by.is_(None)).order_by(User.id).first()
        return user.id if user else None


async def notify(sessions: sessionmaker[Session], push, message: dict[str, str]) -> int:
    uid = owner_id(sessions)
    if uid is None:
        log.warning("Nessun utente a cui mandare la notifica del deploy")
        return 0
    return await push.send_to_user(uid, message["title"], message["body"], url=message["url"], tag=TAG)


def main(argv: list[str] | None = None) -> int:
    from cardbot.config import get_settings
    from cardbot.db import make_engine, make_session_factory
    from cardbot.logs import setup_logging
    from cardbot.push import PushSender

    parser = argparse.ArgumentParser(prog="cardbot.jobs.notify")
    parser.add_argument("message", help="JSON {title, body, url} in base64 url-safe")
    args = parser.parse_args(argv)
    setup_logging(logging.INFO)
    message = decode(args.message)
    s = get_settings()
    sessions = make_session_factory(make_engine(s.database_url))
    sent = asyncio.run(notify(sessions, PushSender(sessions, s.vapid_subject, s.vapid_public_key,
                                                   s.vapid_private_key), message))
    print(f"Notifica del deploy consegnata a {sent} dispositivi")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
