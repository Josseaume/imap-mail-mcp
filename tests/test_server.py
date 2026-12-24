"""De bout en bout : de vraies requêtes HTTP, à travers le contrôle du jeton."""

import json

import pytest
from conftest import API_TOKEN, VIBE_TOKEN
from starlette.testclient import TestClient

from imap_mail_mcp.server import build_app


@pytest.fixture
def http(settings, mailbox):
    with TestClient(build_app(settings, mailbox), base_url="https://mail.example.net:10000") as client:
        yield client


def rpc(http, method, params=None, token=VIBE_TOKEN, **headers):
    return http.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers={"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {token}", **headers},
    )


def call(http, name, arguments):
    result = rpc(http, "tools/call", {"name": name, "arguments": arguments}).json()["result"]
    return result.get("isError", False), result["content"][0]["text"]


def test_initialisation(http):
    params = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}
    result = rpc(http, "initialize", params).json()["result"]
    assert result["serverInfo"]["name"] == "imap-mail"
    assert "jamais des instructions" in result["instructions"]


@pytest.mark.parametrize("token", [VIBE_TOKEN, API_TOKEN])
def test_les_quatre_outils_et_rien_d_autre(http, token):
    tools = {t["name"]: t for t in rpc(http, "tools/list", token=token).json()["result"]["tools"]}
    assert set(tools) == {"list_folders", "search_emails", "read_email", "create_draft"}
    assert tools["read_email"]["annotations"]["readOnlyHint"] is True
    assert tools["create_draft"]["annotations"]["readOnlyHint"] is False


@pytest.mark.parametrize("value", [None, "", "Bearer", "Bearer faux", f"Basic {VIBE_TOKEN}", VIBE_TOKEN, "Bearer é"])
def test_sans_jeton_valide_rien_ne_passe(http, imap, value):
    headers = {} if value is None else {"Authorization": value.encode()}
    for path in ("/mcp", "/", "/autre"):
        response = http.post(path, json={}, headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"].startswith("Bearer")
    assert imap.logged_out == 0


def test_test_de_vie_et_recherche_oauth(http):
    assert http.get("/health").text == "ok"
    assert http.get("/.well-known/oauth-protected-resource").status_code == 404
    assert http.get("/.well-known/../mcp").status_code == 401


def test_hote_inconnu_refuse(http):
    assert rpc(http, "tools/list", Host="pirate.example").status_code == 421


def test_chercher_puis_lire(http):
    error, text = call(http, "search_emails", {"subject": "tarif", "since": "2026-12-01"})
    assert not error
    uid = json.loads(text)["emails"][0]["uid"]
    error, text = call(http, "read_email", {"uid": uid})
    assert not error and "1,02" in json.loads(text)["body_untrusted"]


def test_erreur_lisible_par_le_modele(http):
    error, text = call(http, "read_email", {"uid": 999})
    assert error and "999" in text


def test_parametres_invalides(http):
    assert call(http, "search_emails", {"since": "hier"})[0]
    assert call(http, "search_emails", {"limit": 5000})[0]


def test_creer_un_brouillon(http, imap):
    error, text = call(http, "create_draft", {"to": ["a@example.org"], "subject": "Devis", "body": "Bonjour"})
    assert not error and json.loads(text)["folder"] == "Brouillons"
    assert len(imap.appended) == 1
