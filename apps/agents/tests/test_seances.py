"""Tests du calendrier des séances face à un point d'indice un jour férié (MongoDB requis)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime

import pandas as pd
import pytest
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from brvm_agents.config import MONGO_URI
from brvm_agents.fiabilite import evaluer_et_stocker
from brvm_agents.safety import derniere_seance, noter_et_stocker

NOM_BASE = "brvm_test_seances"


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(MONGO_URI, serverSelectionTimeoutMS=800)
    try:
        client.drop_database(NOM_BASE)
    except PyMongoError:
        pytest.skip("MongoDB non disponible")
    yield client[NOM_BASE]
    client.drop_database(NOM_BASE)
    client.close()


def test_indice_un_jour_ferie_ne_compte_pas(db: Database) -> None:
    jours = [j.to_pydatetime() for j in pd.bdate_range(end="2026-12-24", periods=300)]
    ferie = datetime(2026, 12, 25)

    def serie(ticker: str, dates: list[datetime]) -> list[dict]:
        return [
            {"ticker": ticker, "date": j, "close": 100.0 + i % 7, "volume": 10.0}
            for i, j in enumerate(dates)
        ]

    db["ohlcv_daily"].insert_many(serie("TSTA", jours) + serie("TSTB", jours))
    db["indices_daily"].insert_many(serie("BRVMC", [*jours, ferie]))

    assert derniere_seance(db) == jours[-1]
    assert len(noter_et_stocker(db, derniere_seance(db))) == 2
    evaluer_et_stocker(db, ferie)
    note = db["data_quality"].find_one({"ticker": "TSTA"})
    assert note is not None and note["penalites"]["dernier_cours_ancien"] == 0
