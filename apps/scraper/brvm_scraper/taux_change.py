"""Cours du dollar en FCFA, collection ``exchange_rates`` (CDC §2.2.1).

La BCEAO publie chaque jour un cours de référence du dollar : la parité fixe de l'euro,
655,957 FCFA, divisée par le cours euro-dollar de la Banque centrale européenne, arrondie au
centime. Le même calcul est fait ici depuis la série de la BCE, qui remonte à 1999 et se rattrape
en une requête, alors que la page de la BCEAO ne montre qu'un jour à la fois.

Usage : ``python -m brvm_scraper.taux_change``
"""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any

import requests
from pymongo import ASCENDING, DESCENDING, MongoClient, UpdateOne
from pymongo.database import Database

from .config import HTTP_TIMEOUT_SECONDS, MONGO_DB, MONGO_URI

TAUX_COLLECTION = "exchange_rates"
URL_BCE = "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A"
PARITE_EURO = 655.957  # FCFA pour un euro, fixe depuis 1999


def lire_csv(texte: str) -> list[dict[str, Any]]:
    """Cours du dollar en FCFA à partir du CSV de la BCE. Un jour férié n'a pas de valeur."""
    return [
        {
            "devise": "USD",
            "date": datetime.fromisoformat(ligne["TIME_PERIOD"]),
            "fcfa": round(PARITE_EURO / float(ligne["OBS_VALUE"]), 2),
            "source": URL_BCE,
        }
        for ligne in csv.DictReader(io.StringIO(texte))
        if ligne["OBS_VALUE"] not in ("", "NaN")
    ]


def mettre_a_jour(db: Database) -> int:
    """Ajoute les cours parus depuis le dernier connu, ou toute la série la première fois."""
    collection = db[TAUX_COLLECTION]
    collection.create_index([("devise", ASCENDING), ("date", ASCENDING)], unique=True)
    dernier = collection.find_one({"devise": "USD"}, sort=[("date", DESCENDING)])
    params = {"format": "csvdata", "detail": "dataonly"}
    if dernier:
        params["startPeriod"] = dernier["date"].date().isoformat()
    reponse = requests.get(URL_BCE, params=params, timeout=HTTP_TIMEOUT_SECONDS)
    reponse.raise_for_status()
    taux = lire_csv(reponse.text)
    if taux:
        collection.bulk_write(
            [
                UpdateOne({"devise": t["devise"], "date": t["date"]}, {"$set": t}, upsert=True)
                for t in taux
            ]
        )
    return len(taux)


def main() -> int:
    client: MongoClient = MongoClient(MONGO_URI)
    print(f"{mettre_a_jour(client[MONGO_DB])} cours du dollar rangés dans {TAUX_COLLECTION}.")
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
