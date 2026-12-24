"""Lecture d'un mail reçu et fabrication d'un brouillon. Aucun accès réseau ici."""

import re
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import getaddresses, localtime, make_msgid, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any

MAX_SUBJECT = 500
MAX_BODY = 100_000
MAX_RECIPIENTS = 20

_ADDRESS = re.compile(r"[^@\s<>,;:\"()\[\]\\]+@[^@\s<>,;:\"()\[\]\\]+\.[^@\s<>,;:\"()\[\]\\]+")


class MessageError(Exception):
    """Contenu de brouillon invalide. Le message est montré à l'IA."""


# --- Lecture -----------------------------------------------------------------


def parse(raw: bytes) -> EmailMessage:
    return message_from_bytes(raw, policy=policy.default)


def header(msg: EmailMessage, name: str) -> str:
    """Un en-tête décodé, sur une ligne.

    Les mails reçus peuvent être mal formés, et l'analyseur de Python lève alors
    des erreurs de types variés : on se rabat sur la valeur brute.
    """
    try:
        value = str(msg[name] or "")
    except Exception:
        raw = [v for k, v in msg.raw_items() if k.lower() == name.lower()]
        value = str(raw[0]) if raw else ""
    return " ".join(value.split())


def iso_date(msg: EmailMessage) -> str:
    raw = header(msg, "Date")
    try:
        return parsedate_to_datetime(raw).isoformat()
    except (ValueError, TypeError):
        return raw


def text_body(msg: EmailMessage) -> str:
    """Le texte du mail ; à défaut de version texte, le HTML converti."""
    plain, html = [], []
    for part in msg.walk():
        if part.is_multipart() or _is_attachment(part):
            continue
        if part.get_content_type() == "text/plain":
            plain.append(_decode(part))
        elif part.get_content_type() == "text/html":
            html.append(_decode(part))
    text = "\n".join(plain).strip()
    if not text:
        text = "\n".join(html_to_text(h) for h in html).strip()
    return text.replace("\r\n", "\n")


def attachments(msg: EmailMessage) -> list[dict[str, Any]]:
    """Nom, type et taille des pièces jointes. Leur contenu n'est pas transmis."""
    found = []
    for part in msg.walk():
        if part.is_multipart() or not _is_attachment(part):
            continue
        payload = part.get_payload(decode=True) or b""
        found.append(
            {
                "filename": part.get_filename() or "(sans nom)",
                "type": part.get_content_type(),
                "size_bytes": len(payload),
            }
        )
    return found


def _is_attachment(part: EmailMessage) -> bool:
    return part.get_content_disposition() == "attachment" or bool(part.get_filename())


def _decode(part: EmailMessage) -> str:
    payload = part.get_payload(decode=True) or b""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset)
    except (LookupError, UnicodeDecodeError):  # jeu de caractères inconnu ou faux
        return payload.decode("utf-8", errors="replace")


class _TextExtractor(HTMLParser):
    _IGNORED = frozenset({"script", "style", "title"})
    _BREAKS = frozenset({"br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table", "blockquote"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._ignored_depth = 0
        self._href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._IGNORED:
            self._ignored_depth += 1
        elif tag in self._BREAKS:
            self.parts.append("\n")
        elif tag == "a":
            self._href = dict(attrs).get("href") or ""

    def handle_endtag(self, tag: str) -> None:
        if tag in self._IGNORED:
            self._ignored_depth = max(0, self._ignored_depth - 1)
        elif tag in self._BREAKS:
            self.parts.append("\n")
        elif tag == "a":
            # La vraie destination du lien : utile pour repérer un hameçonnage.
            if self._href.startswith(("http://", "https://")):
                self.parts.append(f" ({self._href})")
            self._href = ""

    def handle_data(self, data: str) -> None:
        if not self._ignored_depth:
            self.parts.append(re.sub(r"\s+", " ", data))


def html_to_text(html: str) -> str:
    extractor = _TextExtractor()
    extractor.feed(html)
    extractor.close()
    lines = (line.strip() for line in "".join(extractor.parts).split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# --- Brouillon ---------------------------------------------------------------


@dataclass(frozen=True)
class Draft:
    subject: str
    body: str
    to: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)


def build_draft(draft: Draft, sender: str, sender_name: str = "", original: EmailMessage | None = None) -> EmailMessage:
    """Prépare le brouillon. `original` : le mail auquel on répond."""
    to = draft.to or (_reply_addresses(original) if original else [])
    if not to:
        raise MessageError("Il faut au moins un destinataire.")
    if len(to) + len(draft.cc) > MAX_RECIPIENTS:
        raise MessageError(f"Trop de destinataires ({MAX_RECIPIENTS} maximum).")
    if not draft.body.strip():
        raise MessageError("Le corps du brouillon est vide.")
    if len(draft.body) > MAX_BODY:
        raise MessageError(f"Corps trop long ({MAX_BODY} caractères maximum).")

    subject = draft.subject.strip()
    if not subject and original:
        subject = _reply_subject(header(original, "Subject"))
    if not subject:
        raise MessageError("Il faut un objet.")
    if len(subject) > MAX_SUBJECT or any(ord(c) < 32 for c in subject):
        raise MessageError("Objet trop long ou contenant des caractères interdits.")

    msg = EmailMessage(policy=policy.SMTP)
    msg["From"] = _address(sender_name, sender)
    msg["To"] = [_parse_address(a) for a in to]
    if draft.cc:
        msg["Cc"] = [_parse_address(a) for a in draft.cc]
    msg["Subject"] = subject
    msg["Date"] = localtime()
    msg["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2])
    if original and (message_id := header(original, "Message-ID")):
        # Ces deux en-têtes rangent la réponse dans la bonne conversation.
        msg["In-Reply-To"] = message_id
        msg["References"] = f"{header(original, 'References')} {message_id}".strip()
    msg.set_content(draft.body)
    return msg


def _reply_addresses(original: EmailMessage) -> list[str]:
    source = header(original, "Reply-To") or header(original, "From")
    return [address for _, address in getaddresses([source]) if address]


def _reply_subject(subject: str) -> str:
    return subject if subject.lower().startswith("re:") else f"Re: {subject}".strip()


def _parse_address(raw: str) -> Address:
    parsed = [(name, address) for name, address in getaddresses([raw]) if address]
    if len(parsed) != 1:
        raise MessageError(f"Adresse invalide : {raw[:100]!r} (une seule adresse par élément).")
    return _address(*parsed[0])


def _address(name: str, address: str) -> Address:
    if not _ADDRESS.fullmatch(address) or any(ord(c) < 32 for c in name):
        raise MessageError(f"Adresse invalide : {address[:100]!r}")
    try:
        return Address(display_name=name, addr_spec=address)
    except (ValueError, IndexError) as exc:
        raise MessageError(f"Adresse invalide : {address[:100]!r}") from exc
