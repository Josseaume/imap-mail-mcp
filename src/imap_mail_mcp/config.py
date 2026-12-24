"""Lecture de la configuration dans les variables d'environnement.

Rien n'est écrit en dur dans le code : ni adresse, ni serveur, ni secret.
Une configuration incomplète empêche le démarrage, avec un message clair.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

MIN_TOKEN_LENGTH = 32
_TOKEN_NAME = re.compile(r"[a-z0-9_-]+")


class ConfigError(Exception):
    """Configuration absente ou invalide."""


@dataclass(frozen=True)
class Settings:
    imap_host: str
    imap_user: str
    # repr=False : un secret ne doit jamais finir dans un journal ou une erreur.
    imap_password: str = field(repr=False)
    tokens: Mapping[str, str] = field(repr=False)
    imap_port: int = 993
    from_name: str = ""
    drafts_folder: str = ""
    public_host: str = ""
    allowed_origins: tuple[str, ...] = ()
    listen_host: str = "127.0.0.1"
    listen_port: int = 8790


def load_settings(env: Mapping[str, str]) -> Settings:
    return Settings(
        imap_host=_required(env, "IMAP_HOST"),
        imap_port=_port(env, "IMAP_PORT", 993),
        imap_user=_required(env, "IMAP_USER"),
        imap_password=_required(env, "IMAP_PASSWORD"),
        tokens=parse_tokens(_required(env, "MCP_TOKENS")),
        from_name=env.get("MAIL_FROM_NAME", "").strip(),
        drafts_folder=env.get("IMAP_DRAFTS_FOLDER", "").strip(),
        public_host=_public_host(env),
        allowed_origins=tuple(_split(env.get("MCP_ALLOWED_ORIGINS", ""))),
        listen_host=env.get("MCP_LISTEN_HOST", "").strip() or "127.0.0.1",
        listen_port=_port(env, "MCP_LISTEN_PORT", 8790),
    )


def read_env_file(path: Path) -> dict[str, str]:
    """Lit un fichier de lignes NOM=valeur (installation sans Docker)."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"Fichier de réglages illisible : {path}") from exc
    values = {}
    for number, line in enumerate(lines, start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, separator, value = line.partition("=")
        if not separator:
            raise ConfigError(f"{path.name}, ligne {number} : forme attendue NOM=valeur.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[name.strip()] = value
    return values


def parse_tokens(raw: str) -> dict[str, str]:
    """« vibe:abc…,api:def… » → {"vibe": "abc…", "api": "def…"}.

    Un jeton par usage : on peut en révoquer un sans couper les autres, et le
    journal dit lequel a servi.
    """
    tokens: dict[str, str] = {}
    for position, entry in enumerate(_split(raw), start=1):
        name, separator, token = entry.partition(":")
        name, token = name.strip(), token.strip()
        # Les messages ne citent jamais l'entrée : elle peut contenir le jeton.
        if not separator or not _TOKEN_NAME.fullmatch(name):
            raise ConfigError(f"MCP_TOKENS : l'entrée n° {position} doit être de la forme nom:jeton.")
        if len(token) < MIN_TOKEN_LENGTH:
            raise ConfigError(
                f"MCP_TOKENS : le jeton « {name} » est trop court ({MIN_TOKEN_LENGTH} caractères "
                "minimum). Génère-le avec : imap-mail-mcp token"
            )
        if name in tokens or token in tokens.values():
            raise ConfigError(f"MCP_TOKENS : le nom ou le jeton de « {name} » est en double.")
        tokens[name] = token
    if not tokens:
        raise ConfigError("MCP_TOKENS est vide.")
    return tokens


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    if not value.strip():
        raise ConfigError(f"La variable {name} est obligatoire (voir .env.example).")
    # Un mot de passe peut finir par une espace : on ne le retouche pas.
    return value if name == "IMAP_PASSWORD" else value.strip()


def _port(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    if not raw.isascii() or not raw.isdigit() or not 1 <= int(raw) <= 65535:
        raise ConfigError(f"{name} doit être un port entre 1 et 65535.")
    return int(raw)


def _public_host(env: Mapping[str, str]) -> str:
    host = env.get("MCP_PUBLIC_HOST", "").strip()
    if "/" in host:
        raise ConfigError("MCP_PUBLIC_HOST est un nom d'hôte, sans https:// ni chemin.")
    return host


def _split(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]
