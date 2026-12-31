"""Accès MongoDB pour l'API (client mutualisé + dépendance FastAPI)."""

from __future__ import annotations

from functools import lru_cache

from pymongo import MongoClient
from pymongo.database import Database

from .config import MONGO_DB, MONGO_URI

# Collections lues par séance : sans index sur la date, chaque lecture parcourt tout l'historique.
PAR_SEANCE = ("market_data", "bonds", "bond_scores", "risk_scores", "predictions")


@lru_cache(maxsize=1)
def get_client() -> MongoClient:
    client: MongoClient = MongoClient(MONGO_URI)
    for collection in PAR_SEANCE:
        client[MONGO_DB][collection].create_index("date")
    return client


def get_db() -> Database:
    """Dépendance FastAPI : la base de données brvm."""
    return get_client()[MONGO_DB]
