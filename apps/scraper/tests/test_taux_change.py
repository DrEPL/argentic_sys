"""Tests du cours du dollar (celui qui écrit en base nécessite MongoDB)."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest
from pymongo import MongoClient

from brvm_scraper import config, taux_change

from .test_storage import needs_mongo

ENTETE = "KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE\n"
CLE = "EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A"


def _csv(*cours: tuple[str, str]) -> str:
    return ENTETE + "".join(f"{CLE},{jour},{valeur}\n" for jour, valeur in cours)


def test_meme_cours_que_la_bceao() -> None:
    # Cours publiés par la BCEAO les 24, 28 et 29/12/2026.
    texte = _csv(("2026-12-24", "1.0695"), ("2026-12-28", "1.0677"), ("2026-12-29", "1.0662"))
    assert [t["fcfa"] for t in taux_change.lire_csv(texte)] == [613.33, 614.36, 615.23]


def test_jour_sans_valeur_ignore() -> None:
    assert taux_change.lire_csv(_csv(("2026-12-25", ""), ("2026-12-26", "NaN"))) == []


@needs_mongo
def test_mise_a_jour_depuis_le_dernier_cours(monkeypatch: pytest.MonkeyPatch) -> None:
    demandes: list[str | None] = []

    def get(url: str, params: dict[str, str], timeout: float) -> SimpleNamespace:
        demandes.append(params.get("startPeriod"))
        texte = _csv(("2026-12-28", "1.0677"), ("2026-12-29", "1.0662"))
        if len(demandes) == 1:
            texte = _csv(("2026-12-24", "1.0695"), ("2026-12-28", "1.0677"))
        return SimpleNamespace(text=texte, raise_for_status=lambda: None)

    monkeypatch.setattr(taux_change.requests, "get", get)
    client: MongoClient = MongoClient(config.MONGO_URI)
    db = client["brvm_test_taux_change"]
    client.drop_database(db.name)
    try:
        assert [taux_change.mettre_a_jour(db) for _ in range(2)] == [2, 2]
        assert demandes == [None, "2026-12-28"]
        dates = [t["date"] for t in db["exchange_rates"].find().sort("date", 1)]
        assert dates == [datetime(2026, 12, j) for j in (24, 28, 29)]
    finally:
        client.drop_database(db.name)
        client.close()
