"""Serveur MCP pour une boîte mail IMAP.

imap-mail-mcp          lance le serveur
imap-mail-mcp check    vérifie la configuration et la connexion à la boîte
imap-mail-mcp token    génère un jeton d'accès
"""

import argparse
import logging
import logging.handlers
import os
import secrets
import sys
from collections.abc import Mapping
from pathlib import Path

from .config import ConfigError, load_settings, read_env_file
from .mailbox import Mailbox, MailboxError

logger = logging.getLogger("imap_mail_mcp")


def main() -> None:
    parser = argparse.ArgumentParser(prog="imap-mail-mcp", description="Serveur MCP pour une boîte mail IMAP")
    parser.add_argument("action", nargs="?", choices=["serve", "check", "token"], default="serve")
    parser.add_argument("--config", type=Path, help="fichier de réglages, à la place des variables d'environnement")
    parser.add_argument("--log-file", type=Path, help="journal dans un fichier plutôt qu'à l'écran")
    args = parser.parse_args()

    if args.action == "token":
        print(secrets.token_urlsafe(32))
        return

    _configure_logging(args.log_file)
    try:
        env = read_env_file(args.config) if args.config else os.environ
        check(env) if args.action == "check" else serve(env)
    except (ConfigError, MailboxError) as exc:
        logger.error("ÉCHEC : %s", exc)
        sys.exit(1)
    except Exception:
        # Lancé sans console sous Windows, une erreur non notée ici serait invisible.
        logger.exception("Arrêt inattendu")
        sys.exit(1)


def serve(env: Mapping[str, str]) -> None:
    import uvicorn

    from .server import build_app

    settings = load_settings(env)
    uvicorn.run(
        build_app(settings),
        host=settings.listen_host,
        port=settings.listen_port,
        server_header=False,
        access_log=False,
        # Notre journal, pas celui d'uvicorn : lancé sans console sous Windows,
        # celui d'uvicorn plante faute de sortie écran.
        log_config=None,
    )


def check(env: Mapping[str, str]) -> None:
    """Diagnostic lisible par un humain. N'affiche ni mot de passe ni jeton."""
    settings = load_settings(env)
    print(f"Config     : {settings.imap_user} sur {settings.imap_host}:{settings.imap_port}")
    print(f"Jetons     : {', '.join(settings.tokens)}")
    mailbox = Mailbox(settings)
    print(f"Dossiers   : {', '.join(mailbox.list_folders())}")
    print(f"Brouillons : {mailbox.drafts_folder()}")
    print("Tout est bon.")


def _configure_logging(log_file: Path | None) -> None:
    handler: logging.Handler = (
        logging.handlers.RotatingFileHandler(log_file, maxBytes=500_000, backupCount=2, encoding="utf-8")
        if log_file
        else logging.StreamHandler()
    )
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s", handlers=[handler])
