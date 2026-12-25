# Image du batch du soir : planificateur et worker taskiq.
# Contexte de build : apps/ (le batch utilise aussi le scraper). Voir docker-compose.yml.
FROM python:3.12-slim

WORKDIR /app

COPY scraper/pyproject.toml scraper/pyproject.toml
COPY scraper/brvm_scraper scraper/brvm_scraper
COPY agents/pyproject.toml agents/pyproject.toml
COPY agents/brvm_agents agents/brvm_agents
RUN pip install --no-cache-dir ./scraper ./agents

# Cache des bulletins, à monter en volume.
VOLUME ["/app/data"]

CMD ["taskiq", "worker", "brvm_agents.batch:broker", "--workers", "1"]
