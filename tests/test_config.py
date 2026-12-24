import pytest

from imap_mail_mcp.config import ConfigError, load_settings, parse_tokens

GOOD = {
    "IMAP_HOST": "imap.example.com",
    "IMAP_USER": "contact@example.com",
    "IMAP_PASSWORD": "secret-de-test ",
    "MCP_TOKENS": f"vibe:{'v' * 40}, api:{'a' * 40}",
}


def test_valeurs_par_defaut():
    settings = load_settings(GOOD)
    assert (settings.imap_port, settings.listen_host, settings.listen_port) == (993, "127.0.0.1", 8790)
    assert set(settings.tokens) == {"vibe", "api"}
    assert settings.imap_password == "secret-de-test "  # espace finale conservée


@pytest.mark.parametrize("name", GOOD)
def test_variable_obligatoire(name):
    with pytest.raises(ConfigError, match=name):
        load_settings({**GOOD, name: ""})


def test_les_secrets_ne_s_affichent_pas():
    text = repr(load_settings(GOOD))
    assert "secret-de-test" not in text and "vvvv" not in text


@pytest.mark.parametrize(
    "raw", ["vibe:court", "z" * 40, f"vibe:{'v' * 40},vibe:{'w' * 40}", f"a:{'v' * 40},b:{'v' * 40}"]
)
def test_jetons_refuses_sans_etre_cites(raw):
    with pytest.raises(ConfigError) as error:
        parse_tokens(raw)
    assert "vvvv" not in str(error.value) and "zzzz" not in str(error.value)


@pytest.mark.parametrize(
    ("name", "value"), [("IMAP_PORT", "abc"), ("MCP_LISTEN_PORT", "70000"), ("MCP_PUBLIC_HOST", "https://x.fr")]
)
def test_valeurs_invalides(name, value):
    with pytest.raises(ConfigError, match=name):
        load_settings({**GOOD, name: value})
