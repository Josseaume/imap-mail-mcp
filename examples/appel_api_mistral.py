# /// script
# requires-python = ">=3.10"
# dependencies = ["mistralai>=3.14,<4"]
# ///
"""Interroger la boîte mail depuis l'API Mistral.

export MISTRAL_API_KEY=…        # clé créée avec l'accès « Private and shared connectors »
export MCP_URL=https://ma-machine.mon-reseau.ts.net:10000/mcp
export MCP_TOKEN=…              # le jeton « api » du serveur

uv run examples/appel_api_mistral.py creer
uv run examples/appel_api_mistral.py "Résume les mails non lus de la semaine"
"""

import os
import sys

from mistralai.client import Mistral

CONNECTOR = os.environ.get("CONNECTOR_NAME", "boite_mail")
MODEL = os.environ.get("MISTRAL_MODEL", "mistral-small-latest")


def create(client: Mistral) -> None:
    """À faire une seule fois. Le connecteur est privé : visible de toi seul."""
    connector = client.beta.connectors.create(
        request={
            "protocol": "mcp",
            "name": CONNECTOR,
            "description": "Boîte mail : chercher, lire, préparer des brouillons",
            "server": os.environ["MCP_URL"],
            "visibility": "private",
        }
    )
    client.beta.connectors.create_credentials(
        connector_id_or_name=connector.id,
        consumer_scope="user",
        name="jeton-api",
        credentials={"bearer_token": os.environ["MCP_TOKEN"]},
        is_default=True,
    )
    # Mistral peut compléter le nom demandé : c'est celui-ci qu'il faut réutiliser.
    print(f"Connecteur créé. À garder : export CONNECTOR_NAME={connector.name}")


def ask(client: Mistral, question: str) -> None:
    response = client.beta.conversations.start(
        model=MODEL,
        inputs=question,
        tools=[
            {
                "type": "connector",
                "connector_id": CONNECTOR,
                # Lecture seule ici. Pour autoriser les brouillons, ajouter "create_draft".
                "tool_configuration": {"include": ["list_folders", "search_emails", "read_email"]},
            }
        ],
    )
    for output in response.outputs:
        if output.type == "message.output":
            print(output.content)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with Mistral(api_key=os.environ["MISTRAL_API_KEY"]) as mistral:
        create(mistral) if sys.argv[1] == "creer" else ask(mistral, sys.argv[1])
