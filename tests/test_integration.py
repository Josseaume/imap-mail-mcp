"""Contre un vrai serveur IMAP (Dovecot, lancé par la CI). Ignoré sinon."""

import os
import ssl
import uuid

import pytest
from conftest import VIBE_TOKEN, make_mail
from imapclient import DRAFT, SEEN, IMAPClient

from imap_mail_mcp.config import Settings
from imap_mail_mcp.mailbox import Mailbox, Search
from imap_mail_mcp.message import Draft

HOST = os.environ.get("IMAP_TEST_HOST", "")
PORT = int(os.environ.get("IMAP_TEST_PORT", "993"))
PASSWORD = os.environ.get("IMAP_TEST_PASSWORD", "")

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not HOST, reason="IMAP_TEST_HOST absent")]


@pytest.fixture
def tls():
    # Certificat auto-signé du serveur de test. Le vrai code, lui, vérifie toujours.
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


@pytest.fixture
def account(tls):
    user = f"test-{uuid.uuid4().hex[:8]}@example.com"
    with IMAPClient(HOST, port=PORT, ssl_context=tls, timeout=20) as client:
        client.login(user, PASSWORD)
        for folder in ("Drafts", "Été & devis"):
            if not client.folder_exists(folder):
                client.create_folder(folder)
        client.append("INBOX", make_mail("Ancien"), flags=(SEEN,))
        client.append("INBOX", make_mail("Tarif (devis) d\u00e9p\u00f4t", body="Prix : 1,02 le litre"))
        yield Mailbox(Settings(HOST, user, PASSWORD, {"vibe": VIBE_TOKEN}, imap_port=PORT), ssl_context=tls), client


def test_parcours_complet(account):
    mailbox, client = account
    assert {"INBOX", "Drafts", "Été & devis"} <= set(mailbox.list_folders())
    assert mailbox.search("Été & devis", Search(), 10)["total_found"] == 0
    assert mailbox.search("INBOX", Search(), 10)["total_found"] == 2

    for search in (Search(unread_only=True), Search(text="1,02"), Search(text="1,02", sender="alice")):
        found = mailbox.search("INBOX", search, 10)["emails"]
        assert len(found) == 1, search
    uid = found[0]["uid"]
    assert mailbox.search("INBOX", Search(text="(introuvable) UNSEEN"), 10)["emails"] == []
    assert mailbox.search("INBOX", Search(sender="zoé"), 10)["emails"] == []

    mail = mailbox.read("INBOX", uid, 1000)
    assert "1,02" in mail["body_untrusted"]
    assert mailbox.read("INBOX", uid, 1000)["unread"] is True  # la lecture n'a rien modifié

    assert mailbox.create_draft(Draft("", "Merci"), reply_to_uid=uid)["folder"] == "Drafts"
    client.select_folder("Drafts", readonly=True)
    (flags,) = [row[b"FLAGS"] for row in client.fetch(client.search(), ["FLAGS"]).values()]
    assert DRAFT in flags
