"""Dates d'écriture en base : ``created_at`` et ``updated_at``, en UTC.

Elles existent là où une ligne peut être corrigée ou recalculée après coup (``COLLECTIONS``).
``updated_at`` ne bouge que si une valeur change : réécrire les mêmes données ne le modifie pas.

Usage : ``python -m brvm_scraper.horodatage``  (complète les lignes plus anciennes, relançable)
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from pymongo import MongoClient, UpdateOne
from pymongo.database import Database

from .config import MONGO_DB, MONGO_URI

COLLECTIONS = (
    "ohlcv_daily",
    "indices_daily",
    "bonds",
    "instruments",
    "dividends",
    "fundamentals",
    "data_quality",
    "risk_scores",
    "predictions",
    "calibrations",
    "bond_scores",
)
MODIFIE = {"$currentDate": {"updated_at": True}}  # à joindre à une modification directe
# Un identifiant MongoDB contient sa date de création. Une ligne nouvelle n'en a pas encore.
_CREATION = {"$cond": [{"$eq": [{"$type": "$_id"}, "objectId"]}, {"$toDate": "$_id"}, "$$NOW"]}
_MODIFICATION = {"$ifNull": ["$updated_at", "$$NOW"]}


def nouvelle() -> dict[str, datetime]:
    """Dates d'une ligne créée maintenant."""
    maintenant = datetime.now(UTC)
    return {"created_at": maintenant, "updated_at": maintenant}


def ecrire(
    cle: dict[str, Any],
    champs: dict[str, Any],
    remplacer: bool = False,
    creer: bool = True,
    ignorer: Iterable[str] = (),
) -> UpdateOne:
    """Écriture datée d'une ligne, à passer à ``bulk_write``.

    ``remplacer`` : retire les champs absents de ``champs``. ``creer`` : ajoute la ligne si elle
    n'existe pas. ``ignorer`` : champs dont le changement ne modifie pas ``updated_at``.
    """
    dates = {"created_at": "$created_at", "updated_at": "$updated_at"}
    base: Any = {"_id": "$_id"} if remplacer else "$$ROOT"
    ligne = {"$mergeObjects": [base, {"$literal": champs}, dates]}
    comparee = {"$mergeObjects": [ligne, {champ: f"${champ}" for champ in ignorer}]}
    nouvelles_dates = {
        "created_at": {"$ifNull": ["$created_at", _CREATION]},
        "updated_at": {"$cond": [{"$eq": [comparee, "$$ROOT"]}, _MODIFICATION, "$$NOW"]},
    }
    return UpdateOne(
        cle, [{"$replaceWith": {"$mergeObjects": [ligne, nouvelles_dates]}}], upsert=creer
    )


def completer(db: Database) -> dict[str, int]:
    """Date les lignes écrites avant l'ajout des deux champs. Retourne leur nombre par collection.

    La création vient de l'identifiant MongoDB. La dernière modification n'a pas été gardée :
    ``updated_at`` prend la date du jour.
    """
    return {
        nom: db[nom]
        .update_many(
            {"created_at": {"$exists": False}},
            [{"$set": {"created_at": _CREATION, "updated_at": _MODIFICATION}}],
        )
        .modified_count
        for nom in COLLECTIONS
    }


def main() -> int:
    client: MongoClient = MongoClient(MONGO_URI)
    for nom, lignes in completer(client[MONGO_DB]).items():
        print(f"{nom:15} {lignes:7} lignes datées")
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
