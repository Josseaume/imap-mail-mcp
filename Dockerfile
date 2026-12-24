FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.18 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1

WORKDIR /app
# Les dépendances d'abord : elles ne sont réinstallées que si elles changent.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# Dans le conteneur il faut écouter partout ; compose.yaml limite l'accès à la machine.
ENV PATH="/app/.venv/bin:$PATH" MCP_LISTEN_HOST=0.0.0.0 MCP_LISTEN_PORT=8790
USER 10001
EXPOSE 8790
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8790/health', timeout=3)"]
CMD ["imap-mail-mcp"]
