"""brvm_scraper — ingestion des données de marché BRVM (Bulletin Officiel de la Cote)."""

from __future__ import annotations

from .boc import (
    BOCUnavailableError,
    SiteBRVMError,
    fetch_boc,
    ingest_actions,
    parse_actions,
)
from .models import DailyBar, StockQuote
from .storage import MongoStore, ObjectStore
from .validation import Anomaly, check_coherence

__all__ = [
    "Anomaly",
    "BOCUnavailableError",
    "DailyBar",
    "MongoStore",
    "ObjectStore",
    "SiteBRVMError",
    "StockQuote",
    "check_coherence",
    "fetch_boc",
    "ingest_actions",
    "parse_actions",
]
__version__ = "0.1.0"
