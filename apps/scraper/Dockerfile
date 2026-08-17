# Image du service d'ingestion BRVM (batch quotidien).
# Contexte de build : ce dossier (apps/scraper).
#   docker build -t brvm-scraper apps/scraper
#   docker run --rm brvm-scraper --date 2026-07-16
FROM python:3.11-slim

WORKDIR /app

# Dépendances en premier pour profiter du cache de couches Docker.
COPY pyproject.toml ./
COPY brvm_scraper ./brvm_scraper
RUN pip install --no-cache-dir .

# Cache BOC + sorties CSV (à monter en volume à l'exécution).
VOLUME ["/app/data"]

ENTRYPOINT ["python", "-m", "brvm_scraper"]
CMD ["--help"]
