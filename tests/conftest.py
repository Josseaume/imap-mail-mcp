"""Une fausse boîte mail en mémoire, pour tester sans réseau."""

from datetime import date
from email import message_from_bytes, policy

import pytest
from imapclient import SEEN
from imapclient.exceptions import LoginError
from imapclient.imapclient import DRAFTS

from imap_mail_mcp.config import Settings
from imap_mail_mcp.mailbox import Mailbox

VIBE_TOKEN = "v" * 40
API_TOKEN = "a" * 40


def make_mail(subject="Bonjour", sender="Alice <alice@example.org>", body="Salut", extra=""):
    return (
        f"From: {sender}\r\nTo: contact@example.com\r\nSubject: {subject}\r\n"
        f"Date: Mon, 21 Dec 2026 09:30:00 +0100\r\nMessage-ID: <m1@example.org>\r\n{extra}\r\n{body}\r\n"
    ).encode()


class FakeImap:
    """Imite la partie d'IMAPClient que l'on utilise."""

    password = "bon-mot-de-passe"

    def __init__(self):
        self.folders = {"INBOX": {}, "Brouillons": {}}
        self.flags = {}
        self.appended = []
        self.last_criteria = None
        self.last_charset = None
        self.readonly = None
        self.logged_out = 0
        self.current = None

    def __call__(self, host, **options):  # joue le rôle du constructeur
        assert options["ssl"] is True and options["timeout"]
        return self

    def add(self, uid, raw, folder="INBOX", flags=()):
        self.folders[folder][uid] = raw
        self.flags[uid] = flags

    def login(self, user, password):
        if password != self.password:
            raise LoginError("refusé")

    def logout(self):
        self.logged_out += 1

    def list_folders(self):
        return [((), b"/", name) for name in self.folders] + [((b"\\Noselect",), b"/", "Conteneur")]

    def folder_exists(self, name):
        return name in self.folders

    def find_special_folder(self, flag):
        assert flag == DRAFTS
        return "Brouillons" if "Brouillons" in self.folders else None

    def select_folder(self, name, readonly=False):
        self.current, self.readonly = name, readonly

    def search(self, criteria, charset=None):
        self.last_criteria, self.last_charset = criteria, charset
        return list(self.folders[self.current])

    def fetch(self, uids, items):
        rows = {}
        for uid in uids:
            raw = self.folders[self.current].get(uid)
            if raw is None:
                continue
            row = {b"FLAGS": self.flags.get(uid, ()), b"RFC822.SIZE": len(raw)}
            for item in items:
                if item.startswith("BODY.PEEK"):
                    row[item.replace(".PEEK", "").encode()] = raw
            rows[uid] = row
        return rows

    def append(self, folder, raw, flags=()):
        self.appended.append((folder, message_from_bytes(raw, policy=policy.default), flags))


@pytest.fixture
def imap():
    fake = FakeImap()
    fake.add(1, make_mail("Ancien"), flags=(SEEN,))
    fake.add(7, make_mail("Récent", body="Tarif du jour : 1,02"))
    return fake


@pytest.fixture
def settings():
    return Settings(
        imap_host="imap.example.com",
        imap_user="contact@example.com",
        imap_password=FakeImap.password,
        tokens={"vibe": VIBE_TOKEN, "api": API_TOKEN},
        from_name="Société Exemple",
        public_host="mail.example.net:10000",
    )


@pytest.fixture
def mailbox(settings, imap):
    return Mailbox(settings, client_factory=imap)


@pytest.fixture
def day():
    return date(2026, 12, 21)
