"""Contrôle du jeton secret, placé devant tout le reste.

Le serveur est joignable depuis Internet : sans jeton valide, une requête est
refusée avant d'atteindre le protocole MCP et la boîte mail.
"""

import hashlib
import hmac
import logging
from collections.abc import Mapping

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger("imap_mail_mcp")

HEALTH_PATH = "/health"


class BearerAuth:
    def __init__(self, app: ASGIApp, tokens: Mapping[str, str]) -> None:
        self._app = app
        # On compare des empreintes : même longueur pour toutes, donc le temps
        # de comparaison ne révèle rien sur le jeton attendu.
        self._digests = {name: _digest(token.encode()) for name, token in tokens.items()}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan" or _is_public(scope):
            await self._app(scope, receive, send)
            return
        if scope["type"] != "http":
            return  # pas de WebSocket ici

        name = self._identify(scope)
        if name is None:
            logger.warning("Requête refusée : jeton absent ou invalide")
            response = JSONResponse(
                {"error": "unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="imap-mail-mcp"'},
            )
            await response(scope, receive, send)
            return

        logger.info("Requête acceptée (jeton « %s »)", name)
        await self._app(scope, receive, send)

    def _identify(self, scope: Scope) -> str | None:
        """Nom du jeton présenté, ou None."""
        headers = [value for key, value in scope["headers"] if key == b"authorization"]
        if len(headers) != 1:
            return None
        scheme, _, token = headers[0].partition(b" ")
        if scheme.lower() != b"bearer":
            return None
        presented = _digest(token.strip())
        found = None
        for name, expected in self._digests.items():
            if hmac.compare_digest(presented, expected):
                found = name
        return found


def _is_public(scope: Scope) -> bool:
    """Le test de vie, et /.well-known/ : les clients MCP y cherchent un éventuel
    serveur OAuth. Il n'y en a pas, ils doivent recevoir un 404 et non un 401."""
    if scope["type"] != "http":
        return False
    path = scope["path"]
    return path == HEALTH_PATH or path.startswith("/.well-known/")


def _digest(value: bytes) -> bytes:
    return hashlib.sha256(value).digest()
