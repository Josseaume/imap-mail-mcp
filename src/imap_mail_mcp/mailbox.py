"""Le seul fichier qui parle à la boîte mail.

Ce qu'il sait faire : lister, chercher, lire, déposer un brouillon.
Il n'y a volontairement ni envoi, ni suppression, ni déplacement : même trompée
par un mail piégé, l'IA ne peut pas faire ce qui n'existe pas.
"""

import logging
import ssl
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import date
from typing import Any

from imapclient import DRAFT, SEEN, IMAPClient
from imapclient.exceptions import IMAPClientError, LoginError
from imapclient.imapclient import DRAFTS, literal

from . import message
from .config import Settings
from .message import Draft

logger = logging.getLogger("imap_mail_mcp")

TIMEOUT_SECONDS = 20
MAX_RESULTS = 50
MAX_CHARS = 50_000
# Au-delà, on ne télécharge que le début : assez pour le texte du mail.
MAX_DOWNLOAD = 20 * 1024 * 1024
_SUMMARY = "BODY.PEEK[HEADER.FIELDS (DATE FROM TO SUBJECT)]"


class MailboxError(Exception):
    """Erreur compréhensible, montrée à l'IA. Ne contient jamais de secret."""


@dataclass(frozen=True)
class Search:
    text: str = ""
    sender: str = ""
    recipient: str = ""
    subject: str = ""
    since: date | None = None
    before: date | None = None
    unread_only: bool = False

    def criteria(self) -> list[Any]:
        criteria: list[Any] = ["UNSEEN"] if self.unread_only else []
        for key, value in (
            ("TEXT", self.text),
            ("FROM", self.sender),
            ("TO", self.recipient),
            ("SUBJECT", self.subject),
        ):
            if value.strip():
                # « literal » : la valeur part comme une donnée brute, annoncée par
                # sa longueur. Elle ne peut pas être lue comme une commande IMAP.
                criteria += [key, literal(_clean(value).encode())]
        if self.since:
            criteria += ["SINCE", self.since]
        if self.before:
            criteria += ["BEFORE", self.before]
        return criteria or ["ALL"]


class Mailbox:
    def __init__(
        self,
        settings: Settings,
        ssl_context: ssl.SSLContext | None = None,
        client_factory: Callable[..., IMAPClient] = IMAPClient,
    ) -> None:
        self._settings = settings
        # Contexte par défaut : le certificat du serveur est vérifié.
        self._ssl_context = ssl_context or ssl.create_default_context()
        self._client_factory = client_factory

    def list_folders(self) -> list[str]:
        with self._connect() as client:
            return [_text(name) for flags, _, name in client.list_folders() if b"\\Noselect" not in flags]

    def drafts_folder(self) -> str:
        with self._connect() as client:
            return self._find_drafts(client)

    def search(self, folder: str, search: Search, limit: int) -> dict[str, Any]:
        with self._connect() as client:
            self._open(client, folder)
            criteria = search.criteria()
            needs_utf8 = any(isinstance(c, bytes) and not c.isascii() for c in criteria)
            uids = sorted(client.search(criteria, "UTF-8" if needs_utf8 else None), reverse=True)
            wanted = uids[: max(1, min(limit, MAX_RESULTS))]
            rows = client.fetch(wanted, [_SUMMARY, "FLAGS", "RFC822.SIZE"]) if wanted else {}
        return {
            "folder": folder,
            "total_found": len(uids),
            # Un mail supprimé entre les deux commandes est absent de « rows ».
            "emails": [_summary(uid, rows[uid]) for uid in wanted if uid in rows],
        }

    def read(self, folder: str, uid: int, max_chars: int) -> dict[str, Any]:
        with self._connect() as client:
            self._open(client, folder)
            msg, flags, partial = self._download(client, uid)
        body = message.text_body(msg)
        limit = max(1, min(max_chars, MAX_CHARS))
        return {
            "uid": uid,
            "folder": folder,
            "date": message.iso_date(msg),
            "from": message.header(msg, "From"),
            "to": message.header(msg, "To"),
            "cc": message.header(msg, "Cc"),
            "subject": message.header(msg, "Subject"),
            "unread": SEEN not in flags,
            "attachments": message.attachments(msg),
            "truncated": partial or len(body) > limit,
            "body_untrusted": body[:limit],
        }

    def create_draft(
        self, draft: Draft, reply_to_uid: int | None = None, reply_folder: str = "INBOX"
    ) -> dict[str, Any]:
        with self._connect() as client:
            original = None
            if reply_to_uid is not None:
                self._open(client, reply_folder)
                original, _, _ = self._download(client, reply_to_uid)
            msg = message.build_draft(draft, self._settings.imap_user, self._settings.from_name, original)
            folder = self._find_drafts(client)
            client.append(folder, msg.as_bytes(), flags=(DRAFT, SEEN))
        return {
            "status": "Brouillon enregistré, NON envoyé. À relire et envoyer depuis la messagerie.",
            "folder": folder,
            "to": message.header(msg, "To"),
            "cc": message.header(msg, "Cc"),
            "subject": message.header(msg, "Subject"),
        }

    # --- interne ---

    @contextmanager
    def _connect(self) -> Iterator[IMAPClient]:
        """Une connexion par appel : plus lent qu'une connexion gardée ouverte,
        mais rien à réparer quand le serveur mail coupe une session inactive."""
        s = self._settings
        try:
            client = self._client_factory(
                s.imap_host, port=s.imap_port, ssl=True, ssl_context=self._ssl_context, timeout=TIMEOUT_SECONDS
            )
        except OSError as exc:
            logger.error("Connexion IMAP impossible : %s", type(exc).__name__)
            raise MailboxError("Serveur mail injoignable, ou certificat refusé.") from exc
        try:
            client.login(s.imap_user, s.imap_password)
            yield client
        except LoginError as exc:
            logger.error("Le serveur IMAP refuse les identifiants")
            raise MailboxError("Le serveur mail refuse l'identifiant ou le mot de passe.") from exc
        except (IMAPClientError, OSError) as exc:
            logger.error("Erreur IMAP : %s", type(exc).__name__)
            raise MailboxError("Le serveur mail a renvoyé une erreur ou n'a pas répondu à temps.") from exc
        finally:
            with suppress(IMAPClientError, OSError):
                client.logout()

    @staticmethod
    def _open(client: IMAPClient, folder: str) -> None:
        """Ouvre en lecture seule : rien n'est marqué comme lu."""
        _clean(folder)
        # Vérifié avant : une ouverture ratée donnerait une erreur peu parlante.
        if not client.folder_exists(folder):
            raise MailboxError(f"Dossier introuvable : {folder[:100]!r}. Utilise list_folders.")
        client.select_folder(folder, readonly=True)

    @staticmethod
    def _download(client: IMAPClient, uid: int) -> tuple[Any, tuple[bytes, ...], bool]:
        info = client.fetch([uid], ["RFC822.SIZE", "FLAGS"]).get(uid)
        if info is None:
            raise MailboxError(f"Aucun mail avec l'uid {uid} dans ce dossier.")
        partial = info[b"RFC822.SIZE"] > MAX_DOWNLOAD
        item = f"BODY.PEEK[]<0.{MAX_DOWNLOAD}>" if partial else "BODY.PEEK[]"
        row = client.fetch([uid], [item]).get(uid, {})
        return message.parse(_body(row)), info[b"FLAGS"], partial

    def _find_drafts(self, client: IMAPClient) -> str:
        folder = self._settings.drafts_folder or client.find_special_folder(DRAFTS)
        if not folder:
            raise MailboxError("Dossier des brouillons introuvable : renseigne IMAP_DRAFTS_FOLDER.")
        return _text(folder)


def _summary(uid: int, row: dict[bytes, Any]) -> dict[str, Any]:
    msg = message.parse(_body(row))
    return {
        "uid": uid,
        "date": message.iso_date(msg),
        "from": message.header(msg, "From"),
        "to": message.header(msg, "To"),
        "subject": message.header(msg, "Subject"),
        "unread": SEEN not in row[b"FLAGS"],
        "size_bytes": row[b"RFC822.SIZE"],
    }


def _body(row: dict[bytes, Any]) -> bytes:
    """Le serveur renvoie le contenu sous une clé du type BODY[…], à la casse variable."""
    for key, value in row.items():
        if key.upper().startswith(b"BODY["):
            return value or b""
    raise MailboxError("Le serveur mail n'a pas renvoyé le contenu du message.")


def _clean(value: str) -> str:
    if len(value) > 500 or any(ord(c) < 32 for c in value):
        raise MailboxError("Valeur trop longue ou contenant des caractères interdits.")
    return value.strip()


def _text(name: str | bytes) -> str:
    return name.decode("utf-8", errors="replace") if isinstance(name, bytes) else name
