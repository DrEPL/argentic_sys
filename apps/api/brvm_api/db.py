"""Accès MongoDB pour l'API (client mutualisé + dépendance FastAPI)."""

from __future__ import annotations

from functools import lru_cache

from pymongo import MongoClient
from pymongo.database import Database

from .config import MONGO_DB, MONGO_URI

# Collections lues par séance : sans index sur la date, chaque lecture parcourt tout l'historique.
PAR_SEANCE = ("market_data", "bonds", "bond_scores", "risk_scores", "predictions")


def creer_index(db: Database) -> None:
    for collection in PAR_SEANCE:
        db[collection].create_index("date")
    db["users"].create_index("email", unique=True)
    # MongoDB efface lui-même les sessions finies, et les échecs de connexion après une heure.
    db["sessions"].create_index("expire_le", expireAfterSeconds=0)
    db["login_failures"].create_index("date", expireAfterSeconds=3600)
    db["login_failures"].create_index("email")


@lru_cache(maxsize=1)
def get_client() -> MongoClient:
    client: MongoClient = MongoClient(MONGO_URI)
    creer_index(client[MONGO_DB])
    return client


def get_db() -> Database:
    """Dépendance FastAPI : la base de données brvm."""
    return get_client()[MONGO_DB]
