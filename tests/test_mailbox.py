from dataclasses import replace
from pathlib import Path

import pytest
from imapclient import DRAFT
from imapclient.imapclient import literal

from imap_mail_mcp import mailbox as module
from imap_mail_mcp.mailbox import Mailbox, MailboxError, Search
from imap_mail_mcp.message import Draft


def test_dossiers_ouvrables_seulement(mailbox):
    assert mailbox.list_folders() == ["INBOX", "Brouillons"]


def test_recherche_du_plus_recent_au_plus_ancien(mailbox, imap):
    result = mailbox.search("INBOX", Search(), limit=1)
    assert result["total_found"] == 2
    assert [(e["uid"], e["subject"], e["unread"]) for e in result["emails"]] == [(7, "Récent", True)]
    assert imap.readonly is True
    assert imap.logged_out == 1


def test_criteres_envoyes_comme_donnees_brutes(mailbox, imap, day):
    mailbox.search("INBOX", Search(text="(devis", sender="dépôt", since=day, unread_only=True), limit=5)
    assert imap.last_criteria == ["UNSEEN", "TEXT", b"(devis", "FROM", "dépôt".encode(), "SINCE", day]
    assert all(isinstance(imap.last_criteria[i], literal) for i in (2, 4))
    assert imap.last_charset == "UTF-8"


def test_injection_de_commande_refusee(mailbox):
    with pytest.raises(MailboxError):
        mailbox.search("INBOX", Search(text="x\r\nA1 DELETE INBOX"), limit=5)
    with pytest.raises(MailboxError):
        mailbox.search("INBOX\r\nA1 DELETE INBOX", Search(), limit=5)


def test_lecture_tronquee(mailbox, imap):
    result = mailbox.read("INBOX", 7, max_chars=5)
    assert (result["body_untrusted"], result["truncated"], result["unread"]) == ("Tarif", True, True)
    assert result["date"] == "2026-12-21T09:30:00+01:00"
    assert imap.readonly is True


def test_gros_mail_telecharge_en_partie(mailbox, imap, monkeypatch):
    monkeypatch.setattr(module, "MAX_DOWNLOAD", 10)
    assert mailbox.read("INBOX", 7, 1000)["truncated"] is True


@pytest.mark.parametrize(("folder", "uid"), [("INBOX", 999), ("Inconnu", 7)])
def test_mail_ou_dossier_introuvable(mailbox, folder, uid):
    with pytest.raises(MailboxError):
        mailbox.read(folder, uid, 1000)


def test_brouillon_depose_et_jamais_envoye(mailbox, imap):
    result = mailbox.create_draft(Draft("", "Merci"), reply_to_uid=7)
    folder, msg, flags = imap.appended[0]
    assert folder == "Brouillons" and DRAFT in flags
    assert str(msg["To"]) == "alice@example.org"
    assert "NON envoyé" in result["status"]


def test_dossier_des_brouillons_introuvable(mailbox, imap):
    del imap.folders["Brouillons"]
    with pytest.raises(MailboxError, match="IMAP_DRAFTS_FOLDER"):
        mailbox.create_draft(Draft("Objet", "corps", to=["a@example.org"]))


def test_erreurs_sans_secret(settings, imap):
    wrong = replace(settings, imap_password="mauvais-secret")
    with pytest.raises(MailboxError) as error:
        Mailbox(wrong, client_factory=imap).list_folders()
    assert "mauvais-secret" not in str(error.value)

    def unreachable(*_, **__):
        raise ConnectionRefusedError

    with pytest.raises(MailboxError, match="injoignable"):
        Mailbox(settings, client_factory=unreachable).list_folders()


def test_mail_disparu_entre_recherche_et_lecture(mailbox, imap):
    imap.search = lambda *_: [1, 7, 42]
    assert [e["uid"] for e in mailbox.search("INBOX", Search(), 10)["emails"]] == [7, 1]


def test_aucun_moyen_d_envoyer_ou_de_supprimer():
    """Garde-fou : si quelqu'un ajoute une de ces commandes, ce test le signale."""
    source = Path(module.__file__).read_text(encoding="utf-8")
    for forbidden in ("smtplib", "delete_messages", "expunge", "move(", "delete_folder", "set_flags", "add_flags"):
        assert forbidden not in source
