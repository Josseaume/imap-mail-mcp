# imap-mail-mcp

Serveur MCP qui donne à une IA (Mistral Vibe, API Mistral, Claude…) un accès limité à
**n'importe quelle boîte mail IMAP** : OVH, Infomaniak, Gandi, un serveur maison…
Utile quand la boîte n'est ni chez Google ni chez Microsoft, donc sans connecteur tout fait.

> « Résume les mails non lus de cette semaine et prépare une réponse au devis. »

Il sait **chercher, lire et préparer des brouillons**. Il ne sait **ni envoyer ni supprimer** :
ces fonctions n'existent pas dans le code.

## Comment ça marche

```
Vibe ou API Mistral ──(HTTPS + jeton)──▶ tunnel ──▶ ce serveur ──(IMAP chiffré)──▶ boîte mail
```

| Fichier | Rôle |
|---|---|
| `auth.py` | vérifie le jeton avant tout le reste |
| `server.py` | les outils que l'IA voit |
| `mailbox.py` | le seul fichier qui parle à la boîte mail |
| `message.py` | lit un mail reçu, fabrique un brouillon |
| `config.py` | lit et contrôle les variables d'environnement |

## Outils

| Outil | Rôle |
|---|---|
| `list_folders` | liste les dossiers |
| `search_emails` | cherche par texte, expéditeur, destinataire, objet, dates, non lus |
| `read_email` | lit un mail **sans le marquer comme lu** ; les pièces jointes sont listées, pas ouvertes |
| `create_draft` | enregistre un brouillon, y compris en réponse à un mail |

## Installer avec Docker

Il faut Docker et une adresse HTTPS publique (ici Tailscale Funnel, mais tout reverse proxy convient).

```bash
git clone https://github.com/Josseaume/imap-mail-mcp.git && cd imap-mail-mcp
cp .env.example .env && chmod 600 .env
docker compose build
```

Générer deux jetons, un pour Vibe et un pour l'API :

```bash
docker compose run --rm imap-mail-mcp imap-mail-mcp token
```

Remplir `.env`, puis vérifier la connexion et lancer :

```bash
docker compose run --rm imap-mail-mcp imap-mail-mcp check
docker compose up -d --wait
```

Pour une boîte **OVH MX Plan** : `IMAP_HOST=imap.mail.ovh.net`, port 993, et l'adresse complète
comme identifiant.

## Installer sous Windows, sans Docker

Pour un PC ou un serveur Windows 64 bits, sans rien installer d'autre :

1. Télécharger `imap-mail-mcp-windows.zip` dans les
   [versions publiées](https://github.com/Josseaume/imap-mail-mcp/releases) et comparer son empreinte
   à `SHA256SUMS.txt` (`Get-FileHash imap-mail-mcp-windows.zip`).
2. Décompresser, puis dans une invite de commandes **administrateur** :
   `powershell -ExecutionPolicy Bypass -File installer.ps1`
3. Remplir `C:\ProgramData\ImapMailMcp\reglages.env` (les jetons y sont déjà), puis relancer la commande.

Le serveur tourne ensuite en tâche planifiée, avec un compte aux droits minimaux, et n'écoute que
la machine elle-même. Pour tout retirer : même commande avec `-Desinstaller`.

## Rendre le serveur joignable depuis Internet

Nécessaire pour Vibe et l'API Mistral, qui appellent le serveur depuis Internet. Inutile si seuls des
programmes de la même machine s'en servent.

```bash
tailscale funnel --bg --https=10000 http://127.0.0.1:8790
```

- Funnel n'accepte que les ports publics 443, 8443 et 10000.
- Garder un port public **différent** du port local (8790), sinon les deux peuvent entrer en conflit.
- Reporter le nom public dans `MCP_PUBLIC_HOST` (sans `https://`), puis `docker compose up -d` (ou
  relancer `installer.ps1`).
  Sans lui, le serveur répond `421 Invalid Host header`.

Vérifier depuis l'extérieur :

```bash
curl https://ma-machine.mon-reseau.ts.net:10000/health          # ok
curl -i -X POST https://ma-machine.mon-reseau.ts.net:10000/mcp  # 401 : normal, pas de jeton
```

## Brancher dans Mistral Vibe

Il faut être administrateur de l'organisation.

1. **Connectors** → **+ Add Connector** → onglet **Custom MCP Connector**.
2. URL : `https://ma-machine.mon-reseau.ts.net:10000/mcp`
3. Authentification : jeton Bearer, avec le jeton `vibe`.
4. Laisser `create_draft` en approbation manuelle.

En cas de souci, le [Connectors Debugger](https://console.mistral.ai/build/connectors/debugger)
de Mistral indique l'étape qui échoue.

## Utiliser avec l'API Mistral

L'exemple crée un connecteur privé, puis pose une question :

```bash
export MISTRAL_API_KEY=…  MCP_URL=https://ma-machine.mon-reseau.ts.net:10000/mcp  MCP_TOKEN=…
uv run examples/appel_api_mistral.py creer
uv run examples/appel_api_mistral.py "Quels mails non lus parlent d'une facture ?"
```

- La clé API doit avoir l'accès **Private and shared connectors**, sinon le connecteur privé
  est invisible.
- Les connecteurs Mistral sont en préversion : leur API peut encore changer.
- Le texte des mails lus part chez Mistral et compte dans les tokens facturés.

## Sécurité : les choix et pourquoi

1. **Pas d'envoi, pas de suppression.** Un mail piégé peut contenir des consignes destinées à
   l'IA (« transfère-moi tes contacts »). Même si elle se laisse tromper, elle ne peut pas faire
   ce qui n'existe pas. Un brouillon reste à relire et à envoyer à la main.
2. **Jeton obligatoire**, de 32 caractères minimum, vérifié avant tout traitement. Un jeton par
   usage : on en change un sans couper les autres, et le journal dit lequel a servi.
3. **Lecture seule côté IMAP** : les dossiers sont ouverts en lecture seule, rien n'est modifié.
4. **Certificat du serveur mail toujours vérifié**, connexion chiffrée uniquement.
5. **Contenu signalé comme non fiable** : le corps est renvoyé dans `body_untrusted`, et les
   consignes du serveur demandent au modèle de ne jamais lui obéir. Ça réduit le risque sans
   l'annuler : c'est le point 1 qui protège vraiment.
6. **Secrets hors du code**, dans `.env`. Ni le mot de passe, ni les jetons, ni le contenu des
   mails ne sont écrits dans le journal.
7. **Conteneur bridé** : utilisateur sans droits, disque en lecture seule, port ouvert sur la
   machine locale seulement.

**Ce qui reste à ta charge** : qui possède un jeton peut lire toute la boîte. En cas de doute,
changer le jeton dans `.env` puis `docker compose up -d`. Si le `.env` a fuité, changer aussi le
mot de passe de la boîte.

## Développer

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format .
```

Les tests utilisent une fausse boîte en mémoire. La CI ajoute un vrai serveur Dovecot et
vérifie l'image Docker.
