"""Configuration de l'ingestion BRVM."""

from __future__ import annotations

import os
from pathlib import Path

# Bulletin Officiel de la Cote — source de référence (voir DECISIONS.md).
BOC_URL_TEMPLATE = "https://www.brvm.org/sites/default/files/boc_{date}{suffix}.pdf"
BOC_SUFFIXES = ("_2", "_1", "", "_0", "_3")

# robots.txt de brvm.org impose Crawl-delay: 10.
CRAWL_DELAY_SECONDS = 10
# Attente supplémentaire avant de redemander une page à laquelle le site n'a pas su répondre.
RETRY_DELAY_SECONDS = 20

# Le BOC utilise l'espace comme séparateur de milliers ET de colonnes ; on segmente
# sur les coordonnées x (écart intra-nombre ~2 pt, inter-colonnes ~10 pt).
COLUMN_GAP_PT = 5.0

DEFAULT_CACHE_DIR = Path(os.getenv("BOC_CACHE_DIR", "data/boc_cache"))

HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120"}
HTTP_TIMEOUT_SECONDS = 60

# --- Stockage (valeurs par défaut alignées sur docker-compose.yml) ---
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/brvm")
MONGO_DB = os.getenv("MONGO_DB", "brvm")
MONGO_COLLECTION_MARKET = "market_data"

MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "localhost:9000")
MINIO_ACCESS_KEY = os.getenv("MINIO_ROOT_USER", "minioadmin")
MINIO_SECRET_KEY = os.getenv("MINIO_ROOT_PASSWORD", "minioadmin")
MINIO_SECURE = os.getenv("MINIO_SECURE", "false").lower() == "true"
MINIO_BUCKET_RAW = os.getenv("MINIO_BUCKET_RAW", "brvm-raw")
