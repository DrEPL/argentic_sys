"""Configuration de l'ingestion BRVM."""
from __future__ import annotations

from pathlib import Path

# Bulletin Officiel de la Cote — source de référence (voir DECISIONS.md).
BOC_URL_TEMPLATE = "https://www.brvm.org/sites/default/files/boc_{date}{suffix}.pdf"
BOC_SUFFIXES = ("_2", "_1", "", "_0", "_3")

# robots.txt de brvm.org impose Crawl-delay: 10.
CRAWL_DELAY_SECONDS = 10

# Le BOC utilise l'espace comme séparateur de milliers ET de colonnes ; on segmente
# sur les coordonnées x (écart intra-nombre ~2 pt, inter-colonnes ~10 pt).
COLUMN_GAP_PT = 5.0

DEFAULT_CACHE_DIR = Path("data/boc_cache")

HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120"}
HTTP_TIMEOUT_SECONDS = 60
