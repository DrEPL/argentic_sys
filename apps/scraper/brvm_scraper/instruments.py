"""Référentiel des instruments cotés (collection ``instruments``) — une fiche par titre.

Construit à partir des noms présents dans ``market_data`` (bulletin BOC). Garde
``ohlcv_daily`` léger : on relie au nom via ce référentiel plutôt que de répéter le nom
sur chaque barre. Enrichissements ultérieurs : secteur, pays, flottant (fiches sociétés).

Usage : ``python -m brvm_scraper.instruments``
"""

from __future__ import annotations

from pymongo import ASCENDING, MongoClient, UpdateOne

from .config import MONGO_DB, MONGO_URI


def build_instruments(uri: str = MONGO_URI, db_name: str = MONGO_DB) -> int:
    """(Re)construit la collection ``instruments`` (ticker -> nom) depuis market_data.

    Retourne le nombre d'instruments.
    """
    client: MongoClient = MongoClient(uri)
    db = client[db_name]
    pairs = list(
        db["market_data"].aggregate([{"$group": {"_id": "$ticker", "nom": {"$first": "$nom"}}}])
    )
    instruments = db["instruments"]
    instruments.create_index([("ticker", ASCENDING)], unique=True)
    if pairs:
        instruments.bulk_write(
            [
                UpdateOne(
                    {"ticker": pair["_id"]},
                    {"$set": {"ticker": pair["_id"], "nom": pair["nom"]}},
                    upsert=True,
                )
                for pair in pairs
            ]
        )
    count = instruments.count_documents({})
    client.close()
    return count


def main() -> int:
    count = build_instruments()
    print(f"{count} instruments dans la collection `instruments`.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
