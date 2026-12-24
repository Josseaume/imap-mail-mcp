"""Serveur MCP pour une boîte mail IMAP.

Trois usages :
  imap-mail-mcp          lance le serveur
  imap-mail-mcp check    vérifie la configuration et la connexion à la boîte
  imap-mail-mcp token    génère un jeton d'accès
"""

import logging
import os
import secrets
import sys

from .config import ConfigError, load_settings
from .mailbox import Mailbox, MailboxError


def main() -> None:
    args = sys.argv[1:]
    if args == ["token"]:
        print(secrets.token_urlsafe(32))
        return
    if args not in ([], ["check"]):
        print("Usage : imap-mail-mcp [check|token]", file=sys.stderr)
        sys.exit(2)
    try:
        if args:
            check()
        else:
            serve()
    except (ConfigError, MailboxError) as exc:
        print(f"ÉCHEC : {exc}", file=sys.stderr)
        sys.exit(1)


def serve() -> None:
    import uvicorn

    from .server import build_app

    settings = load_settings(os.environ)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run(
        build_app(settings),
        host=settings.listen_host,
        port=settings.listen_port,
        server_header=False,
        access_log=False,
    )


def check() -> None:
    """Diagnostic lisible par un humain. N'affiche ni mot de passe ni jeton."""
    settings = load_settings(os.environ)
    print(f"Config     : {settings.imap_user} sur {settings.imap_host}:{settings.imap_port}")
    print(f"Jetons     : {', '.join(settings.tokens)}")
    mailbox = Mailbox(settings)
    print(f"Dossiers   : {', '.join(mailbox.list_folders())}")
    print(f"Brouillons : {mailbox.drafts_folder()}")
    print("Tout est bon.")
