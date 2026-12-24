import pytest
from conftest import make_mail

from imap_mail_mcp import message
from imap_mail_mcp.message import Draft, MessageError, build_draft

SENDER = "contact@example.com"


def test_html_converti_en_texte_avec_la_vraie_adresse_des_liens():
    html = (
        "<style>p{}</style><p>Prix&nbsp;: 1,02&euro;</p><script>x()</script>"
        "<a href='https://piege.example'>Ma banque</a>"
    )
    text = message.html_to_text(html)
    assert "Prix : 1,02€" in text
    assert "Ma banque (https://piege.example)" in text
    assert "x()" not in text and "p{}" not in text


def test_version_texte_preferee_et_pieces_jointes_listees():
    raw = (
        b'MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary="b"\r\n\r\n'
        b"--b\r\nContent-Type: text/plain; charset=iso-8859-1\r\n\r\nd\xe9p\xf4t\r\n"
        b"--b\r\nContent-Type: text/html\r\n\r\n<p>html</p>\r\n"
        b"--b\r\nContent-Type: application/pdf\r\n"
        b'Content-Disposition: attachment; filename="tarif.pdf"\r\n\r\nPDF\r\n--b--\r\n'
    )
    msg = message.parse(raw)
    assert message.text_body(msg) == "dépôt"
    assert message.attachments(msg) == [{"filename": "tarif.pdf", "type": "application/pdf", "size_bytes": 3}]


def test_jeu_de_caracteres_inconnu():
    raw = b"Content-Type: text/plain; charset=nimporte-quoi\r\n\r\nbonjour"
    assert message.text_body(message.parse(raw)) == "bonjour"


@pytest.mark.parametrize("value", ["<@>", "a@", '"', "=?utf-8?b?!!!?=", "[", ""])
def test_en_tetes_mal_formes_sans_plantage(value):
    msg = message.parse(f"From: {value}\r\nDate: hier\r\n\r\n".encode())
    assert isinstance(message.header(msg, "From"), str)
    assert message.iso_date(msg) == "hier"


def test_brouillon_accents_et_en_tetes():
    draft = Draft("Été à Beauvais", "Ça marche", to=["Zoé <zoe@example.org>"], cc=["bob@example.org"])
    msg = build_draft(draft, SENDER, "Société Exemple")
    again = message.parse(msg.as_bytes())
    assert message.header(again, "Subject") == "Été à Beauvais"
    assert message.header(again, "To") == "Zoé <zoe@example.org>"
    assert "contact@example.com" in message.header(again, "From")
    assert message.text_body(again) == "Ça marche"


def test_reponse_rangee_dans_la_conversation():
    original = message.parse(
        make_mail("Devis", extra="Reply-To: devis@example.org\r\nReferences: <m0@example.org>\r\n")
    )
    msg = build_draft(Draft("", "Merci"), SENDER, original=original)
    assert message.header(msg, "To") == "devis@example.org"
    assert message.header(msg, "Subject") == "Re: Devis"
    assert message.header(msg, "In-Reply-To") == "<m1@example.org>"
    assert message.header(msg, "References") == "<m0@example.org> <m1@example.org>"


@pytest.mark.parametrize(
    "draft",
    [
        Draft("Objet", "corps"),
        Draft("Objet", "  ", to=["a@example.org"]),
        Draft("", "corps", to=["a@example.org"]),
        Draft("Objet\r\nBcc: pirate@example.org", "corps", to=["a@example.org"]),
        Draft("Objet", "corps", to=["a@example.org\r\nBcc: pirate@example.org"]),
        Draft("Objet", "corps", to=["a@example.org, b@example.org"]),
        Draft("Objet", "corps", to=["pas une adresse"]),
        Draft("Objet", "corps", to=[f"a{i}@example.org" for i in range(21)]),
    ],
)
def test_brouillons_refuses(draft):
    with pytest.raises(MessageError):
        build_draft(draft, SENDER)
